from dataclasses import dataclass

import pytest
from factories import FIXED_NOW, make_task

from code_factory.lifecycle import (
    Answer,
    Approve,
    BudgetExceeded,
    Cancel,
    ChangesRequested,
    Dispatch,
    Event,
    Hold,
    IllegalTransitionError,
    ImplementDone,
    NeedsHuman,
    PrClosed,
    PrMerged,
    Published,
    QuestionsAsked,
    RebaseConflict,
    RebasedClean,
    Reject,
    Resume,
    Retry,
    RunFailed,
    SpecReady,
    VerifyFailed,
    VerifyPassed,
    event_kind,
    transition,
)
from code_factory.models import (
    PARKED_STATES,
    Gate,
    ResumeStateError,
    RunLease,
    Stage,
    Task,
    TaskState,
)

RUN = RunLease(id="run-1", sent_at=FIXED_NOW)
MAX_ATTEMPTS = 3
RUNNING = [TaskState.ALIGNING, TaskState.IMPLEMENTING, TaskState.VERIFYING]
S = TaskState


@dataclass(frozen=True)
class Case:
    case_id: str
    task: Task
    event: Event
    expected: Task


def at(
    state: TaskState,
    *,
    resume_state: TaskState = S.IMPLEMENTING,
    **fields: object,
) -> Task:
    is_parked = state in PARKED_STATES
    base = make_task(state, resume_state=resume_state if is_parked else None)
    return base.model_copy(update=fields)


def case(case_id: str, task: Task, event: Event, to: TaskState, **fields: object) -> Case:
    expected = task.model_copy(update={"state": to, **fields})
    return Case(case_id, task, event, expected)


def entered(task: Task, stage: Stage) -> dict[str, object]:
    stage_attempts = {**task.stage_attempts, stage: task.stage_attempts.get(stage, 0) + 1}
    return {"attempt": 1, "stage_attempts": stage_attempts, "run": None}


