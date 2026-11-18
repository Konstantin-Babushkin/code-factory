from dataclasses import dataclass
from datetime import datetime, timedelta

import pytest
from factories import FIXED_NOW, make_pipeline, make_task, resume_for
from journals import created, dispatch, end, line

from code_factory.lifecycle import (
    Answer,
    Approve,
    BudgetExceeded,
    Cancel,
    ChecksFailed,
    Dispatch,
    Event,
    Hold,
    IllegalTransitionError,
    NeedsHuman,
    Position,
    PrObserved,
    Reject,
    Resume,
    Retry,
    RunFailed,
    RunProgress,
    SetupFailed,
    StageDone,
    StageNotInPipelineError,
    UsageLimited,
    count_started_runs,
    crashed_run,
    describe_position,
    ends_run,
    enters_pr_gate,
    event_kind,
    failure_kind,
    has_run_in_flight,
    initial_position,
    is_conveyor_work,
    is_final_entry,
    needs_human,
    next_run_id,
    pr_event,
    run_key,
    stage_spec,
    starts_run,
    tasks_at_review_gate,
    transition,
    unknown_stages,
    waiting_at_pr_gate,
    waiting_gate_kind,
    waiting_since,
)
from code_factory.models import (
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
)
from code_factory.pipeline import default_pipeline
from code_factory.status import FINISHED_STATUSES, PARKED_STATUSES, Status

DISCUSS_RUN = RunLease(id="discuss:1", run_dir="01-discuss")
RUN = RunLease(id="implement:1", run_dir="01-implement")
S = Status
PIPELINE = default_pipeline()
FAILURES = {"run_checks": 1, "ai_review": 2}
MAX_ATTEMPTS = 3
MAX_AMBIGUITY = 0.2
BACKOFF_END = FIXED_NOW + timedelta(seconds=60)


AUTO_PIPELINE = make_pipeline(
    StageSpec(
        name="spec",
        kind=StageKind.AGENT,
        prompt="spec.md",
        gate=GateMode.AUTO,
        gate_field="ambiguity",
    ),
    StageSpec(name="build", kind=StageKind.COMMAND),
)


def done(
    outcome: Outcome = Outcome.OK,
    *,
    run_id: str = RUN.id,
    max_attempts: int = MAX_ATTEMPTS,
    gate_value: float | None = None,
    error: str | None = None,
    not_before: datetime | None = None,
    cost_usd: float | None = 0.0,
) -> StageDone:
    return StageDone(
        run_id, outcome, max_attempts, MAX_AMBIGUITY, gate_value, error, not_before, cost_usd
    )


def lease_for(task: Task) -> RunLease:
    return RunLease(id=next_run_id(task), run_dir=f"01-{task.stage}")


def lease_id_of(task: Task) -> str:
    assert task.run is not None
    return task.run.id


@dataclass(frozen=True)
class Case:
    case_id: str
    task: Task
    event: Event
    expected: Task
    pipeline: Pipeline = PIPELINE


def at(stage: str, status: Status, **fields: object) -> Task:
    resume_status = S.RUNNING if status in PARKED_STATUSES else None
    base = make_task(status, stage=stage, resume_status=resume_status)
    return base.model_copy(update=fields)


def case(
    case_id: str,
    task: Task,
    event: Event,
    to_stage: str | None,
    to: Status,
    *,
    pipeline: Pipeline = PIPELINE,
    **fields: object,
) -> Case:
    expected = task.model_copy(update={"stage": to_stage, "status": to, **fields})
    return Case(case_id, task, event, expected, pipeline)


