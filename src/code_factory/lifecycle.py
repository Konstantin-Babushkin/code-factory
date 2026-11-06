from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import NoReturn, assert_never

from code_factory.models import (
    FactoryConfig,
    Gate,
    ResumeStateError,
    RunLease,
    Stage,
    Task,
    TaskKind,
    TaskState,
)

RUNNING_STATES = frozenset({TaskState.ALIGNING, TaskState.IMPLEMENTING, TaskState.VERIFYING})
TERMINAL_STATES = frozenset({TaskState.DONE, TaskState.CANCELLED})
HOLDABLE_STATES = frozenset(TaskState) - TERMINAL_STATES - {TaskState.HELD, TaskState.BLOCKED}


@dataclass(frozen=True, slots=True)
class Dispatch:
    run: RunLease


@dataclass(frozen=True, slots=True)
class SpecReady:
    ambiguity: float
    max_ambiguity: float


@dataclass(frozen=True, slots=True)
class QuestionsAsked:
    pass


@dataclass(frozen=True, slots=True)
class Approve:
    pass


@dataclass(frozen=True, slots=True)
class Reject:
    needs_respec: bool = False


@dataclass(frozen=True, slots=True)
class ImplementDone:
    pass


@dataclass(frozen=True, slots=True)
class VerifyPassed:
    base_sha: str


@dataclass(frozen=True, slots=True)
class VerifyFailed:
    error: str
    max_attempts: int


@dataclass(frozen=True, slots=True)
class NeedsHuman:
    pass


@dataclass(frozen=True, slots=True)
class Published:
    pr_url: str


@dataclass(frozen=True, slots=True)
class RebasedClean:
    pass


@dataclass(frozen=True, slots=True)
class RebaseConflict:
    pass


@dataclass(frozen=True, slots=True)
class PrMerged:
    pass


@dataclass(frozen=True, slots=True)
class ChangesRequested:
    pass


@dataclass(frozen=True, slots=True)
class PrClosed:
    pass


@dataclass(frozen=True, slots=True)
class RunFailed:
    error: str
    max_attempts: int


@dataclass(frozen=True, slots=True)
class BudgetExceeded:
    error: str


@dataclass(frozen=True, slots=True)
class Hold:
    pass


@dataclass(frozen=True, slots=True)
class Resume:
    pass


@dataclass(frozen=True, slots=True)
class Answer:
    pass


@dataclass(frozen=True, slots=True)
class Retry:
    pass


@dataclass(frozen=True, slots=True)
class Cancel:
    pass


type Event = (
    Dispatch
    | SpecReady
    | QuestionsAsked
    | Approve
    | Reject
    | ImplementDone
    | VerifyPassed
    | VerifyFailed
    | NeedsHuman
    | Published
    | RebasedClean
    | RebaseConflict
    | PrMerged
    | ChangesRequested
    | PrClosed
    | RunFailed
    | BudgetExceeded
    | Hold
    | Resume
    | Answer
    | Retry
    | Cancel
)


def event_kind(event: Event) -> str:
    name = type(event).__name__
    return "".join(f"_{char.lower()}" if char.isupper() else char for char in name).lstrip("_")


class IllegalTransitionError(Exception):
    def __init__(self, state: TaskState, event: Event) -> None:
        super().__init__(f"illegal transition: {state} + {event_kind(event)}")
        self.state = state
        self.event = event


def _illegal(task: Task, event: Event) -> NoReturn:
    raise IllegalTransitionError(task.state, event)


def _with(task: Task, state: TaskState, **changes: object) -> Task:
    return Task.model_validate({**task.model_dump(), "state": state, **changes})


def _enter(
    task: Task,
    state: TaskState,
    stage: Stage,
    run: RunLease | None = None,
    **changes: object,
) -> Task:
    stage_attempts = {**task.stage_attempts, stage: task.stage_attempts.get(stage, 0) + 1}
    return _with(task, state, attempt=1, stage_attempts=stage_attempts, run=run, **changes)


def _prior_state(task: Task) -> TaskState:
    if task.resume_state is None:
        raise ResumeStateError(task.state, None)
    return task.resume_state


def _dispatch(task: Task, event: Dispatch) -> Task:
    match task.state:
        case TaskState.QUEUED:
            return _enter(task, TaskState.ALIGNING, Stage.ALIGN, run=event.run)
        case TaskState.APPROVED:
            return _enter(task, TaskState.IMPLEMENTING, Stage.IMPLEMENT, run=event.run)
        case _:
            _illegal(task, event)


def _spec_ready(task: Task, event: SpecReady) -> Task:
    if task.state is not TaskState.ALIGNING:
        _illegal(task, event)
    is_auto_approvable = task.gate is Gate.AUTO and event.ambiguity <= event.max_ambiguity
    to = TaskState.APPROVED if is_auto_approvable else TaskState.AWAITING_APPROVAL
    return _with(task, to, run=None)


