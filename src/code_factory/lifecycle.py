from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import NoReturn, assert_never

from code_factory.models import (
    GATE_APPROVE_LABEL,
    GATE_REJECT_LABEL,
    AnsweredQuestion,
    FactoryConfig,
    FailureKind,
    GateMode,
    JournalEntry,
    Outcome,
    Pipeline,
    PrState,
    ResumeStatusError,
    RunFacts,
    RunLease,
    StageKind,
    StageSpec,
    Task,
    TaskKind,
)
from code_factory.status import FINISHED_STATUSES, Status

HOLDABLE_STATUSES = frozenset({Status.QUEUED, Status.RUNNING, Status.WAITING, Status.FAILED})
BUDGET_STOPPABLE_STATUSES = frozenset({Status.QUEUED, Status.RUNNING})
UNREADABLE_TASK_STATUS = Status.FAILED


@dataclass(frozen=True, slots=True)
class Position:
    stage: str | None
    status: Status


def initial_position(pipeline: Pipeline) -> Position:
    return Position(pipeline.stages[0].name, Status.QUEUED)


def describe_position(stage: str | None, status: Status) -> str:
    return str(status) if stage is None else f"{stage}:{status}"


@dataclass(frozen=True, slots=True)
class Dispatch:
    run: RunLease


@dataclass(frozen=True, slots=True)
class StageDone:
    run_id: str
    outcome: Outcome
    max_attempts: int
    max_ambiguity: float
    gate_value: float | None = None
    error: str | None = None
    not_before: datetime | None = None
    cost_usd: float | None = 0.0


@dataclass(frozen=True, slots=True)
class RunProgress:
    run_id: str
    run: RunLease
    facts: RunFacts


@dataclass(frozen=True, slots=True)
class RunFailed:
    run_id: str
    error: str
    max_attempts: int
    not_before: datetime | None = None
    cost_usd: float | None = 0.0
    is_stalled: bool = False


@dataclass(frozen=True, slots=True)
class UsageLimited:
    run_id: str
    not_before: datetime
    cost_usd: float | None = 0.0


@dataclass(frozen=True, slots=True)
class SetupFailed:
    error: str
    max_attempts: int
    not_before: datetime | None = None


@dataclass(frozen=True, slots=True)
class BudgetExceeded:
    error: str
    cost_usd: float | None = 0.0


@dataclass(frozen=True, slots=True)
class PrObserved:
    state: PrState


@dataclass(frozen=True, slots=True)
class Approve:
    pass


@dataclass(frozen=True, slots=True)
class Reject:
    needs_respec: bool = False
    pr_state: PrState | None = None


@dataclass(frozen=True, slots=True)
class ChecksFailed:
    error: str
    max_attempts: int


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
    | StageDone
    | RunProgress
    | RunFailed
    | UsageLimited
    | SetupFailed
    | BudgetExceeded
    | PrObserved
    | Approve
    | Reject
    | ChecksFailed
    | Hold
    | Resume
    | Answer
    | Retry
    | Cancel
)


def event_kind(event: Event) -> str:
    name = type(event).__name__
    return "".join(f"_{char.lower()}" if char.isupper() else char for char in name).lstrip("_")


def failure_kind(event: Event, stage: StageSpec | None) -> FailureKind | None:
    match event:
        case StageDone(outcome=Outcome.FAIL):
            return _stage_failure(stage)
        case StageDone(outcome=Outcome.NEEDS_HUMAN):
            is_rebase = stage is not None and stage.kind is StageKind.REBASE
            return FailureKind.CONFLICT if is_rebase else None
        case RunFailed(is_stalled=True):
            return FailureKind.STALLED
        case RunFailed():
            return FailureKind.RUN_ERROR
        case SetupFailed():
            return FailureKind.SETUP_FAILED
        case BudgetExceeded():
            return FailureKind.BUDGET_EXCEEDED
        case Reject():
            return FailureKind.HUMAN_REJECTED
        case ChecksFailed():
            return FailureKind.CHECKS_FAILED
        case (
            StageDone()
            | Dispatch()
            | RunProgress()
            | UsageLimited()
            | PrObserved()
            | Approve()
            | Hold()
            | Resume()
            | Answer()
            | Retry()
            | Cancel()
        ):
            return None
        case _ as unreachable:
            assert_never(unreachable)