def build_cases() -> list[Case]:
    cases: list[Case] = []

    cases.append(
        case(
            "discuss:queued + dispatch -> discuss:running",
            at("discuss", S.QUEUED),
            Dispatch(DISCUSS_RUN),
            "discuss",
            S.RUNNING,
            attempt=1,
            run=DISCUSS_RUN,
        )
    )
    cases.append(
        case(
            "implement:queued + dispatch -> implement:running, failure count kept",
            at("implement", S.QUEUED, stage_attempts=FAILURES),
            Dispatch(RUN),
            "implement",
            S.RUNNING,
            attempt=1,
            run=RUN,
        )
    )
    cases.append(
        case(
            "implement:running + stage_done ok -> rebase:queued",
            at("implement", S.RUNNING, run=RUN),
            done(),
            "rebase",
            S.QUEUED,
            run=None,
        )
    )
    cases.append(
        case(
            "discuss:running + stage_done ok -> discuss:waiting (gate human)",
            at("discuss", S.RUNNING, run=RUN),
            done(),
            "discuss",
            S.WAITING,
            run=None,
        )
    )

    for value, target, label in (
        (0.1, ("build", S.QUEUED), "below"),
        (MAX_AMBIGUITY, ("build", S.QUEUED), "equal to"),
        (0.2000001, ("spec", S.WAITING), "just above"),
        (0.3, ("spec", S.WAITING), "above"),
        (None, ("spec", S.WAITING), "missing against"),
    ):
        cases.append(
            case(
                f"spec:running + stage_done ok, value {label} threshold -> {target[0]}:{target[1]}",
                at("spec", S.RUNNING, run=RUN),
                done(gate_value=value),
                target[0],
                target[1],
                pipeline=AUTO_PIPELINE,
                run=None,
            )
        )

    cases.append(
        case(
            "run_checks:running + stage_done fail -> implement:queued (on_fail)",
            at("run_checks", S.RUNNING, run=RUN),
            done(Outcome.FAIL, error="tests red"),
            "implement",
            S.QUEUED,
            run=None,
            stage_attempts={"run_checks": 1},
            last_error="tests red",
        )
    )
    cases.append(
        case(
            "implement:running + stage_done fail -> implement:queued (no on_fail)",
            at("implement", S.RUNNING, run=RUN, stage_attempts={"implement": 1}),
            done(Outcome.FAIL, error="no diff"),
            "implement",
            S.QUEUED,
            run=None,
            stage_attempts={"implement": 2},
            last_error="no diff",
        )
    )
    cases.append(
        case(
            "run_checks:running + stage_done fail, second failure -> implement:queued",
            at("run_checks", S.RUNNING, run=RUN, stage_attempts={"run_checks": 1}),
            done(Outcome.FAIL, error="tests red"),
            "implement",
            S.QUEUED,
            run=None,
            stage_attempts={"run_checks": 2},
            last_error="tests red",
        )
    )
    cases.append(
        case(
            "run_checks:running + stage_done fail, third failure -> run_checks:failed",
            at("run_checks", S.RUNNING, run=RUN, stage_attempts={"run_checks": 2}),
            done(Outcome.FAIL, error="tests red"),
            "run_checks",
            S.FAILED,
            run=None,
            stage_attempts={"run_checks": 3},
            last_error="tests red",
        )
    )
    cases.append(
        case(
            "run_checks:running + stage_done fail, target count does not gate",
            at("run_checks", S.RUNNING, run=RUN, stage_attempts={"implement": 5}),
            done(Outcome.FAIL, error="tests red"),
            "implement",
            S.QUEUED,
            run=None,
            stage_attempts={"implement": 5, "run_checks": 1},
            last_error="tests red",
        )
    )
    cases.append(
        case(
            "implement:running + stage_done fail at its cap, no on_fail -> implement:failed",
            at("implement", S.RUNNING, run=RUN, stage_attempts={"implement": 2}),
            done(Outcome.FAIL, error="no diff"),
            "implement",
            S.FAILED,
            run=None,
            stage_attempts={"implement": 3},
            last_error="no diff",
        )
    )

    for outcome in (Outcome.NEEDS_HUMAN, Outcome.QUESTIONS):
        cases.append(
            case(
                f"implement:running + stage_done {outcome} -> implement:blocked",
                at("implement", S.RUNNING, run=RUN, stage_attempts=FAILURES),
                done(outcome),
                "implement",
                S.BLOCKED,
                resume_status=S.QUEUED,
                run=None,
            )
        )

    cases.append(
        case(
            "implement:running + run_failed with attempts left -> implement:queued with backoff",
            at("implement", S.RUNNING, run=RUN, attempt=1),
            RunFailed(RUN.id, "stalled", MAX_ATTEMPTS, not_before=BACKOFF_END),
            "implement",
            S.QUEUED,
            run=None,
            last_error="stalled",
            stage_attempts={"implement": 1},
            not_before=BACKOFF_END,
        )
    )
    cases.append(
        case(
            "implement:running + run_failed at the cap -> implement:failed without backoff",
            at("implement", S.RUNNING, run=RUN, attempt=3, stage_attempts={"implement": 2}),
            RunFailed(RUN.id, "crash", MAX_ATTEMPTS, not_before=BACKOFF_END),
            "implement",
            S.FAILED,
            run=None,
            last_error="crash",
            stage_attempts={"implement": 3},
        )
    )
    cases.append(
        case(
            "implement:queued + setup_failed with attempts left -> implement:queued with backoff",
            at("implement", S.QUEUED, attempt=1, cost_usd=0.5),
            SetupFailed("no spec", MAX_ATTEMPTS, not_before=BACKOFF_END),
            "implement",
            S.QUEUED,
            last_error="no spec",
            stage_attempts={"implement": 1},
            not_before=BACKOFF_END,
        )
    )
    cases.append(
        case(
            "implement:queued + setup_failed at the cap -> implement:failed without backoff",
            at(
                "implement",
                S.QUEUED,
                stage_attempts={"implement": 2},
                not_before=BACKOFF_END,
            ),
            SetupFailed("no spec", MAX_ATTEMPTS, not_before=BACKOFF_END),
            "implement",
            S.FAILED,
            last_error="no spec",
            stage_attempts={"implement": 3},
            not_before=None,
        )
    )
    cases.append(
        case(
            "implement:running + run_failed shares the budget with stage_done fail",
            at("implement", S.RUNNING, run=RUN, attempt=1, stage_attempts={"implement": 1}),
            RunFailed(RUN.id, "stalled", 2),
            "implement",
            S.FAILED,
            run=None,
            last_error="stalled",
            stage_attempts={"implement": 2},
        )
    )
    cases.append(
        case(
            "run_checks:running + stage_done fail with backoff -> implement:queued with backoff",
            at("run_checks", S.RUNNING, run=RUN),
            done(Outcome.FAIL, error="tests red", not_before=BACKOFF_END),
            "implement",
            S.QUEUED,
            run=None,
            stage_attempts={"run_checks": 1},
            last_error="tests red",
            not_before=BACKOFF_END,
        )
    )
    cases.append(
        case(
            "run_checks:running + stage_done ok -> no backoff carried to the next stage",
            at("run_checks", S.RUNNING, run=RUN),
            done(not_before=BACKOFF_END),
            "run_e2e",
            S.QUEUED,
            run=None,
        )
    )
    cases.append(
        case(
            "implement:running + stage_done ok adds the run cost",
            at("implement", S.RUNNING, run=RUN, cost_usd=0.1),
            done(cost_usd=0.2),
            "rebase",
            S.QUEUED,
            run=None,
            cost_usd=0.3,
        )
    )
    cases.append(
        case(
            "implement:running + stage_done fail adds the run cost",
            at("implement", S.RUNNING, run=RUN, cost_usd=1.5),
            done(Outcome.FAIL, error="no diff", cost_usd=0.25),
            "implement",
            S.QUEUED,
            run=None,
            stage_attempts={"implement": 1},
            last_error="no diff",
            cost_usd=1.75,
        )
    )
    cases.append(
        case(
            "implement:running + stage_done questions adds the run cost",
            at("implement", S.RUNNING, run=RUN, cost_usd=0.5),
            done(Outcome.QUESTIONS, cost_usd=0.5),
            "implement",
            S.BLOCKED,
            resume_status=S.QUEUED,
            run=None,
            cost_usd=1.0,
        )
    )
    cases.append(
        case(
            "implement:running + stage_done ok with an unknown run cost keeps the task cost",
            at("implement", S.RUNNING, run=RUN, cost_usd=0.1),
            done(cost_usd=None),
            "rebase",
            S.QUEUED,
            run=None,
            cost_usd=0.1,
        )
    )
    cases.append(
        case(
            "implement:running + run_failed with an unknown run cost keeps the task cost",
            at("implement", S.RUNNING, run=RUN, attempt=1, cost_usd=0.1),
            RunFailed(RUN.id, "stalled", MAX_ATTEMPTS, not_before=BACKOFF_END, cost_usd=None),
            "implement",
            S.QUEUED,
            run=None,
            last_error="stalled",
            stage_attempts={"implement": 1},
            not_before=BACKOFF_END,
            cost_usd=0.1,
        )
    )
    cases.append(
        case(
            "implement:running + run_failed adds the run cost",
            at("implement", S.RUNNING, run=RUN, attempt=1, cost_usd=0.1),
            RunFailed(RUN.id, "stalled", MAX_ATTEMPTS, not_before=BACKOFF_END, cost_usd=0.2),
            "implement",
            S.QUEUED,
            run=None,
            last_error="stalled",
            stage_attempts={"implement": 1},
            not_before=BACKOFF_END,
            cost_usd=0.3,
        )
    )
    cases.append(
        case(
            "implement:running + run_failed at the cap adds the run cost",
            at(
                "implement",
                S.RUNNING,
                run=RUN,
                attempt=3,
                stage_attempts={"implement": 2},
                cost_usd=2.0,
            ),
            RunFailed(RUN.id, "crash", MAX_ATTEMPTS, cost_usd=1.0),
            "implement",
            S.FAILED,
            run=None,
            last_error="crash",
            stage_attempts={"implement": 3},
            cost_usd=3.0,
        )
    )
    cases.append(
        case(
            "implement:queued with backoff + dispatch -> implement:running, backoff cleared",
            at("implement", S.QUEUED, attempt=1, not_before=BACKOFF_END),
            Dispatch(RunLease(id="implement:2", run_dir="02-implement")),
            "implement",
            S.RUNNING,
            attempt=2,
            run=RunLease(id="implement:2", run_dir="02-implement"),
            not_before=None,
        )
    )
    cases.append(
        case(
            "implement:queued with backoff + hold -> implement:held, backoff kept",
            at("implement", S.QUEUED, attempt=1, not_before=BACKOFF_END),
            Hold(),
            "implement",
            S.HELD,
            resume_status=S.QUEUED,
        )
    )
    cases.append(
        case(
            "implement:held from queued + resume -> implement:queued, backoff kept",
            at(
                "implement",
                S.HELD,
                attempt=1,
                resume_status=S.QUEUED,
                not_before=BACKOFF_END,
            ),
            Resume(),
            "implement",
            S.QUEUED,
            resume_status=None,
        )
    )
    cases.append(
        case(
            "implement:queued with backoff + cancel -> cancelled, backoff cleared",
            at("implement", S.QUEUED, attempt=1, not_before=BACKOFF_END),
            Cancel(),
            None,
            S.CANCELLED,
            resume_status=None,
            run=None,
            not_before=None,
        )
    )
    cases.append(
        case(
            "implement:failed + retry -> implement:queued, stale backoff cleared",
            at("implement", S.FAILED, attempt=3, not_before=BACKOFF_END),
            Retry(),
            "implement",
            S.QUEUED,
            attempt=0,
            stage_attempts={},
            run=None,
            last_error=None,
            not_before=None,
        )
    )
    cases.append(
        case(
            "implement:blocked + answer -> implement:queued, stale backoff cleared",
            at("implement", S.BLOCKED, resume_status=S.QUEUED, not_before=BACKOFF_END),
            Answer(),
            "implement",
            S.QUEUED,
            resume_status=None,
            not_before=None,
        )
    )
    cases.append(
        case(
            "implement:running + budget_exceeded -> implement:failed, failure count kept",
            at("implement", S.RUNNING, run=RUN, stage_attempts=FAILURES),
            BudgetExceeded("over budget"),
            "implement",
            S.FAILED,
            run=None,
            last_error="over budget",
        )
    )

    cases.append(
        case(
            "implement:queued + budget_exceeded -> implement:failed, failure count kept",
            at("implement", S.QUEUED, attempt=2, stage_attempts=FAILURES, cost_usd=15.0),
            BudgetExceeded("task budget 15.00 USD reached"),
            "implement",
            S.FAILED,
            last_error="task budget 15.00 USD reached",
        )
    )
    cases.append(
        case(
            "implement:queued with backoff + budget_exceeded -> implement:failed, backoff cleared",
            at("implement", S.QUEUED, attempt=1, not_before=BACKOFF_END),
            BudgetExceeded("task budget 15.00 USD reached"),
            "implement",
            S.FAILED,
            last_error="task budget 15.00 USD reached",
            not_before=None,
        )
    )
    cases.append(
        case(
            "implement:running + budget_exceeded adds the run cost",
            at("implement", S.RUNNING, run=RUN, cost_usd=14.5),
            BudgetExceeded("task budget 15.00 USD reached", cost_usd=0.5),
            "implement",
            S.FAILED,
            run=None,
            last_error="task budget 15.00 USD reached",
            cost_usd=15.0,
        )
    )
    cases.append(
        case(
            "implement:running + budget_exceeded with an unknown run cost keeps the task cost",
            at("implement", S.RUNNING, run=RUN, cost_usd=14.5),
            BudgetExceeded("task budget 15.00 USD reached", cost_usd=None),
            "implement",
            S.FAILED,
            run=None,
            last_error="task budget 15.00 USD reached",
            cost_usd=14.5,
        )
    )
    cases.append(
        case(
            "human_review:waiting + pr_observed open -> human_review:waiting, PR state recorded",
            at("human_review", S.WAITING, pr_url="https://example.test/pr/1"),
            PrObserved(PrState.OPEN),
            "human_review",
            S.WAITING,
            pr_state=PrState.OPEN,
        )
    )
    cases.append(
        case(
            "human_review:waiting + reject for changes requested -> implement:queued, PR recorded",
            at("human_review", S.WAITING, pr_state=PrState.OPEN),
            Reject(pr_state=PrState.CHANGES_REQUESTED),
            "implement",
            S.QUEUED,
            pr_state=PrState.CHANGES_REQUESTED,
        )
    )
    cases.append(
        case(
            "human_review:waiting + reject respec for changes requested -> discuss:queued",
            at("human_review", S.WAITING),
            Reject(needs_respec=True, pr_state=PrState.CHANGES_REQUESTED),
            "discuss",
            S.QUEUED,
            pr_state=PrState.CHANGES_REQUESTED,
        )
    )
    cases.append(
        case(
            "human_review:waiting + operator reject keeps the recorded PR state",
            at("human_review", S.WAITING, pr_state=PrState.OPEN),
            Reject(),
            "implement",
            S.QUEUED,
        )
    )
    cases.append(
        case(
            "implement:running + run_progress with a PR state records it",
            at("implement", S.RUNNING, run=RUN),
            RunProgress(RUN.id, RUN, RunFacts(pr_state=PrState.OPEN)),
            "implement",
            S.RUNNING,
            pr_state=PrState.OPEN,
        )
    )

    cases.append(
        case(
            "implement:blocked + answer -> implement:queued, failure count kept",
            at("implement", S.BLOCKED, resume_status=S.QUEUED, stage_attempts=FAILURES),
            Answer(),
            "implement",
            S.QUEUED,
            resume_status=None,
        )
    )
    cases.append(
        case(
            "run_checks:failed + retry -> run_checks:queued, budget restored",
            at(
                "run_checks",
                S.FAILED,
                attempt=3,
                stage_attempts={"run_checks": 3},
                last_error="tests red",
            ),
            Retry(),
            "run_checks",
            S.QUEUED,
            attempt=0,
            stage_attempts={},
            run=None,
            last_error=None,
        )
    )

    for stage, next_stage in (("discuss", "plan"), ("plan", "implement")):
        waiting = at(stage, S.WAITING, run=RUN, stage_attempts=FAILURES)
        cases.append(
            case(
                f"{stage}:waiting + approve -> {next_stage}:queued",
                waiting,
                Approve(),
                next_stage,
                S.QUEUED,
                run=None,
            )
        )
    last = at("human_review", S.WAITING, stage_attempts=FAILURES)
    cases.append(case("human_review:waiting + approve -> done", last, Approve(), None, S.DONE))

    plan_waiting = at("plan", S.WAITING, stage_attempts=FAILURES)
    cases.append(
        case(
            "plan:waiting + reject -> plan:queued, failure count kept",
            plan_waiting,
            Reject(),
            "plan",
            S.QUEUED,
        )
    )
    review_waiting = at("human_review", S.WAITING, stage_attempts=FAILURES)
    cases.append(
        case(
            "human_review:waiting + reject -> implement:queued, failure count kept",
            review_waiting,
            Reject(),
            "implement",
            S.QUEUED,
        )
    )
    for waiting in (plan_waiting, review_waiting):
        cases.append(
            case(
                f"{waiting.stage}:waiting + reject respec -> discuss:queued, failure count kept",
                waiting,
                Reject(needs_respec=True),
                "discuss",
                S.QUEUED,
            )
        )

    for status in (S.QUEUED, S.RUNNING, S.WAITING, S.FAILED):
        running = RUN if status is S.RUNNING else None
        cases.append(
            case(
                f"implement:{status} + hold -> implement:held, resume_status {status}",
                at("implement", status, run=running, stage_attempts=FAILURES),
                Hold(),
                "implement",
                S.HELD,
                resume_status=status,
            )
        )

    for status in (S.QUEUED, S.RUNNING, S.WAITING, S.FAILED):
        held = at("implement", S.HELD, resume_status=status, run=RUN, stage_attempts=FAILURES)
        cases.append(
            case(
                f"implement:held + resume -> implement:{status}",
                held,
                Resume(),
                "implement",
                status,
                resume_status=None,
            )
        )

    for status in (S.QUEUED, S.RUNNING, S.WAITING, S.BLOCKED, S.FAILED, S.HELD):
        running = RUN if status is S.RUNNING else None
        cases.append(
            case(
                f"implement:{status} + cancel -> cancelled",
                at("implement", status, run=running, stage_attempts=FAILURES),
                Cancel(),
                None,
                S.CANCELLED,
                resume_status=None,
                run=None,
            )
        )
    cases.append(
        case(
            "implement:running + usage_limited -> implement:queued with the same attempts",
            at(
                "implement",
                S.RUNNING,
                run=RUN,
                attempt=2,
                stage_attempts={"implement": 1},
                last_error="earlier",
            ),
            UsageLimited(RUN.id, BACKOFF_END),
            "implement",
            S.QUEUED,
            run=None,
            not_before=BACKOFF_END,
        )
    )
    cases.append(
        case(
            "implement:running + usage_limited adds the run cost",
            at("implement", S.RUNNING, run=RUN, attempt=1, cost_usd=0.1),
            UsageLimited(RUN.id, BACKOFF_END, cost_usd=0.2),
            "implement",
            S.QUEUED,
            run=None,
            not_before=BACKOFF_END,
            cost_usd=0.3,
        )
    )
    cases.append(
        case(
            "implement:running + usage_limited with an unknown run cost keeps the task cost",
            at("implement", S.RUNNING, run=RUN, attempt=1, cost_usd=0.1),
            UsageLimited(RUN.id, BACKOFF_END, cost_usd=None),
            "implement",
            S.QUEUED,
            run=None,
            not_before=BACKOFF_END,
            cost_usd=0.1,
        )
    )

    return cases