def _questions_asked(task: Task, event: QuestionsAsked) -> Task:
    if task.state not in {TaskState.ALIGNING, TaskState.IMPLEMENTING}:
        _illegal(task, event)
    return _with(task, TaskState.BLOCKED, resume_state=task.state, run=None)


def _approve(task: Task, event: Approve) -> Task:
    if task.state is not TaskState.AWAITING_APPROVAL:
        _illegal(task, event)
    return _with(task, TaskState.APPROVED)


def _reject(task: Task, event: Reject) -> Task:
    match task.state:
        case TaskState.AWAITING_APPROVAL:
            return _with(task, TaskState.QUEUED)
        case TaskState.AWAITING_REVIEW if event.needs_respec:
            return _with(task, TaskState.QUEUED)
        case TaskState.AWAITING_REVIEW:
            return _enter(task, TaskState.IMPLEMENTING, Stage.IMPLEMENT)
        case _:
            _illegal(task, event)


def _implement_done(task: Task, event: ImplementDone) -> Task:
    if task.state is not TaskState.IMPLEMENTING:
        _illegal(task, event)
    return _enter(task, TaskState.VERIFYING, Stage.VERIFY)


def _verify_passed(task: Task, event: VerifyPassed) -> Task:
    if task.state is not TaskState.VERIFYING:
        _illegal(task, event)
    return _with(task, TaskState.REBASING, verified_base_sha=event.base_sha, run=None)


def _verify_failed(task: Task, event: VerifyFailed) -> Task:
    if task.state is not TaskState.VERIFYING:
        _illegal(task, event)
    has_attempts_left = task.stage_attempts.get(Stage.IMPLEMENT, 0) < event.max_attempts
    if has_attempts_left:
        return _enter(task, TaskState.IMPLEMENTING, Stage.IMPLEMENT, last_error=event.error)
    return _with(task, TaskState.FAILED, last_error=event.error, run=None)


def _needs_human(task: Task, event: NeedsHuman) -> Task:
    if task.state is not TaskState.VERIFYING:
        _illegal(task, event)
    return _with(task, TaskState.BLOCKED, resume_state=TaskState.VERIFYING, run=None)


def _published(task: Task, event: Published) -> Task:
    if task.state is not TaskState.REBASING:
        _illegal(task, event)
    return _with(task, TaskState.AWAITING_REVIEW, pr_url=event.pr_url)


def _rebased_clean(task: Task, event: RebasedClean) -> Task:
    if task.state is not TaskState.REBASING:
        _illegal(task, event)
    return _enter(task, TaskState.VERIFYING, Stage.VERIFY)


def _rebase_conflict(task: Task, event: RebaseConflict) -> Task:
    if task.state is not TaskState.REBASING:
        _illegal(task, event)
    return _with(task, TaskState.BLOCKED, resume_state=TaskState.REBASING)


def _pr_merged(task: Task, event: PrMerged) -> Task:
    if task.state is not TaskState.AWAITING_REVIEW:
        _illegal(task, event)
    return _with(task, TaskState.DONE)


def _changes_requested(task: Task, event: ChangesRequested) -> Task:
    if task.state is not TaskState.AWAITING_REVIEW:
        _illegal(task, event)
    return _enter(task, TaskState.IMPLEMENTING, Stage.IMPLEMENT)


def _pr_closed(task: Task, event: PrClosed) -> Task:
    if task.state is not TaskState.AWAITING_REVIEW:
        _illegal(task, event)
    return _with(task, TaskState.CANCELLED)


def _run_failed(task: Task, event: RunFailed) -> Task:
    if task.state not in RUNNING_STATES:
        _illegal(task, event)
    if task.attempt < event.max_attempts:
        return _with(task, task.state, attempt=task.attempt + 1, run=None, last_error=event.error)
    return _with(task, TaskState.FAILED, run=None, last_error=event.error)


def _budget_exceeded(task: Task, event: BudgetExceeded) -> Task:
    if task.state not in RUNNING_STATES:
        _illegal(task, event)
    return _with(task, TaskState.FAILED, run=None, last_error=event.error)


def _hold(task: Task, event: Hold) -> Task:
    if task.state not in HOLDABLE_STATES:
        _illegal(task, event)
    return _with(task, TaskState.HELD, resume_state=task.state)


def _resume(task: Task, event: Resume) -> Task:
    if task.state is not TaskState.HELD:
        _illegal(task, event)
    return _with(task, _prior_state(task), resume_state=None)


def _answer(task: Task, event: Answer) -> Task:
    if task.state is not TaskState.BLOCKED:
        _illegal(task, event)
    return _with(task, _prior_state(task), resume_state=None)