def _stage_failure(stage: StageSpec | None) -> FailureKind:
    if stage is None:
        return FailureKind.STAGE_FAILED
    if stage.kind is StageKind.COMMAND:
        return FailureKind.CHECKS_FAILED
    if stage.verifier:
        return FailureKind.REVIEW_REJECTED
    if stage.acceptance:
        return FailureKind.ACCEPTANCE_FAILED
    return FailureKind.STAGE_FAILED


class IllegalTransitionError(Exception):
    def __init__(self, stage: str | None, status: Status, event: Event) -> None:
        position = describe_position(stage, status)
        super().__init__(f"illegal transition: {position} + {event_kind(event)}")
        self.stage = stage
        self.status = status
        self.event = event


def _illegal(task: Task, event: Event) -> NoReturn:
    raise IllegalTransitionError(task.stage, task.status, event)


def _with(task: Task, stage: str | None, status: Status, **changes: object) -> Task:
    return Task.model_validate({**task.model_dump(), "stage": stage, "status": status, **changes})


class StageNotInPipelineError(ValueError):
    def __init__(self, name: str) -> None:
        super().__init__(f"stage {name} is not in the pipeline")


def _stage(pipeline: Pipeline, name: str) -> StageSpec:
    for stage in pipeline.stages:
        if stage.name == name:
            return stage
    raise StageNotInPipelineError(name)


def stage_spec(pipeline: Pipeline, name: str) -> StageSpec:
    return _stage(pipeline, name)


def run_key(stage: str, attempt: int) -> str:
    return f"{stage}:{attempt}"


def next_run_id(task: Task) -> str:
    assert task.stage is not None, "a dispatchable task always has a stage (L22)"
    return run_key(task.stage, task.attempt + 1)


def is_finished(task: Task) -> bool:
    return task.status in FINISHED_STATUSES


class NeedsHuman(StrEnum):
    AT_GATE = "at_gate"
    BLOCKED = "blocked"
    FAILED = "failed"


def needs_human(task: Task) -> NeedsHuman | None:
    match task.status:
        case Status.WAITING:
            return NeedsHuman.AT_GATE
        case Status.BLOCKED:
            return NeedsHuman.BLOCKED
        case Status.FAILED:
            return NeedsHuman.FAILED
        case Status.QUEUED | Status.RUNNING | Status.HELD | Status.DONE | Status.CANCELLED:
            return None
        case _ as unreachable:
            assert_never(unreachable)


def is_conveyor_work(task: Task) -> bool:
    return task.status in (Status.QUEUED, Status.RUNNING)


def is_unstarted(task: Task) -> bool:
    return task.status is Status.QUEUED and task.thread_id is None


def has_run_in_flight(task: Task) -> bool:
    return task.status is Status.RUNNING and task.run is not None


def crashed_run(before: Task, after: Task) -> RunLease | None:
    if not has_run_in_flight(after):
        return None
    assert after.run is not None, "a run in flight has a lease"
    if before.run is not None and before.run.id != after.run.id:
        return None
    return after.run


def _with_cost(task: Task, cost_usd: float | None) -> float:
    if cost_usd is None:
        return task.cost_usd
    return round(task.cost_usd + cost_usd, 6)


def _is_live_run(task: Task, run_id: str) -> bool:
    return task.status is Status.RUNNING and task.run is not None and task.run.id == run_id


def _next_stage_name(pipeline: Pipeline, name: str) -> str | None:
    _stage(pipeline, name)
    names = [stage.name for stage in pipeline.stages]
    following = names.index(name) + 1
    return names[following] if following < len(names) else None


def _waiting_stage(task: Task, event: Event) -> str:
    if task.status is not Status.WAITING:
        _illegal(task, event)
    assert task.stage is not None, "a waiting task always has a stage (L22)"
    return task.stage


def _advance(task: Task, pipeline: Pipeline) -> Task:
    assert task.stage is not None, "advancing needs a current stage (L22)"
    next_stage = _next_stage_name(pipeline, task.stage)
    if next_stage is None:
        return _with(task, None, Status.DONE, run=None, not_before=None, last_error=None)
    return _with(task, next_stage, Status.QUEUED, run=None, not_before=None, last_error=None)


def _dispatch(task: Task, event: Dispatch) -> Task:
    if task.status is not Status.QUEUED or event.run.id != next_run_id(task):
        _illegal(task, event)
    return _with(
        task,
        task.stage,
        Status.RUNNING,
        run=event.run,
        attempt=task.attempt + 1,
        not_before=None,
    )