CASES = build_cases()

ONE_OF_EACH: list[Event] = [
    Dispatch(RUN),
    done(),
    RunProgress(RUN.id, RUN, RunFacts()),
    Approve(),
    Reject(),
    ChecksFailed("ci red", MAX_ATTEMPTS),
    Hold(),
    Resume(),
    Cancel(),
    RunFailed(RUN.id, "crash", MAX_ATTEMPTS),
    UsageLimited(RUN.id, BACKOFF_END),
    SetupFailed("no spec", MAX_ATTEMPTS),
    BudgetExceeded("over budget"),
    PrObserved(PrState.OPEN),
    Answer(),
    Retry(),
]
LEGAL_STATUSES: dict[str, set[Status]] = {
    "dispatch": {S.QUEUED},
    "stage_done": {S.RUNNING},
    "run_progress": {S.RUNNING},
    "run_failed": {S.RUNNING},
    "usage_limited": {S.RUNNING},
    "setup_failed": {S.QUEUED},
    "budget_exceeded": {S.QUEUED, S.RUNNING},
    "pr_observed": {S.WAITING},
    "approve": {S.WAITING},
    "reject": {S.WAITING},
    "checks_failed": {S.WAITING},
    "hold": {S.QUEUED, S.RUNNING, S.WAITING, S.FAILED},
    "resume": {S.HELD},
    "answer": {S.BLOCKED},
    "retry": {S.FAILED},
    "cancel": set(Status) - FINISHED_STATUSES,
}
ILLEGAL_PAIRS = [
    (status, event)
    for status in Status
    for event in ONE_OF_EACH
    if status not in LEGAL_STATUSES[event_kind(event)]
]