def build_cases() -> list[Case]:
    cases: list[Case] = []

    queued = at(S.QUEUED)
    cases.append(
        case(
            "queued + dispatch -> aligning",
            queued,
            Dispatch(RUN),
            S.ALIGNING,
            **{**entered(queued, Stage.ALIGN), "run": RUN},
        )
    )
    approved = at(S.APPROVED, stage_attempts={Stage.ALIGN: 1})
    cases.append(
        case(
            "approved + dispatch -> implementing",
            approved,
            Dispatch(RUN),
            S.IMPLEMENTING,
            **{**entered(approved, Stage.IMPLEMENT), "run": RUN},
        )
    )

    aligning_human = at(S.ALIGNING, run=RUN, attempt=1)
    cases.append(
        case(
            "aligning + spec ready, gate human -> awaiting_approval",
            aligning_human,
            SpecReady(ambiguity=0.0, max_ambiguity=0.2),
            S.AWAITING_APPROVAL,
            run=None,
        )
    )
    aligning_auto = at(S.ALIGNING, run=RUN, attempt=1, gate=Gate.AUTO)
    for label, ambiguity in (("below", 0.1), ("equal", 0.2)):
        cases.append(
            case(
                f"aligning + spec ready, gate auto, ambiguity {label} threshold -> approved",
                aligning_auto,
                SpecReady(ambiguity=ambiguity, max_ambiguity=0.2),
                S.APPROVED,
                run=None,
            )
        )
    cases.append(
        case(
            "aligning + spec ready, gate auto, ambiguity above threshold -> awaiting_approval",
            aligning_auto,
            SpecReady(ambiguity=0.3, max_ambiguity=0.2),
            S.AWAITING_APPROVAL,
            run=None,
        )
    )

    for state in (S.ALIGNING, S.IMPLEMENTING):
        asking = at(state, run=RUN, attempt=1)
        cases.append(
            case(
                f"{state} + questions asked -> blocked",
                asking,
                QuestionsAsked(),
                S.BLOCKED,
                resume_state=state,
                run=None,
            )
        )

    cases.append(
        case(
            "awaiting_approval + approve -> approved",
            at(S.AWAITING_APPROVAL),
            Approve(),
            S.APPROVED,
        )
    )
    for needs_respec in (False, True):
        cases.append(
            case(
                f"awaiting_approval + reject, needs_respec {needs_respec} -> queued",
                at(S.AWAITING_APPROVAL),
                Reject(needs_respec=needs_respec),
                S.QUEUED,
            )
        )

    implementing = at(S.IMPLEMENTING, run=RUN, attempt=2, stage_attempts={Stage.IMPLEMENT: 1})
    cases.append(
        case(
            "implementing + implement done -> verifying",
            implementing,
            ImplementDone(),
            S.VERIFYING,
            **entered(implementing, Stage.VERIFY),
        )
    )

    verifying = at(S.VERIFYING, run=RUN, attempt=1, stage_attempts={Stage.IMPLEMENT: 1})
    cases.append(
        case(
            "verifying + verify passed -> rebasing",
            verifying,
            VerifyPassed(base_sha="abc123"),
            S.REBASING,
            verified_base_sha="abc123",
            run=None,
        )
    )
    cases.append(
        case(
            "verifying + verify failed, attempts left -> implementing",
            verifying,
            VerifyFailed(error="red", max_attempts=MAX_ATTEMPTS),
            S.IMPLEMENTING,
            **entered(verifying, Stage.IMPLEMENT),
            last_error="red",
        )
    )
    exhausted = at(S.VERIFYING, run=RUN, stage_attempts={Stage.IMPLEMENT: MAX_ATTEMPTS})
    cases.append(
        case(
            "verifying + verify failed, attempts exhausted -> failed",
            exhausted,
            VerifyFailed(error="red", max_attempts=MAX_ATTEMPTS),
            S.FAILED,
            last_error="red",
            run=None,
        )
    )
    cases.append(
        case(
            "verifying + needs human -> blocked",
            verifying,
            NeedsHuman(),
            S.BLOCKED,
            resume_state=S.VERIFYING,
            run=None,
        )
    )

    rebasing = at(S.REBASING, verified_base_sha="abc123")
    cases.append(
        case(
            "rebasing + published -> awaiting_review",
            rebasing,
            Published(pr_url="https://github.com/o/r/pull/1"),
            S.AWAITING_REVIEW,
            pr_url="https://github.com/o/r/pull/1",
        )
    )
    cases.append(
        case(
            "rebasing + rebased clean -> verifying",
            rebasing,
            RebasedClean(),
            S.VERIFYING,
            **entered(rebasing, Stage.VERIFY),
        )
    )
    cases.append(
        case(
            "rebasing + rebase conflict -> blocked",
            rebasing,
            RebaseConflict(),
            S.BLOCKED,
            resume_state=S.REBASING,
        )
    )

    review = at(S.AWAITING_REVIEW, stage_attempts={Stage.IMPLEMENT: 1}, pr_url="u")
    cases.append(case("awaiting_review + pr merged -> done", review, PrMerged(), S.DONE))
    cases.append(
        case(
            "awaiting_review + reject -> implementing",
            review,
            Reject(needs_respec=False),
            S.IMPLEMENTING,
            **entered(review, Stage.IMPLEMENT),
        )
    )
    cases.append(
        case(
            "awaiting_review + reject needing respec -> queued",
            review,
            Reject(needs_respec=True),
            S.QUEUED,
        )
    )
    cases.append(
        case(
            "awaiting_review + changes requested -> implementing",
            review,
            ChangesRequested(),
            S.IMPLEMENTING,
            **entered(review, Stage.IMPLEMENT),
        )
    )
    cases.append(case("awaiting_review + pr closed -> cancelled", review, PrClosed(), S.CANCELLED))

    for state in RUNNING:
        retrying = at(state, run=RUN, attempt=1)
        cases.append(
            case(
                f"{state} + run failed, attempts left -> {state}",
                retrying,
                RunFailed(error="crash", max_attempts=MAX_ATTEMPTS),
                state,
                attempt=2,
                run=None,
                last_error="crash",
            )
        )
        spent = at(state, run=RUN, attempt=MAX_ATTEMPTS)
        cases.append(
            case(
                f"{state} + run failed, attempts exhausted -> failed",
                spent,
                RunFailed(error="crash", max_attempts=MAX_ATTEMPTS),
                S.FAILED,
                run=None,
                last_error="crash",
            )
        )
        cases.append(
            case(
                f"{state} + budget exceeded -> failed",
                retrying,
                BudgetExceeded(error="over budget"),
                S.FAILED,
                run=None,
                last_error="over budget",
            )
        )

    holdable = [
        S.QUEUED,
        S.ALIGNING,
        S.AWAITING_APPROVAL,
        S.APPROVED,
        S.IMPLEMENTING,
        S.VERIFYING,
        S.REBASING,
        S.AWAITING_REVIEW,
        S.FAILED,
    ]
    for state in holdable:
        running = RUN if state in RUNNING else None
        cases.append(
            case(
                f"{state} + hold -> held",
                at(state, run=running),
                Hold(),
                S.HELD,
                resume_state=state,
            )
        )

    for prior in (S.QUEUED, S.IMPLEMENTING, S.AWAITING_REVIEW, S.FAILED):
        cases.append(
            case(
                f"held + resume -> {prior}",
                at(S.HELD, resume_state=prior),
                Resume(),
                prior,
                resume_state=None,
            )
        )

    for prior in (S.ALIGNING, S.IMPLEMENTING, S.VERIFYING, S.REBASING):
        cases.append(
            case(
                f"blocked + answer -> {prior}",
                at(S.BLOCKED, resume_state=prior),
                Answer(),
                prior,
                resume_state=None,
            )
        )

    failed = at(
        S.FAILED,
        attempt=3,
        stage_attempts={Stage.IMPLEMENT: 3},
        last_error="crash",
        run=RUN,
    )
    cases.append(
        case(
            "failed + retry -> queued",
            failed,
            Retry(),
            S.QUEUED,
            attempt=0,
            stage_attempts={},
            run=None,
            last_error=None,
        )
    )

    for state in TaskState:
        if state in (S.DONE, S.CANCELLED):
            continue
        running = RUN if state in RUNNING else None
        cases.append(
            case(
                f"{state} + cancel -> cancelled",
                at(state, run=running),
                Cancel(),
                S.CANCELLED,
                resume_state=None,
                run=None,
            )
        )

    return cases