def _count_failure(task: Task) -> dict[str, int]:
    assert task.stage is not None, "a failing run always has a stage (L22)"
    return {**task.stage_attempts, task.stage: task.stage_attempts.get(task.stage, 0) + 1}


def _prior_status(task: Task) -> Status:
    if task.resume_status is None:
        raise ResumeStatusError(task.status, None)
    return task.resume_status


def _stage_done_ok(task: Task, event: StageDone, pipeline: Pipeline) -> Task:
    assert task.stage is not None, "a running task always has a stage (L22)"
    match _stage(pipeline, task.stage).gate:
        case GateMode.NONE:
            return _advance(task, pipeline)
        case GateMode.HUMAN:
            return _with(task, task.stage, Status.WAITING, run=None)
        case GateMode.AUTO:
            is_clear = event.gate_value is not None and event.gate_value <= event.max_ambiguity
            if is_clear:
                return _advance(task, pipeline)
            return _with(task, task.stage, Status.WAITING, run=None)


def _stage_done_fail(task: Task, event: StageDone, pipeline: Pipeline) -> Task:
    assert task.stage is not None, "a running task always has a stage (L22)"
    failures = _count_failure(task)
    if failures[task.stage] >= event.max_attempts:
        return _with(
            task,
            task.stage,
            Status.FAILED,
            run=None,
            stage_attempts=failures,
            last_error=event.error,
            not_before=None,
        )
    retry_stage = _stage(pipeline, task.stage).on_fail or task.stage
    return _with(
        task,
        retry_stage,
        Status.QUEUED,
        run=None,
        stage_attempts=failures,
        last_error=event.error,
        not_before=event.not_before,
    )


def _stage_done_blocked(task: Task) -> Task:
    return _with(task, task.stage, Status.BLOCKED, resume_status=Status.QUEUED, run=None)


def _stage_done_routed(task: Task, event: StageDone, pipeline: Pipeline) -> Task:
    match event.outcome:
        case Outcome.OK:
            return _stage_done_ok(task, event, pipeline)
        case Outcome.FAIL:
            return _stage_done_fail(task, event, pipeline)
        case Outcome.NEEDS_HUMAN | Outcome.QUESTIONS:
            return _stage_done_blocked(task)
        case _:
            assert_never(event.outcome)


def _stage_done(task: Task, event: StageDone, pipeline: Pipeline) -> Task:
    if not _is_live_run(task, event.run_id):
        _illegal(task, event)
    routed = _stage_done_routed(task, event, pipeline)
    return _with(routed, routed.stage, routed.status, cost_usd=_with_cost(task, event.cost_usd))


def _run_progress(task: Task, event: RunProgress) -> Task:
    lease = task.run
    is_current = lease is not None and lease.id == event.run_id == event.run.id
    if task.status is not Status.RUNNING or not is_current:
        _illegal(task, event)
    known_facts = {name: value for name, value in event.facts if value is not None}
    return _with(task, task.stage, Status.RUNNING, run=event.run, **known_facts)


def _run_failed(task: Task, event: RunFailed) -> Task:
    if not _is_live_run(task, event.run_id):
        _illegal(task, event)
    assert task.stage is not None, "a running task always has a stage (L22)"
    failures = _count_failure(task)
    cost_usd = _with_cost(task, event.cost_usd)
    if failures[task.stage] >= event.max_attempts:
        return _with(
            task,
            task.stage,
            Status.FAILED,
            run=None,
            stage_attempts=failures,
            last_error=event.error,
            not_before=None,
            cost_usd=cost_usd,
        )
    return _with(
        task,
        task.stage,
        Status.QUEUED,
        run=None,
        stage_attempts=failures,
        last_error=event.error,
        not_before=event.not_before,
        cost_usd=cost_usd,
    )


def _usage_limited(task: Task, event: UsageLimited) -> Task:
    if not _is_live_run(task, event.run_id):
        _illegal(task, event)
    return _with(
        task,
        task.stage,
        Status.QUEUED,
        run=None,
        not_before=event.not_before,
        cost_usd=_with_cost(task, event.cost_usd),
    )


def _setup_failed(task: Task, event: SetupFailed) -> Task:
    if task.status is not Status.QUEUED:
        _illegal(task, event)
    assert task.stage is not None, "a queued task always has a stage (L22)"
    failures = _count_failure(task)
    if failures[task.stage] >= event.max_attempts:
        return _with(
            task,
            task.stage,
            Status.FAILED,
            stage_attempts=failures,
            last_error=event.error,
            not_before=None,
        )
    return _with(
        task,
        task.stage,
        Status.QUEUED,
        stage_attempts=failures,
        last_error=event.error,
        not_before=event.not_before,
    )