def position_of(status: Status) -> tuple[str | None, Status]:
    return (None if status in FINISHED_STATUSES else "implement", status)


@pytest.mark.parametrize("c", CASES, ids=lambda c: c.case_id)
def test_transition_table_row(c: Case) -> None:
    assert transition(c.task, c.event, c.pipeline) == c.expected


@pytest.mark.parametrize("c", CASES, ids=lambda c: c.case_id)
def test_transition_does_not_mutate_input(c: Case) -> None:
    before = c.task.model_dump()

    transition(c.task, c.event, c.pipeline)

    assert c.task.model_dump() == before


@pytest.mark.parametrize("c", CASES, ids=lambda c: c.case_id)
def test_result_is_validated(c: Case) -> None:
    result = transition(c.task, c.event, c.pipeline)

    assert Task.model_validate(result.model_dump()) == result


@pytest.mark.parametrize("c", CASES, ids=lambda c: c.case_id)
def test_every_table_row_is_in_legal_set(c: Case) -> None:
    assert c.task.status in LEGAL_STATUSES[event_kind(c.event)]


def test_legal_set_covers_every_event_kind() -> None:
    assert {event_kind(event) for event in ONE_OF_EACH} == set(LEGAL_STATUSES)


@pytest.mark.parametrize(
    ("status", "event"),
    ILLEGAL_PAIRS,
    ids=[f"{status} + {event_kind(event)}" for status, event in ILLEGAL_PAIRS],
)
def test_illegal_pairs_raise(status: Status, event: Event) -> None:
    stage, _ = position_of(status)
    task = at(stage, status) if stage else make_task(status)
    before = task.model_dump()

    with pytest.raises(IllegalTransitionError) as raised:
        transition(task, event, PIPELINE)

    position = describe_position(stage, status)
    assert str(raised.value) == f"illegal transition: {position} + {event_kind(event)}"
    assert (raised.value.stage, raised.value.status, raised.value.event) == (stage, status, event)
    assert task.model_dump() == before


@pytest.mark.parametrize(
    ("status", "event_name"),
    [
        (S.HELD, "hold"),
        (S.BLOCKED, "hold"),
        (S.QUEUED, "approve"),
        (S.DONE, "cancel"),
        (S.CANCELLED, "cancel"),
    ],
)
def test_named_illegal_pairs_are_in_illegal_set(status: Status, event_name: str) -> None:
    assert any(s == status and event_kind(e) == event_name for s, e in ILLEGAL_PAIRS)


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        (Approve(), "approve"),
        (Reject(), "reject"),
        (Cancel(), "cancel"),
        (RunFailed("implement:1", "x", 1), "run_failed"),
        (SetupFailed("x", 1), "setup_failed"),
        (BudgetExceeded("x"), "budget_exceeded"),
        (PrObserved(PrState.OPEN), "pr_observed"),
    ],
)
def test_event_kind_is_snake_case(event: Event, expected: str) -> None:
    assert event_kind(event) == expected


def test_held_task_without_resume_status_is_rejected_on_resume() -> None:
    corrupt = Task.model_construct(**{**at("implement", S.QUEUED).model_dump(), "status": S.HELD})

    with pytest.raises(ResumeStatusError):
        transition(corrupt, Resume(), PIPELINE)


def test_blocked_task_without_resume_status_is_rejected_on_answer() -> None:
    corrupt = Task.model_construct(
        **{**at("implement", S.QUEUED).model_dump(), "status": S.BLOCKED}
    )

    with pytest.raises(ResumeStatusError):
        transition(corrupt, Answer(), PIPELINE)


def test_approve_on_a_stage_missing_from_the_pipeline_raises() -> None:
    task = at("deploy", S.WAITING)

    with pytest.raises(ValueError, match="deploy"):
        transition(task, Approve(), PIPELINE)


def test_approve_on_the_last_stage_of_a_one_stage_pipeline_finishes() -> None:
    only = make_pipeline(StageSpec(name="build", kind=StageKind.COMMAND))

    result = transition(at("build", S.WAITING), Approve(), only)

    assert (result.stage, result.status) == (None, S.DONE)


def test_reject_goes_to_the_stage_on_reject_of_a_custom_pipeline() -> None:
    custom = make_pipeline(
        StageSpec(name="build", kind=StageKind.COMMAND),
        StageSpec(name="polish", kind=StageKind.COMMAND),
        StageSpec(name="ship", kind=StageKind.PUBLISH_PR, on_reject="polish"),
    )

    result = transition(at("ship", S.WAITING), Reject(), custom)

    assert (result.stage, result.status) == ("polish", S.QUEUED)


def test_checks_failed_queues_the_on_reject_stage_and_counts_an_attempt() -> None:
    waiting = at("human_review", S.WAITING, pr_state=PrState.OPEN)

    result = transition(waiting, ChecksFailed("ci: lint", MAX_ATTEMPTS), PIPELINE)

    assert (result.stage, result.status) == ("implement", S.QUEUED)
    assert result.stage_attempts == {"human_review": 1}
    assert result.last_error == "ci: lint"


def test_checks_failed_counts_on_top_of_earlier_failures() -> None:
    waiting = at("human_review", S.WAITING, stage_attempts={"human_review": 1, "ai_review": 2})

    result = transition(waiting, ChecksFailed("ci: lint", MAX_ATTEMPTS), PIPELINE)

    assert result.stage_attempts == {"human_review": 2, "ai_review": 2}
    assert result.status is S.QUEUED


def test_checks_failed_at_the_attempt_cap_fails_the_task() -> None:
    waiting = at(
        "human_review",
        S.WAITING,
        stage_attempts={"human_review": MAX_ATTEMPTS - 1},
        not_before=BACKOFF_END,
    )

    result = transition(waiting, ChecksFailed("ci: lint", MAX_ATTEMPTS), PIPELINE)

    assert (result.stage, result.status) == ("human_review", S.FAILED)
    assert result.stage_attempts == {"human_review": MAX_ATTEMPTS}
    assert result.last_error == "ci: lint"
    assert (result.run, result.not_before) == (None, None)


def test_checks_failed_when_not_waiting_is_illegal() -> None:
    with pytest.raises(IllegalTransitionError):
        transition(at("human_review", S.QUEUED), ChecksFailed("ci: lint", MAX_ATTEMPTS), PIPELINE)


def test_initial_position_is_the_first_stage_queued() -> None:
    assert initial_position(PIPELINE) == Position("discuss", S.QUEUED)


def test_initial_position_follows_the_pipeline_not_the_default() -> None:
    only = make_pipeline(StageSpec(name="build", kind=StageKind.COMMAND))

    assert initial_position(only) == Position("build", S.QUEUED)


@pytest.mark.parametrize(
    ("stage", "status", "expected"),
    [
        ("discuss", S.QUEUED, "discuss:queued"),
        ("human_review", S.WAITING, "human_review:waiting"),
        (None, S.DONE, "done"),
        (None, S.CANCELLED, "cancelled"),
    ],
)
def test_describe_position(stage: str | None, status: Status, expected: str) -> None:
    assert describe_position(stage, status) == expected


@pytest.mark.parametrize(
    ("task", "expected"),
    [
        pytest.param(at("human_review", S.WAITING), StageKind.PUBLISH_PR, id="review waiting"),
        pytest.param(at("discuss", S.WAITING), StageKind.AGENT, id="discuss waiting"),
        pytest.param(at("discuss", S.QUEUED), None, id="queued"),
        pytest.param(at("human_review", S.RUNNING), None, id="running"),
        pytest.param(make_task(S.DONE), None, id="done"),
    ],
)
def test_waiting_gate_kind(task: Task, expected: StageKind | None) -> None:
    assert waiting_gate_kind(task, PIPELINE) is expected


@pytest.mark.parametrize(
    ("task", "pipeline", "expected"),
    [
        pytest.param(at("implement", S.QUEUED), PIPELINE, [], id="known stage"),
        pytest.param(make_task(S.DONE), PIPELINE, [], id="finished without stage"),
        pytest.param(at("deploy", S.QUEUED), PIPELINE, ["deploy"], id="unknown stage"),
        pytest.param(
            at("implement", S.QUEUED, stage_attempts={"run_checks": 1, "lint": 2}),
            PIPELINE,
            ["lint"],
            id="unknown stage_attempts key",
        ),
        pytest.param(
            at("deploy", S.QUEUED, stage_attempts={"deploy": 1}),
            PIPELINE,
            ["deploy"],
            id="same unknown name reported once",
        ),
    ],
)
def test_unknown_stages(task: Task, pipeline: Pipeline, expected: list[str]) -> None:
    assert unknown_stages(task, pipeline) == expected