CASES = build_cases()

ONE_OF_EACH: list[Event] = [
    Dispatch(RUN),
    SpecReady(ambiguity=0.1, max_ambiguity=0.2),
    QuestionsAsked(),
    Approve(),
    Reject(),
    ImplementDone(),
    VerifyPassed(base_sha="abc123"),
    VerifyFailed(error="red", max_attempts=MAX_ATTEMPTS),
    NeedsHuman(),
    Published(pr_url="u"),
    RebasedClean(),
    RebaseConflict(),
    PrMerged(),
    ChangesRequested(),
    PrClosed(),
    RunFailed(error="crash", max_attempts=MAX_ATTEMPTS),
    BudgetExceeded(error="over budget"),
    Hold(),
    Resume(),
    Answer(),
    Retry(),
    Cancel(),
]

NON_TERMINAL: list[TaskState] = [state for state in TaskState if state not in (S.DONE, S.CANCELLED)]
LEGAL_STATES: dict[str, set[TaskState]] = {
    "dispatch": {S.QUEUED, S.APPROVED},
    "spec_ready": {S.ALIGNING},
    "questions_asked": {S.ALIGNING, S.IMPLEMENTING},
    "approve": {S.AWAITING_APPROVAL},
    "reject": {S.AWAITING_APPROVAL, S.AWAITING_REVIEW},
    "implement_done": {S.IMPLEMENTING},
    "verify_passed": {S.VERIFYING},
    "verify_failed": {S.VERIFYING},
    "needs_human": {S.VERIFYING},
    "published": {S.REBASING},
    "rebased_clean": {S.REBASING},
    "rebase_conflict": {S.REBASING},
    "pr_merged": {S.AWAITING_REVIEW},
    "changes_requested": {S.AWAITING_REVIEW},
    "pr_closed": {S.AWAITING_REVIEW},
    "run_failed": set(RUNNING),
    "budget_exceeded": set(RUNNING),
    "hold": set(NON_TERMINAL) - {S.HELD, S.BLOCKED},
    "resume": {S.HELD},
    "answer": {S.BLOCKED},
    "retry": {S.FAILED},
    "cancel": set(NON_TERMINAL),
}
ILLEGAL_PAIRS = [
    (state, event)
    for state in TaskState
    for event in ONE_OF_EACH
    if state not in LEGAL_STATES[event_kind(event)]
]