def _budget_exceeded(task: Task, event: BudgetExceeded) -> Task:
    if task.status not in BUDGET_STOPPABLE_STATUSES:
        _illegal(task, event)
    return _with(
        task,
        task.stage,
        Status.FAILED,
        run=None,
        not_before=None,
        last_error=event.error,
        cost_usd=_with_cost(task, event.cost_usd),
    )


def _pr_observed(task: Task, event: PrObserved) -> Task:
    stage = _waiting_stage(task, event)
    return _with(task, stage, Status.WAITING, pr_state=event.state)


def _approve(task: Task, event: Approve, pipeline: Pipeline) -> Task:
    _waiting_stage(task, event)
    return _advance(task, pipeline)


def _reject(task: Task, event: Reject, pipeline: Pipeline) -> Task:
    stage = _waiting_stage(task, event)
    recorded = {} if event.pr_state is None else {"pr_state": event.pr_state}
    if event.needs_respec:
        return _with(task, pipeline.stages[0].name, Status.QUEUED, **recorded)
    return _with(task, _stage(pipeline, stage).on_reject or stage, Status.QUEUED, **recorded)


def _checks_failed(task: Task, event: ChecksFailed, pipeline: Pipeline) -> Task:
    stage = _waiting_stage(task, event)
    failures = _count_failure(task)
    if failures[stage] >= event.max_attempts:
        return _with(
            task,
            stage,
            Status.FAILED,
            run=None,
            stage_attempts=failures,
            last_error=event.error,
            not_before=None,
        )
    return _with(
        task,
        _stage(pipeline, stage).on_reject or stage,
        Status.QUEUED,
        stage_attempts=failures,
        last_error=event.error,
    )


def _hold(task: Task, event: Hold) -> Task:
    if task.status not in HOLDABLE_STATUSES:
        _illegal(task, event)
    return _with(task, task.stage, Status.HELD, resume_status=task.status)


def _resume(task: Task, event: Resume) -> Task:
    if task.status is not Status.HELD:
        _illegal(task, event)
    return _with(task, task.stage, _prior_status(task), resume_status=None)


def _answer(task: Task, event: Answer) -> Task:
    if task.status is not Status.BLOCKED:
        _illegal(task, event)
    return _with(task, task.stage, _prior_status(task), resume_status=None, not_before=None)


def _retry(task: Task, event: Retry) -> Task:
    if task.status is not Status.FAILED:
        _illegal(task, event)
    return _with(
        task,
        task.stage,
        Status.QUEUED,
        attempt=0,
        stage_attempts={},
        run=None,
        last_error=None,
        not_before=None,
    )


def _cancel(task: Task, event: Cancel) -> Task:
    if task.status in FINISHED_STATUSES:
        _illegal(task, event)
    return _with(task, None, Status.CANCELLED, resume_status=None, run=None, not_before=None)


def transition(task: Task, event: Event, pipeline: Pipeline) -> Task:
    match event:
        case Dispatch():
            return _dispatch(task, event)
        case StageDone():
            return _stage_done(task, event, pipeline)
        case RunProgress():
            return _run_progress(task, event)
        case RunFailed():
            return _run_failed(task, event)
        case UsageLimited():
            return _usage_limited(task, event)
        case SetupFailed():
            return _setup_failed(task, event)
        case BudgetExceeded():
            return _budget_exceeded(task, event)
        case PrObserved():
            return _pr_observed(task, event)
        case Approve():
            return _approve(task, event, pipeline)
        case Reject():
            return _reject(task, event, pipeline)
        case ChecksFailed():
            return _checks_failed(task, event, pipeline)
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


def is_failed(task: Task) -> bool:
    return task.status is Status.FAILED


def waiting_gate_kind(task: Task, pipeline: Pipeline) -> StageKind | None:
    if task.stage is None or task.status is not Status.WAITING:
        return None
    return _stage(pipeline, task.stage).kind


def starts_run(entry: JournalEntry) -> bool:
    return entry.from_status is Status.QUEUED and entry.to_status is Status.RUNNING


def count_started_runs(journal: Sequence[JournalEntry]) -> int:
    return sum(1 for entry in journal if starts_run(entry))