def next_event(task: Task) -> Event:
    match task.status:
        case Status.QUEUED:
            return Dispatch(lease_for(task))
        case Status.RUNNING:
            return done(run_id=lease_id_of(task))
        case Status.WAITING:
            return Approve()
        case _:
            pytest.fail(f"walk cannot continue from {task.status}")


def walk_to_done(pipeline: Pipeline) -> tuple[list[str], Task]:
    first = initial_position(pipeline)
    task = make_task(first.status, stage=first.stage or "")
    visited = [describe_position(task.stage, task.status)]
    while task.status is not S.DONE:
        task = transition(task, next_event(task), pipeline)
        visited.append(describe_position(task.stage, task.status))
        assert len(visited) < 100
    return visited, task


def test_default_pipeline_walks_from_queued_to_done() -> None:
    visited, final = walk_to_done(PIPELINE)

    assert visited == [
        "discuss:queued",
        "discuss:running",
        "discuss:waiting",
        "plan:queued",
        "plan:running",
        "plan:waiting",
        "implement:queued",
        "implement:running",
        "rebase:queued",
        "rebase:running",
        "run_checks:queued",
        "run_checks:running",
        "run_e2e:queued",
        "run_e2e:running",
        "ai_review:queued",
        "ai_review:running",
        "acceptance_run:queued",
        "acceptance_run:running",
        "human_review:queued",
        "human_review:running",
        "human_review:waiting",
        "done",
    ]
    assert final.stage_attempts == {}


def test_stage_done_ok_on_the_last_gate_free_stage_finishes() -> None:
    ship_last = make_pipeline(
        StageSpec(name="build", kind=StageKind.COMMAND),
        StageSpec(name="ship", kind=StageKind.PUBLISH_PR),
    )

    result = transition(at("ship", S.RUNNING, run=RUN), done(), ship_last)

    assert (result.stage, result.status, result.run) == (None, S.DONE, None)


@pytest.mark.parametrize(
    ("stage", "expected_stage", "expected_status"),
    [
        pytest.param("build", "ship", S.QUEUED, id="next stage"),
        pytest.param("ship", None, S.DONE, id="done"),
    ],
)
def test_advance_clears_last_error(
    stage: str, expected_stage: str | None, expected_status: Status
) -> None:
    pipeline = make_pipeline(
        StageSpec(name="build", kind=StageKind.COMMAND),
        StageSpec(name="ship", kind=StageKind.PUBLISH_PR),
    )

    result = transition(at(stage, S.RUNNING, run=RUN, last_error="tests red"), done(), pipeline)

    assert (result.stage, result.status) == (expected_stage, expected_status)
    assert result.last_error is None


def advance_until(task: Task, pipeline: Pipeline, stage: str, status: Status) -> Task:
    for _ in range(100):
        if (task.stage, task.status) == (stage, status):
            return task
        task = transition(task, next_event(task), pipeline)
    pytest.fail(f"never reached {describe_position(stage, status)}")


def test_rejects_do_not_consume_the_failure_budget() -> None:
    rejected = transition(at("human_review", S.WAITING), Reject(), PIPELINE)
    assert (rejected.stage, rejected.status, rejected.stage_attempts) == ("implement", S.QUEUED, {})

    back = advance_until(rejected, PIPELINE, "human_review", S.WAITING)
    rejected_again = transition(back, Reject(), PIPELINE)
    assert (rejected_again.stage, rejected_again.status, rejected_again.stage_attempts) == (
        "implement",
        S.QUEUED,
        {},
    )

    at_verify = advance_until(rejected_again, PIPELINE, "run_checks", S.QUEUED)
    running = transition(at_verify, Dispatch(lease_for(at_verify)), PIPELINE)
    failed = transition(
        running,
        done(Outcome.FAIL, run_id=lease_id_of(running), max_attempts=2, error="tests red"),
        PIPELINE,
    )

    assert (failed.stage, failed.status) == ("implement", S.QUEUED)
    assert failed.stage_attempts == {"run_checks": 1}
    assert failed.last_error == "tests red"


def test_failure_cap_ends_at_failed_and_retry_restores_the_budget() -> None:
    almost = at("run_checks", S.RUNNING, run=RUN, stage_attempts={"run_checks": 1})

    failed = transition(almost, done(Outcome.FAIL, max_attempts=2, error="tests red"), PIPELINE)
    assert (failed.stage, failed.status, failed.stage_attempts) == (
        "run_checks",
        S.FAILED,
        {"run_checks": 2},
    )

    retried = transition(failed, Retry(), PIPELINE)
    assert (retried.stage, retried.status, retried.stage_attempts) == ("run_checks", S.QUEUED, {})

    running = advance_until(retried, PIPELINE, "run_checks", S.RUNNING)
    again = transition(
        running,
        done(Outcome.FAIL, run_id=lease_id_of(running), max_attempts=2, error="tests red"),
        PIPELINE,
    )
    assert (again.stage, again.status) == ("implement", S.QUEUED)
    assert again.stage_attempts == {"run_checks": 1}


def test_two_stage_pipeline_with_a_human_gate_walks_to_done() -> None:
    build_ship = make_pipeline(
        StageSpec(name="build", kind=StageKind.COMMAND),
        StageSpec(name="ship", kind=StageKind.PUBLISH_PR, gate=GateMode.HUMAN),
    )

    visited, final = walk_to_done(build_ship)

    assert visited == [
        "build:queued",
        "build:running",
        "ship:queued",
        "ship:running",
        "ship:waiting",
        "done",
    ]
    assert final.stage_attempts == {}


def test_gate_free_pipeline_walks_to_done_without_approve() -> None:
    gate_free = make_pipeline(
        StageSpec(name="one", kind=StageKind.COMMAND),
        StageSpec(name="two", kind=StageKind.COMMAND),
        StageSpec(name="three", kind=StageKind.COMMAND),
    )

    visited, _ = walk_to_done(gate_free)

    assert not any(position.endswith(":waiting") for position in visited)
    assert visited[-1] == "done"


def test_next_run_id_is_the_stage_and_the_next_attempt() -> None:
    assert run_key("implement", 3) == "implement:3"
    assert next_run_id(at("implement", S.QUEUED, attempt=2)) == "implement:3"
    assert next_run_id(at("discuss", S.QUEUED)) == "discuss:1"


def test_dispatch_with_a_lease_key_that_is_not_the_next_one_is_illegal() -> None:
    task = at("discuss", S.QUEUED)
    stale = RunLease(id="discuss:2", run_dir="01-discuss")

    with pytest.raises(IllegalTransitionError):
        transition(task, Dispatch(stale), PIPELINE)


def test_dispatch_counts_one_more_attempt_than_the_task_had() -> None:
    task = at("implement", S.QUEUED, attempt=2)

    running = transition(task, Dispatch(lease_for(task)), PIPELINE)

    assert (running.attempt, running.run) == (3, lease_for(task))


def test_a_replayed_stage_done_with_an_old_run_id_is_illegal() -> None:
    running = at("discuss", S.RUNNING, run=DISCUSS_RUN, attempt=1)
    waiting = transition(running, done(run_id=DISCUSS_RUN.id), PIPELINE)
    next_up = transition(waiting, Approve(), PIPELINE)
    second_run = transition(next_up, Dispatch(lease_for(next_up)), PIPELINE)

    with pytest.raises(IllegalTransitionError):
        transition(second_run, done(run_id=DISCUSS_RUN.id), PIPELINE)


def test_stage_done_for_another_run_is_illegal() -> None:
    task = at("discuss", S.RUNNING, run=DISCUSS_RUN, attempt=1)

    with pytest.raises(IllegalTransitionError):
        transition(task, done(run_id="discuss:2"), PIPELINE)


def test_stage_done_on_a_running_task_without_a_lease_is_illegal() -> None:
    task = at("discuss", S.RUNNING, run=None, attempt=1)

    with pytest.raises(IllegalTransitionError):
        transition(task, done(run_id="discuss:1"), PIPELINE)