def _retry(task: Task, event: Retry) -> Task:
    if task.state is not TaskState.FAILED:
        _illegal(task, event)
    # workflow.md sends failed + operator retry to queued; v0 section 6 is silent (A-1)
    return _with(task, TaskState.QUEUED, attempt=0, stage_attempts={}, run=None, last_error=None)


def _cancel(task: Task, event: Cancel) -> Task:
    if task.state in TERMINAL_STATES:
        _illegal(task, event)
    return _with(task, TaskState.CANCELLED, resume_state=None, run=None)


def transition(task: Task, event: Event) -> Task:
    match event:
        case Dispatch():
            return _dispatch(task, event)
        case SpecReady():
            return _spec_ready(task, event)
        case QuestionsAsked():
            return _questions_asked(task, event)
        case Approve():
            return _approve(task, event)
        case Reject():
            return _reject(task, event)
        case ImplementDone():
            return _implement_done(task, event)
        case VerifyPassed():
            return _verify_passed(task, event)
        case VerifyFailed():
            return _verify_failed(task, event)
        case NeedsHuman():
            return _needs_human(task, event)
        case Published():
            return _published(task, event)
        case RebasedClean():
            return _rebased_clean(task, event)
        case RebaseConflict():
            return _rebase_conflict(task, event)
        case PrMerged():
            return _pr_merged(task, event)
        case ChangesRequested():
            return _changes_requested(task, event)
        case PrClosed():
            return _pr_closed(task, event)
        case RunFailed():
            return _run_failed(task, event)
        case BudgetExceeded():
            return _budget_exceeded(task, event)
        case Hold():
            return _hold(task, event)
        case Resume():
            return _resume(task, event)
        case Answer():
            return _answer(task, event)
        case Retry():
            return _retry(task, event)
        case Cancel():
            return _cancel(task, event)
        case _:
            assert_never(event)


class DecisionReason(StrEnum):
    SLOT_FREE = "slot_free"
    WIP_CAP = "wip_cap"
    STAGE_CAP = "stage_cap"
    MAX_RUNNING = "max_running"
    HELD = "held"
    RUNNING = "running"
    TERMINAL = "terminal"
    NOT_DISPATCHABLE = "not_dispatchable"


@dataclass(frozen=True, slots=True)
class DispatchDecision:
    task_id: str
    stage: Stage | None
    reason: DecisionReason


CANDIDATE_STAGES = {TaskState.QUEUED: Stage.ALIGN, TaskState.APPROVED: Stage.IMPLEMENT}
RUNNING_STAGES = {
    TaskState.ALIGNING: Stage.ALIGN,
    TaskState.IMPLEMENTING: Stage.IMPLEMENT,
    TaskState.VERIFYING: Stage.VERIFY,
}


def _skip_reason(state: TaskState) -> DecisionReason:
    if state is TaskState.HELD:
        return DecisionReason.HELD
    if state in RUNNING_STATES:
        return DecisionReason.RUNNING
    if state in TERMINAL_STATES:
        return DecisionReason.TERMINAL
    return DecisionReason.NOT_DISPATCHABLE


def decide_dispatches(tasks: Sequence[Task], config: FactoryConfig) -> list[DispatchDecision]:
    running_by_stage = dict.fromkeys(Stage, 0)
    for running in tasks:
        if running.state in RUNNING_STAGES:
            running_by_stage[RUNNING_STAGES[running.state]] += 1
    review_count = sum(1 for t in tasks if t.state is TaskState.AWAITING_REVIEW)
    candidates = sorted(
        (t for t in tasks if t.state in CANDIDATE_STAGES),
        key=lambda t: (t.kind is not TaskKind.FEATURE, t.priority, t.created_at, t.id),
    )
    others = sorted((t for t in tasks if t.state not in CANDIDATE_STAGES), key=lambda t: t.id)

    decisions: list[DispatchDecision] = []
    for candidate in candidates:
        stage = CANDIDATE_STAGES[candidate.state]
        reason = _slot_reason(config, stage, running_by_stage, review_count)
        if reason is DecisionReason.SLOT_FREE:
            running_by_stage[stage] += 1
            decisions.append(DispatchDecision(candidate.id, stage, reason))
        else:
            decisions.append(DispatchDecision(candidate.id, None, reason))
    decisions.extend(DispatchDecision(t.id, None, _skip_reason(t.state)) for t in others)
    return decisions


def _slot_reason(
    config: FactoryConfig,
    stage: Stage,
    running_by_stage: dict[Stage, int],
    review_count: int,
) -> DecisionReason:
    if stage is Stage.IMPLEMENT and review_count >= config.wip_review_cap:
        return DecisionReason.WIP_CAP
    stage_cap = config.stage_caps.get(stage)
    if stage_cap is not None and running_by_stage[stage] >= stage_cap:
        return DecisionReason.STAGE_CAP
    if sum(running_by_stage.values()) >= config.max_running:
        return DecisionReason.MAX_RUNNING
    return DecisionReason.SLOT_FREE