def ends_run(entry: JournalEntry) -> bool:
    return entry.run_id is not None and entry.to_status not in (Status.RUNNING, Status.HELD)


def enters_waiting(entry: JournalEntry) -> bool:
    return entry.to_status is Status.WAITING


def visit_start(journal: Sequence[JournalEntry], stage: str, status: Status) -> int | None:
    for index in range(len(journal) - 1, -1, -1):
        if _starts_visit(journal[index], stage, status):
            return index + 1
    return None


def _starts_visit(entry: JournalEntry, stage: str, status: Status) -> bool:
    # A resume from a hold returns to the visit the hold paused; it does not start a new one.
    is_same_position = entry.from_stage == stage and entry.from_status is status
    return (
        entry.to_stage == stage
        and entry.to_status is status
        and entry.from_status is not Status.HELD
        and not is_same_position
    )


def stays_at_gate(entry: JournalEntry, stage: str) -> bool:
    return (
        entry.from_stage == stage
        and entry.to_stage == stage
        and entry.to_status in (Status.WAITING, Status.HELD)
    )


def is_final_entry(entry: JournalEntry) -> bool:
    return entry.to_status in FINISHED_STATUSES


def enters_pr_gate(entry: JournalEntry, pipeline: Pipeline) -> bool:
    if entry.to_status is not Status.WAITING:
        return False
    return any(
        stage.name == entry.to_stage and stage.kind is StageKind.PUBLISH_PR
        for stage in pipeline.stages
    )


def tasks_at_review_gate(tasks: Sequence[Task], pipelines: Mapping[str, Pipeline]) -> list[Task]:
    return [
        task
        for task in tasks
        if waiting_gate_kind(task, pipelines[task.id]) is StageKind.PUBLISH_PR
    ]


def tasks_waiting_at_first_stage(
    tasks: Sequence[Task], pipelines: Mapping[str, Pipeline]
) -> list[Task]:
    return [
        task
        for task in tasks
        if task.status is Status.WAITING and task.stage == pipelines[task.id].stages[0].name
    ]


def waiting_at_pr_gate(task: Task, pipeline: Pipeline) -> bool:
    return waiting_gate_kind(task, pipeline) is StageKind.PUBLISH_PR and task.pr_url is not None


def pr_event(task: Task, state: PrState) -> Event | None:
    if state == task.pr_state:
        return None
    match state:
        case PrState.MERGED:
            return Approve()
        case PrState.CLOSED:
            return Cancel()
        case PrState.CHANGES_REQUESTED:
            return Reject(pr_state=PrState.CHANGES_REQUESTED)
        case PrState.OPEN:
            return PrObserved(PrState.OPEN)
        case _:
            assert_never(state)


def waiting_at_thread_gate(task: Task, pipeline: Pipeline) -> bool:
    if task.stage is None or task.status is not Status.WAITING or task.thread_id is None:
        return False
    stage = _stage(pipeline, task.stage)
    return stage.kind is StageKind.AGENT and stage.gate is GateMode.HUMAN


def gate_window_start(journal: Sequence[JournalEntry], stage: str) -> datetime | None:
    starts = [entry.at for entry in journal if entry.to_stage == stage and starts_run(entry)]
    return starts[-1] if starts else None


def waiting_since(journal: Sequence[JournalEntry], stage: str) -> datetime | None:
    starts = [
        entry.at
        for entry in journal
        if entry.to_stage == stage and entry.to_status is Status.WAITING
    ]
    return starts[-1] if starts else None


def clicked_gate_label(questions: Sequence[AnsweredQuestion], since: datetime) -> str | None:
    offered = {GATE_APPROVE_LABEL, GATE_REJECT_LABEL}
    decisions = [
        question
        for question in questions
        if question.completed_at >= since and offered <= set(question.options)
    ]
    if not decisions:
        return None
    chosen = {answer for answer in decisions[-1].answers.values() if answer in offered}
    return chosen.pop() if len(chosen) == 1 else None


def unknown_stages(task: Task, pipeline: Pipeline) -> list[str]:
    known = {stage.name for stage in pipeline.stages}
    named = [task.stage] if task.stage is not None else []
    named.extend(task.stage_attempts)
    return list(dict.fromkeys(name for name in named if name not in known))