def test_run_progress_replaces_the_lease_and_copies_the_facts() -> None:
    task = at("discuss", S.RUNNING, run=DISCUSS_RUN, attempt=1)
    progressed = DISCUSS_RUN.model_copy(update={"agent_run_id": "run-1", "sent_at": FIXED_NOW})
    facts = RunFacts(thread_id="thread-1", branch="cf/T-0001-x")

    result = transition(task, RunProgress(DISCUSS_RUN.id, progressed, facts), PIPELINE)

    assert result == task.model_copy(
        update={"run": progressed, "thread_id": "thread-1", "branch": "cf/T-0001-x"}
    )


def test_run_progress_keeps_known_facts_when_the_new_ones_are_empty() -> None:
    task = at("discuss", S.RUNNING, run=DISCUSS_RUN, attempt=1, thread_id="thread-1")

    result = transition(task, RunProgress(DISCUSS_RUN.id, DISCUSS_RUN, RunFacts()), PIPELINE)

    assert result == task


def test_run_progress_on_a_waiting_task_is_illegal() -> None:
    task = at("discuss", S.WAITING)

    with pytest.raises(IllegalTransitionError):
        transition(task, RunProgress(DISCUSS_RUN.id, DISCUSS_RUN, RunFacts()), PIPELINE)


@pytest.mark.parametrize(
    ("event_run_id", "lease"),
    [
        pytest.param("discuss:2", DISCUSS_RUN, id="event names another run"),
        pytest.param(
            DISCUSS_RUN.id, DISCUSS_RUN.model_copy(update={"id": "discuss:2"}), id="lease"
        ),
    ],
)
def test_run_progress_for_another_run_is_illegal(event_run_id: str, lease: RunLease) -> None:
    task = at("discuss", S.RUNNING, run=DISCUSS_RUN, attempt=1)

    with pytest.raises(IllegalTransitionError):
        transition(task, RunProgress(event_run_id, lease, RunFacts()), PIPELINE)


@pytest.mark.parametrize(
    ("task", "expected"),
    [
        pytest.param(at("discuss", S.RUNNING, run=DISCUSS_RUN), True, id="running with lease"),
        pytest.param(at("discuss", S.RUNNING, run=None), False, id="running without lease"),
        pytest.param(at("discuss", S.QUEUED), False, id="queued"),
    ],
)
def test_has_run_in_flight(task: Task, expected: bool) -> None:
    assert has_run_in_flight(task) is expected


OTHER_DISCUSS_RUN = RunLease(id="discuss:2", run_dir="02-discuss")
SENT_DISCUSS_RUN = DISCUSS_RUN.model_copy(update={"sent_at": FIXED_NOW})


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        pytest.param(
            at("discuss", S.RUNNING, run=DISCUSS_RUN), at("discuss", S.QUEUED), None, id="ended"
        ),
        pytest.param(at("discuss", S.WAITING), at("discuss", S.WAITING), None, id="at a gate"),
        pytest.param(
            at("discuss", S.QUEUED),
            at("discuss", S.RUNNING, run=DISCUSS_RUN),
            DISCUSS_RUN,
            id="dispatched by the step",
        ),
        pytest.param(
            at("discuss", S.RUNNING, run=DISCUSS_RUN),
            at("discuss", S.RUNNING, run=SENT_DISCUSS_RUN),
            SENT_DISCUSS_RUN,
            id="same run with saved progress",
        ),
        pytest.param(
            at("discuss", S.RUNNING, run=DISCUSS_RUN),
            at("discuss", S.RUNNING, run=OTHER_DISCUSS_RUN),
            None,
            id="another run",
        ),
    ],
)
def test_crashed_run_is_the_live_lease_the_step_held(
    before: Task, after: Task, expected: RunLease | None
) -> None:
    assert crashed_run(before, after) == expected


def test_stage_spec_finds_a_stage_by_name_or_raises() -> None:
    assert stage_spec(PIPELINE, "plan").name == "plan"
    with pytest.raises(StageNotInPipelineError):
        stage_spec(PIPELINE, "deploy")


def test_a_failed_run_waits_in_queued_and_the_next_dispatch_numbers_the_next_attempt() -> None:
    running = at("implement", S.RUNNING, run=RUN, attempt=1)

    queued = transition(
        running, RunFailed(RUN.id, "stalled", MAX_ATTEMPTS, not_before=BACKOFF_END), PIPELINE
    )
    redispatched = transition(queued, Dispatch(lease_for(queued)), PIPELINE)

    assert lease_for(queued).id == "implement:2"
    assert (redispatched.status, redispatched.attempt, redispatched.not_before) == (
        S.RUNNING,
        2,
        None,
    )


def test_dispatching_a_failed_run_with_the_old_lease_key_is_illegal() -> None:
    running = at("implement", S.RUNNING, run=RUN, attempt=1)
    queued = transition(
        running, RunFailed(RUN.id, "stalled", MAX_ATTEMPTS, not_before=BACKOFF_END), PIPELINE
    )

    with pytest.raises(IllegalTransitionError):
        transition(queued, Dispatch(RUN), PIPELINE)


def test_setup_failed_never_touches_the_attempt_the_cost_or_the_next_run_id() -> None:
    queued = at("implement", S.QUEUED, attempt=2, cost_usd=1.5)

    after = transition(
        queued, SetupFailed("no spec", MAX_ATTEMPTS, not_before=BACKOFF_END), PIPELINE
    )

    assert (after.attempt, after.cost_usd, after.run) == (2, 1.5, None)
    assert next_run_id(after) == next_run_id(queued)


def test_retry_recovers_a_task_failed_by_setup_failed() -> None:
    queued = at("implement", S.QUEUED, stage_attempts={"implement": 2})
    failed = transition(queued, SetupFailed("no spec", MAX_ATTEMPTS), PIPELINE)

    retried = transition(failed, Retry(), PIPELINE)

    assert (failed.status, failed.last_error) == (S.FAILED, "no spec")
    assert (retried.status, retried.stage, retried.stage_attempts, retried.attempt) == (
        S.QUEUED,
        "implement",
        {},
        0,
    )


def test_run_failed_for_another_run_is_illegal() -> None:
    task = at("implement", S.RUNNING, run=RUN, attempt=1)

    with pytest.raises(IllegalTransitionError):
        transition(task, RunFailed("implement:9", "stalled", MAX_ATTEMPTS), PIPELINE)


def test_usage_limited_for_another_run_is_illegal() -> None:
    task = at("implement", S.RUNNING, run=RUN, attempt=1)

    with pytest.raises(IllegalTransitionError):
        transition(task, UsageLimited("implement:9", BACKOFF_END), PIPELINE)


def test_usage_limited_on_a_running_task_without_a_lease_is_illegal() -> None:
    task = at("implement", S.RUNNING, run=None, attempt=1)

    with pytest.raises(IllegalTransitionError):
        transition(task, UsageLimited(RUN.id, BACKOFF_END), PIPELINE)


def test_a_replayed_usage_limited_is_illegal_and_leaves_attempts_alone() -> None:
    running = at("implement", S.RUNNING, run=RUN, attempt=1)
    event = UsageLimited(RUN.id, BACKOFF_END)
    queued = transition(running, event, PIPELINE)

    with pytest.raises(IllegalTransitionError):
        transition(queued, event, PIPELINE)

    assert (queued.attempt, queued.stage_attempts) == (1, {})


def test_run_failed_on_a_running_task_without_a_lease_is_illegal() -> None:
    task = at("implement", S.RUNNING, run=None, attempt=1)

    with pytest.raises(IllegalTransitionError):
        transition(task, RunFailed(RUN.id, "stalled", MAX_ATTEMPTS), PIPELINE)


def test_a_replayed_run_failed_never_counts_a_failure_twice() -> None:
    running = at("implement", S.RUNNING, run=RUN, attempt=1)
    event = RunFailed(RUN.id, "stalled", MAX_ATTEMPTS, not_before=BACKOFF_END)
    queued = transition(running, event, PIPELINE)

    with pytest.raises(IllegalTransitionError):
        transition(queued, event, PIPELINE)

    assert queued.stage_attempts == {"implement": 1}


def test_a_replayed_run_failed_after_the_next_dispatch_is_illegal() -> None:
    running = at("implement", S.RUNNING, run=RUN, attempt=1)
    event = RunFailed(RUN.id, "stalled", MAX_ATTEMPTS, not_before=BACKOFF_END)
    queued = transition(running, event, PIPELINE)
    second_run = transition(queued, Dispatch(lease_for(queued)), PIPELINE)

    with pytest.raises(IllegalTransitionError):
        transition(second_run, event, PIPELINE)