@pytest.mark.parametrize("c", CASES, ids=lambda c: c.case_id)
def test_transition_table_row(c: Case) -> None:
    assert transition(c.task, c.event) == c.expected


@pytest.mark.parametrize("c", CASES, ids=lambda c: c.case_id)
def test_transition_does_not_mutate_input(c: Case) -> None:
    before = c.task.model_dump()

    transition(c.task, c.event)

    assert c.task.model_dump() == before


@pytest.mark.parametrize("c", CASES, ids=lambda c: c.case_id)
def test_result_is_validated(c: Case) -> None:
    result = transition(c.task, c.event)

    assert Task.model_validate(result.model_dump()) == result


@pytest.mark.parametrize("c", CASES, ids=lambda c: c.case_id)
def test_every_table_row_is_in_legal_set(c: Case) -> None:
    assert c.task.state in LEGAL_STATES[event_kind(c.event)]


def test_legal_set_covers_every_event_kind() -> None:
    assert {event_kind(event) for event in ONE_OF_EACH} == set(LEGAL_STATES)


@pytest.mark.parametrize(
    ("state", "event"),
    ILLEGAL_PAIRS,
    ids=[f"{state} + {event_kind(event)}" for state, event in ILLEGAL_PAIRS],
)
def test_illegal_pairs_raise(state: TaskState, event: Event) -> None:
    task = at(state)
    before = task.model_dump()

    with pytest.raises(IllegalTransitionError) as raised:
        transition(task, event)

    assert str(raised.value) == f"illegal transition: {state} + {event_kind(event)}"
    assert task.model_dump() == before


@pytest.mark.parametrize(
    ("state", "event_name"),
    [
        (S.HELD, "hold"),
        (S.BLOCKED, "hold"),
        (S.QUEUED, "approve"),
        (S.DONE, "cancel"),
        (S.CANCELLED, "cancel"),
    ],
)
def test_named_illegal_pairs_are_in_illegal_set(state: TaskState, event_name: str) -> None:
    assert any(s == state and event_kind(e) == event_name for s, e in ILLEGAL_PAIRS)


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        (Approve(), "approve"),
        (RunFailed(error="x", max_attempts=1), "run_failed"),
        (PrMerged(), "pr_merged"),
        (RebasedClean(), "rebased_clean"),
    ],
)
def test_event_kind_is_snake_case(event: Event, expected: str) -> None:
    assert event_kind(event) == expected


def test_parked_task_without_resume_state_is_rejected_on_resume() -> None:
    corrupt = Task.model_construct(**{**at(S.QUEUED).model_dump(), "state": S.HELD})

    with pytest.raises(ResumeStateError):
        transition(corrupt, Resume())