class DecisionReason(StrEnum):
    SLOT_FREE = "slot_free"
    WIP_CAP = "wip_cap"
    STAGE_CAP = "stage_cap"
    MAX_RUNNING = "max_running"
    HELD = "held"
    RUNNING = "running"
    TERMINAL = "terminal"
    NOT_DISPATCHABLE = "not_dispatchable"
    BACKOFF = "backoff"
    TASK_BUDGET = "task_budget"
    DAILY_BUDGET = "daily_budget"
    DRAINING = "draining"
    USAGE_LIMIT = "usage_limit"


@dataclass(frozen=True, slots=True)
class DispatchDecision:
    task_id: str
    stage: str | None
    reason: DecisionReason


def _skip_reason(status: Status) -> DecisionReason:
    if status is Status.HELD:
        return DecisionReason.HELD
    if status is Status.RUNNING:
        return DecisionReason.RUNNING
    if status in FINISHED_STATUSES:
        return DecisionReason.TERMINAL
    return DecisionReason.NOT_DISPATCHABLE


def _wip_capped_stage(pipeline: Pipeline) -> str | None:
    stages = pipeline.stages
    publish = next((i for i, s in enumerate(stages) if s.kind is StageKind.PUBLISH_PR), None)
    if publish is None:
        return None
    last_gate = max((i for i in range(publish) if stages[i].gate is not GateMode.NONE), default=-1)
    return stages[last_gate + 1].name


def _drain_reason(task: Task, is_draining: bool) -> DecisionReason | None:
    if is_draining and is_unstarted(task):
        return DecisionReason.DRAINING
    return None


def _usage_reason(is_usage_paused: bool) -> DecisionReason | None:
    return DecisionReason.USAGE_LIMIT if is_usage_paused else None


def _pause_reason(
    task: Task, config: FactoryConfig, now: datetime, is_day_over_budget: bool
) -> DecisionReason | None:
    if is_day_over_budget:
        return DecisionReason.DAILY_BUDGET
    if config.budget_usd.is_task_over(task.cost_usd):
        return DecisionReason.TASK_BUDGET
    if task.not_before is not None and task.not_before > now:
        return DecisionReason.BACKOFF
    return None


def decide_dispatches(
    tasks: Sequence[Task],
    pipelines: Mapping[str, Pipeline],
    config: FactoryConfig,
    now: datetime,
    is_day_over_budget: bool = False,
    is_draining: bool = False,
    is_usage_paused: bool = False,
) -> list[DispatchDecision]:
    running_by_stage: dict[str, int] = {}
    for running in tasks:
        if running.status is Status.RUNNING and running.stage is not None:
            running_by_stage[running.stage] = running_by_stage.get(running.stage, 0) + 1
    review_count = len(tasks_at_review_gate(tasks, pipelines))
    candidates = sorted(
        (t for t in tasks if t.status is Status.QUEUED),
        key=lambda t: (t.kind is not TaskKind.FEATURE, t.priority, t.created_at, t.id),
    )
    others = sorted((t for t in tasks if t.status is not Status.QUEUED), key=lambda t: t.id)

    decisions: list[DispatchDecision] = []
    for candidate in candidates:
        assert candidate.stage is not None, "a queued task always has a stage (L22)"
        stage = candidate.stage
        reason = (
            _usage_reason(is_usage_paused)
            or _drain_reason(candidate, is_draining)
            or _pause_reason(candidate, config, now, is_day_over_budget)
            or _slot_reason(
                config,
                _wip_capped_stage(pipelines[candidate.id]),
                stage,
                running_by_stage,
                review_count,
            )
        )
        if reason is DecisionReason.SLOT_FREE:
            running_by_stage[stage] = running_by_stage.get(stage, 0) + 1
            decisions.append(DispatchDecision(candidate.id, stage, reason))
        else:
            decisions.append(DispatchDecision(candidate.id, None, reason))
    decisions.extend(DispatchDecision(t.id, None, _skip_reason(t.status)) for t in others)
    return decisions


def _slot_reason(
    config: FactoryConfig,
    wip_capped_stage: str | None,
    stage: str,
    running_by_stage: Mapping[str, int],
    review_count: int,
) -> DecisionReason:
    if stage == wip_capped_stage and review_count >= config.wip_review_cap:
        return DecisionReason.WIP_CAP
    stage_cap = config.stage_caps.get(stage)
    if stage_cap is not None and running_by_stage.get(stage, 0) >= stage_cap:
        return DecisionReason.STAGE_CAP
    if sum(running_by_stage.values()) >= config.max_running:
        return DecisionReason.MAX_RUNNING
    return DecisionReason.SLOT_FREE