def test_a_replayed_stage_done_never_counts_a_failure_twice() -> None:
    running = at("run_checks", S.RUNNING, run=RUN, attempt=1)
    event = done(Outcome.FAIL, error="tests red")
    queued = transition(running, event, PIPELINE)

    with pytest.raises(IllegalTransitionError):
        transition(queued, event, PIPELINE)

    assert queued.stage_attempts == {"run_checks": 1}


def test_a_replayed_stage_done_ok_is_illegal() -> None:
    running = at("discuss", S.RUNNING, run=DISCUSS_RUN, attempt=1)
    event = done(run_id=DISCUSS_RUN.id)
    waiting = transition(running, event, PIPELINE)

    with pytest.raises(IllegalTransitionError):
        transition(waiting, event, PIPELINE)


REVIEW_URL = "https://example.test/pr/1"


@pytest.mark.parametrize(
    ("recorded", "observed", "expected"),
    [
        pytest.param(None, PrState.MERGED, Approve(), id="merged -> approve"),
        pytest.param(None, PrState.CLOSED, Cancel(), id="closed -> cancel"),
        pytest.param(
            None,
            PrState.CHANGES_REQUESTED,
            Reject(pr_state=PrState.CHANGES_REQUESTED),
            id="changes requested -> reject",
        ),
        pytest.param(None, PrState.OPEN, PrObserved(PrState.OPEN), id="open -> observed"),
        pytest.param(PrState.OPEN, PrState.MERGED, Approve(), id="merged after open -> approve"),
        pytest.param(
            PrState.OPEN,
            PrState.CHANGES_REQUESTED,
            Reject(pr_state=PrState.CHANGES_REQUESTED),
            id="changes requested after open -> reject",
        ),
        pytest.param(
            PrState.CHANGES_REQUESTED,
            PrState.OPEN,
            PrObserved(PrState.OPEN),
            id="open after changes requested -> observed",
        ),
        pytest.param(
            PrState.CHANGES_REQUESTED, PrState.CHANGES_REQUESTED, None, id="same state -> nothing"
        ),
        pytest.param(PrState.OPEN, PrState.OPEN, None, id="still open -> nothing"),
    ],
)
def test_pr_event_maps_a_pr_state_at_the_final_gate_to_at_most_one_event(
    recorded: PrState | None, observed: PrState, expected: Event | None
) -> None:
    task = at("human_review", S.WAITING, pr_url=REVIEW_URL, pr_state=recorded)

    assert pr_event(task, observed) == expected


def test_a_pr_that_stays_in_changes_requested_never_rejects_twice() -> None:
    waiting = at("human_review", S.WAITING, pr_url=REVIEW_URL)
    first = pr_event(waiting, PrState.CHANGES_REQUESTED)
    assert first is not None
    rejected = transition(waiting, first, PIPELINE)
    republished = advance_until(rejected, PIPELINE, "human_review", S.WAITING)

    assert pr_event(republished, PrState.CHANGES_REQUESTED) is None


def test_a_reviewer_who_requests_changes_again_after_an_approval_round_rejects_again() -> None:
    waiting = at("human_review", S.WAITING, pr_url=REVIEW_URL, pr_state=PrState.CHANGES_REQUESTED)
    observed_open = pr_event(waiting, PrState.OPEN)
    assert observed_open is not None
    reopened = transition(waiting, observed_open, PIPELINE)

    assert pr_event(reopened, PrState.CHANGES_REQUESTED) == Reject(
        pr_state=PrState.CHANGES_REQUESTED
    )


@pytest.mark.parametrize(
    ("task", "expected"),
    [
        pytest.param(
            at("human_review", S.WAITING, pr_url=REVIEW_URL),
            True,
            id="waiting at publish with a PR",
        ),
        pytest.param(at("discuss", S.WAITING, pr_url=REVIEW_URL), False, id="waiting at discuss"),
        pytest.param(at("human_review", S.WAITING), False, id="waiting at publish without a PR"),
        pytest.param(
            at("human_review", S.RUNNING, pr_url=REVIEW_URL), False, id="running at publish"
        ),
        pytest.param(make_task(S.DONE), False, id="done"),
    ],
)
def test_waiting_at_pr_gate(task: Task, expected: bool) -> None:
    assert waiting_at_pr_gate(task, PIPELINE) is expected


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (Status.WAITING, NeedsHuman.AT_GATE),
        (Status.BLOCKED, NeedsHuman.BLOCKED),
        (Status.FAILED, NeedsHuman.FAILED),
        (Status.QUEUED, None),
        (Status.RUNNING, None),
        (Status.HELD, None),
        (Status.DONE, None),
        (Status.CANCELLED, None),
    ],
)
def test_needs_human_names_the_statuses_a_person_must_act_on(
    status: Status, expected: NeedsHuman | None
) -> None:
    assert needs_human(make_task(status, resume_status=resume_for(status))) is expected


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (S.QUEUED, True),
        (S.RUNNING, True),
        (S.WAITING, False),
        (S.BLOCKED, False),
        (S.FAILED, False),
        (S.HELD, False),
        (S.DONE, False),
        (S.CANCELLED, False),
    ],
)
def test_conveyor_work_is_queued_or_running_only(status: Status, expected: bool) -> None:
    task = make_task(status, resume_status=resume_for(status))

    assert is_conveyor_work(task) is expected


def test_tasks_at_review_gate_are_the_ones_waiting_at_a_publish_pr_stage() -> None:
    at_review = make_task(Status.WAITING, stage="human_review", task_id="T-0001")
    at_plan = make_task(Status.WAITING, stage="plan", task_id="T-0002")
    running_review = make_task(Status.RUNNING, stage="human_review", task_id="T-0003")
    tasks = [at_review, at_plan, running_review]
    pipelines = {task.id: PIPELINE for task in tasks}

    assert tasks_at_review_gate(tasks, pipelines) == [at_review]


AGENT_STAGE = StageSpec(name="implement", kind=StageKind.AGENT, prompt="implement.md")
COMMAND_STAGE = StageSpec(name="checks", kind=StageKind.COMMAND, run="true")
VERIFIER_STAGE = StageSpec(name="check_diff", kind=StageKind.AGENT, prompt="p.md", verifier=True)
ACCEPTANCE_STAGE = StageSpec(
    name="walkthrough", kind=StageKind.AGENT, prompt="p.md", acceptance=True
)
REBASE_STAGE = StageSpec(name="sync", kind=StageKind.REBASE)


def finished_with(outcome: Outcome) -> StageDone:
    return StageDone(run_id="x:1", outcome=outcome, max_attempts=3, max_ambiguity=0.2)


@pytest.mark.parametrize(
    ("event", "stage", "expected"),
    [
        pytest.param(
            finished_with(Outcome.FAIL), COMMAND_STAGE, FailureKind.CHECKS_FAILED, id="command"
        ),
        pytest.param(
            finished_with(Outcome.FAIL), VERIFIER_STAGE, FailureKind.REVIEW_REJECTED, id="verifier"
        ),
        pytest.param(
            finished_with(Outcome.FAIL),
            ACCEPTANCE_STAGE,
            FailureKind.ACCEPTANCE_FAILED,
            id="acceptance",
        ),
        pytest.param(
            finished_with(Outcome.FAIL), AGENT_STAGE, FailureKind.STAGE_FAILED, id="agent"
        ),
        pytest.param(finished_with(Outcome.FAIL), None, FailureKind.STAGE_FAILED, id="no-stage"),
        pytest.param(
            finished_with(Outcome.NEEDS_HUMAN), REBASE_STAGE, FailureKind.CONFLICT, id="rebase"
        ),
        pytest.param(finished_with(Outcome.NEEDS_HUMAN), AGENT_STAGE, None, id="needs-human-agent"),
        pytest.param(finished_with(Outcome.QUESTIONS), AGENT_STAGE, None, id="questions"),
        pytest.param(finished_with(Outcome.OK), AGENT_STAGE, None, id="ok"),
        pytest.param(
            RunFailed(run_id="x:1", error="e", max_attempts=3, is_stalled=True),
            AGENT_STAGE,
            FailureKind.STALLED,
            id="stalled",
        ),
        pytest.param(
            RunFailed(run_id="x:1", error="e", max_attempts=3),
            AGENT_STAGE,
            FailureKind.RUN_ERROR,
            id="run-error",
        ),
        pytest.param(
            UsageLimited(run_id="x:1", not_before=BACKOFF_END),
            AGENT_STAGE,
            None,
            id="usage-limited",
        ),
        pytest.param(
            SetupFailed(error="e", max_attempts=3),
            AGENT_STAGE,
            FailureKind.SETUP_FAILED,
            id="setup",
        ),
        pytest.param(
            BudgetExceeded(error="e"), AGENT_STAGE, FailureKind.BUDGET_EXCEEDED, id="budget"
        ),
        pytest.param(Reject(), AGENT_STAGE, FailureKind.HUMAN_REJECTED, id="operator-reject"),
        pytest.param(
            Reject(pr_state=PrState.CHANGES_REQUESTED),
            None,
            FailureKind.HUMAN_REJECTED,
            id="pr-changes-requested",
        ),
        pytest.param(
            ChecksFailed(error="e", max_attempts=3),
            None,
            FailureKind.CHECKS_FAILED,
            id="pr-checks-failed",
        ),
        pytest.param(Approve(), AGENT_STAGE, None, id="approve"),
        pytest.param(Cancel(), AGENT_STAGE, None, id="cancel"),
        pytest.param(Hold(), AGENT_STAGE, None, id="hold"),
        pytest.param(Resume(), AGENT_STAGE, None, id="resume"),
        pytest.param(Answer(), AGENT_STAGE, None, id="answer"),
        pytest.param(Retry(), AGENT_STAGE, None, id="retry"),
        pytest.param(Dispatch(RUN), AGENT_STAGE, None, id="dispatch"),
        pytest.param(RunProgress("x:1", RUN, RunFacts()), AGENT_STAGE, None, id="progress"),
        pytest.param(PrObserved(PrState.MERGED), AGENT_STAGE, None, id="pr-observed"),
    ],
)
def test_failure_kind_names_why_a_transition_failed(
    event: Event, stage: StageSpec | None, expected: FailureKind | None
) -> None:
    assert failure_kind(event, stage) is expected


def test_every_failure_kind_is_reachable_from_some_event() -> None:
    cases: list[tuple[Event, StageSpec | None]] = [
        (finished_with(Outcome.FAIL), COMMAND_STAGE),
        (finished_with(Outcome.FAIL), VERIFIER_STAGE),
        (finished_with(Outcome.FAIL), ACCEPTANCE_STAGE),
        (finished_with(Outcome.FAIL), AGENT_STAGE),
        (finished_with(Outcome.NEEDS_HUMAN), REBASE_STAGE),
        (RunFailed(run_id="x:1", error="e", max_attempts=3, is_stalled=True), None),
        (RunFailed(run_id="x:1", error="e", max_attempts=3), None),
        (SetupFailed(error="e", max_attempts=3), None),
        (BudgetExceeded(error="e"), None),
        (Reject(), None),
    ]
    reached = {failure_kind(event, stage) for event, stage in cases}

    assert reached == set(FailureKind)


PUBLISH_STAGE = StageSpec(name="publish", kind=StageKind.PUBLISH_PR, prompt="pr_body.md")
JOURNAL_PIPELINE = make_pipeline(AGENT_STAGE, COMMAND_STAGE, PUBLISH_STAGE)


@pytest.mark.parametrize(
    ("entry", "starts", "ends", "is_final", "enters_gate"),
    [
        pytest.param(created(0, "implement"), False, False, False, False, id="created"),
        pytest.param(
            dispatch(1, "implement", "implement:1"), True, False, False, False, id="dispatch"
        ),
        pytest.param(
            end(2, "implement", "implement:1", "checks", Status.QUEUED),
            False,
            True,
            False,
            False,
            id="finish-and-advance",
        ),
        pytest.param(
            end(
                2, "checks", "checks:1", "checks", Status.FAILED, failure=FailureKind.CHECKS_FAILED
            ),
            False,
            True,
            False,
            False,
            id="finish-to-failed",
        ),
        pytest.param(
            line(3, "implement", Status.RUNNING, "implement", Status.HELD, run_id="implement:1"),
            False,
            False,
            False,
            False,
            id="hold-inside-a-run",
        ),
        pytest.param(
            line(4, "implement", Status.HELD, "implement", Status.RUNNING, run_id="implement:1"),
            False,
            False,
            False,
            False,
            id="resume-inside-a-run",
        ),
        pytest.param(
            line(5, "implement", Status.HELD, None, Status.CANCELLED, run_id="implement:1"),
            False,
            True,
            True,
            False,
            id="cancel-a-held-run",
        ),
        pytest.param(
            line(5, "implement", Status.RUNNING, "implement", Status.BLOCKED, run_id="implement:1"),
            False,
            True,
            False,
            False,
            id="block-a-run",
        ),
        pytest.param(
            line(5, "implement", Status.BLOCKED, "implement", Status.QUEUED),
            False,
            False,
            False,
            False,
            id="answer-a-block",
        ),
        pytest.param(
            end(6, "publish", "publish:1", "publish", Status.WAITING),
            False,
            True,
            False,
            True,
            id="wait-at-publish",
        ),
        pytest.param(
            end(6, "checks", "checks:1", "checks", Status.WAITING),
            False,
            True,
            False,
            False,
            id="wait-at-another-gate",
        ),
        pytest.param(
            line(7, "publish", Status.WAITING, None, Status.DONE),
            False,
            False,
            True,
            False,
            id="approve-to-done",
        ),
        pytest.param(
            end(7, "publish", "publish:1", None, Status.DONE),
            False,
            True,
            True,
            False,
            id="finish-to-done",
        ),
    ],
)
def test_journal_predicates_tell_runs_from_the_rest_of_the_journal(
    entry: JournalEntry, starts: bool, ends: bool, is_final: bool, enters_gate: bool
) -> None:
    assert starts_run(entry) is starts
    assert ends_run(entry) is ends
    assert is_final_entry(entry) is is_final
    assert enters_pr_gate(entry, JOURNAL_PIPELINE) is enters_gate


def test_a_journal_line_naming_a_stage_the_pipeline_lacks_never_enters_the_pr_gate() -> None:
    assert (
        enters_pr_gate(end(6, "gone", "gone:1", "gone", Status.WAITING), JOURNAL_PIPELINE) is False
    )


@pytest.mark.parametrize(
    ("journal", "expected"),
    [
        pytest.param([], 0, id="empty"),
        pytest.param([created(0, "discuss")], 0, id="created-only"),
        pytest.param(
            [
                created(0, "discuss"),
                dispatch(1, "discuss", "discuss:1"),
                end(2, "discuss", "discuss:1", "plan", Status.QUEUED),
            ],
            1,
            id="one-run",
        ),
        pytest.param(
            [
                created(0, "discuss"),
                dispatch(1, "discuss", "discuss:1"),
                end(2, "discuss", "discuss:1", "discuss", Status.QUEUED),
                dispatch(3, "discuss", "discuss:2"),
                end(4, "discuss", "discuss:2", "plan", Status.WAITING),
            ],
            2,
            id="retried-run",
        ),
        pytest.param(
            [
                line(1, "plan", Status.RUNNING, "plan", Status.RUNNING, run_id="plan:1"),
                line(2, "plan", Status.WAITING, "implement", Status.QUEUED),
            ],
            0,
            id="progress-and-approve",
        ),
    ],
)
def test_count_started_runs_counts_only_dispatch_entries(
    journal: list[JournalEntry], expected: int
) -> None:
    assert count_started_runs(journal) == expected


def waiting_journal() -> list[JournalEntry]:
    return [
        created(0, "discuss"),
        dispatch(1, "human_review", "human_review:1"),
        end(2, "human_review", "human_review:1", "human_review", Status.WAITING),
        line(3, "human_review", Status.WAITING, "implement", Status.QUEUED, reason="reject"),
        dispatch(4, "human_review", "human_review:2"),
        end(5, "human_review", "human_review:2", "human_review", Status.WAITING),
        line(6, "human_review", Status.WAITING, "human_review", Status.WAITING, reason="pr"),
    ]


def test_waiting_since_is_the_last_time_the_stage_started_waiting() -> None:
    since = waiting_since(waiting_journal(), "human_review")

    assert since == FIXED_NOW + timedelta(minutes=6)


def test_waiting_since_is_none_when_the_stage_never_waited() -> None:
    assert waiting_since(waiting_journal(), "ai_review") is None
