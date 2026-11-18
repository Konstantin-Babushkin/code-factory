from collections.abc import Sequence
from datetime import datetime, timedelta

import pytest
from factories import FIXED_NOW, make_task
from pydantic import TypeAdapter, ValidationError

from code_factory.manager import (
    MANAGER_GRACE,
    MAX_MANAGER_TURNS_PER_STAGE,
    Action,
    AgreementReport,
    Candidate,
    CandidateKind,
    ClosedRecord,
    DecisionRecord,
    Hold,
    HumanOutcomeRecord,
    ManagerRecord,
    ManagerVerdict,
    VerdictKind,
    agreement_report,
    applied_turns,
    assemble_soul,
    find_candidate,
    hold_for,
    is_autonomous,
    is_awaiting_manager,
    next_action,
    settle_verdict,
)
from code_factory.models import (
    FactoryConfig,
    JournalEntry,
    ManagerConfig,
    ManagerMode,
    Outcome,
    TargetConfig,
    Task,
)
from code_factory.pipeline import default_pipeline
from code_factory.status import Status

PIPELINE = default_pipeline()
CLAUSE = ["C1"]


def waiting_task(stage: str) -> Task:
    return make_task(Status.WAITING, stage=stage).model_copy(update={"thread_id": "thread-1"})


def blocked_task() -> Task:
    return make_task(Status.BLOCKED, stage="implement", resume_status=Status.RUNNING)


def journal_entry(outcome: Outcome | None) -> JournalEntry:
    return JournalEntry(
        at=FIXED_NOW,
        from_stage="implement",
        from_status=Status.RUNNING,
        to_stage="implement",
        to_status=Status.BLOCKED,
        reason="test",
        outcome=outcome,
    )


def verdict(
    kind: VerdictKind,
    *,
    clauses: list[str] | None = None,
    reject_notes: str | None = None,
    answer_text: str | None = None,
) -> ManagerVerdict:
    return ManagerVerdict(
        verdict=kind,
        reason="because",
        clauses=CLAUSE if clauses is None else clauses,
        reject_notes=reject_notes,
        answer_text=answer_text,
    )


APPROVE = verdict(VerdictKind.APPROVE)
REJECT = verdict(VerdictKind.REJECT, reject_notes="fix it")
ANSWER = verdict(VerdictKind.ANSWER, answer_text="use sqlite")
ESCALATE = verdict(VerdictKind.ESCALATE, clauses=[])


def candidate(kind: CandidateKind = CandidateKind.GATE, journal_len: int = 4) -> Candidate:
    return Candidate(task_id="T-0001", stage="discuss", kind=kind, journal_len=journal_len)


def decision(
    verdict: ManagerVerdict,
    *,
    mode: ManagerMode = ManagerMode.SHADOW,
    is_applied: bool = False,
    decision_id: str = "T-0001-discuss-4",
    stage: str = "discuss",
) -> DecisionRecord:
    return DecisionRecord(
        kind="decision",
        decision_id=decision_id,
        task_id="T-0001",
        stage=stage,
        journal_len=4,
        mode=mode,
        verdict=verdict,
        soul_hash="abc",
        thread_id=None,
        is_applied=is_applied,
        forced_reason=None,
        at=FIXED_NOW,
    )


def human_outcome(
    outcome: VerdictKind, decision_id: str = "T-0001-discuss-4"
) -> HumanOutcomeRecord:
    return HumanOutcomeRecord(
        kind="human_outcome", decision_id=decision_id, outcome=outcome, at=FIXED_NOW
    )


@pytest.mark.parametrize(
    ("task", "journal", "expected"),
    [
        (waiting_task("discuss"), [], CandidateKind.GATE),
        (blocked_task(), [journal_entry(Outcome.QUESTIONS)], CandidateKind.QUESTIONS),
        (blocked_task(), [journal_entry(Outcome.NEEDS_HUMAN)], CandidateKind.NEEDS_HUMAN),
        (blocked_task(), [journal_entry(None)], CandidateKind.NEEDS_HUMAN),
        (blocked_task(), [], CandidateKind.NEEDS_HUMAN),
        (make_task(Status.QUEUED), [], None),
        (make_task(Status.RUNNING), [], None),
        (waiting_task("human_review"), [], None),
        (make_task(Status.DONE), [], None),
    ],
    ids=[
        "waiting at the discuss gate is a gate candidate",
        "blocked with outcome questions is a questions candidate",
        "blocked with outcome needs_human is a needs_human candidate",
        "blocked with no outcome is a needs_human candidate",
        "blocked with an empty journal is a needs_human candidate",
        "queued is no candidate",
        "running is no candidate",
        "waiting at the pr gate is no candidate",
        "done is no candidate",
    ],
)
def test_find_candidate_maps_task_state(
    task: Task, journal: Sequence[JournalEntry], expected: CandidateKind | None
) -> None:
    found = find_candidate(task, PIPELINE, journal)

    assert (found.kind if found else None) is expected


def test_find_candidate_blocked_uses_the_last_journal_outcome() -> None:
    journal = [journal_entry(Outcome.QUESTIONS), journal_entry(Outcome.NEEDS_HUMAN)]

    found = find_candidate(blocked_task(), PIPELINE, journal)

    assert found is not None
    assert found.kind is CandidateKind.NEEDS_HUMAN


def move(
    from_status: Status, to_status: Status, outcome: Outcome | None = None, stage: str = "discuss"
) -> JournalEntry:
    return JournalEntry(
        at=FIXED_NOW,
        from_stage=stage,
        from_status=from_status,
        to_stage=stage,
        to_status=to_status,
        reason="test",
        outcome=outcome,
    )


START = move(Status.QUEUED, Status.RUNNING)
AT_GATE = move(Status.RUNNING, Status.WAITING)
HOLD = move(Status.WAITING, Status.HELD)
RESUME = move(Status.HELD, Status.WAITING)
REJECTED = move(Status.WAITING, Status.QUEUED)
IMPLEMENT_START = move(Status.QUEUED, Status.RUNNING, stage="implement")
ASKED = move(Status.RUNNING, Status.BLOCKED, Outcome.QUESTIONS, stage="implement")
ANSWERED = move(Status.BLOCKED, Status.QUEUED, stage="implement")


@pytest.mark.parametrize(
    ("task", "journal", "expected"),
    [
        (waiting_task("discuss"), [START, AT_GATE], "T-0001-discuss-2"),
        (waiting_task("discuss"), [START, AT_GATE, HOLD, RESUME], "T-0001-discuss-2"),
        (
            waiting_task("discuss"),
            [START, AT_GATE, HOLD, RESUME, HOLD, RESUME],
            "T-0001-discuss-2",
        ),
        (waiting_task("discuss"), [START, AT_GATE, REJECTED, START, AT_GATE], "T-0001-discuss-5"),
        (blocked_task(), [IMPLEMENT_START, ASKED], "T-0001-implement-2"),
        (
            blocked_task(),
            [IMPLEMENT_START, ASKED, ANSWERED, IMPLEMENT_START, ASKED],
            "T-0001-implement-5",
        ),
        (waiting_task("discuss"), [journal_entry(None), journal_entry(None)], "T-0001-discuss-2"),
    ],
    ids=[
        "a gate visit is keyed on the entry that entered it",
        "a hold and resume returns to the same visit",
        "repeated holds and resumes keep the same visit",
        "a reject and a new report is a new visit",
        "a questions block is keyed on the entry that blocked",
        "a block after an answer is a new visit",
        "a journal without the entering entry falls back to its length",
    ],
)
def test_find_candidate_keys_the_decision_on_the_visit(
    task: Task, journal: Sequence[JournalEntry], expected: str
) -> None:
    found = find_candidate(task, PIPELINE, journal)

    assert found is not None
    assert found.decision_id == expected


def test_reject_without_notes_raises() -> None:
    with pytest.raises(ValidationError):
        ManagerVerdict(verdict=VerdictKind.REJECT, reason="no", clauses=CLAUSE, reject_notes="  ")


def test_answer_without_text_raises() -> None:
    with pytest.raises(ValidationError):
        ManagerVerdict(verdict=VerdictKind.ANSWER, reason="no", clauses=CLAUSE)


def test_verdict_needs_a_reason() -> None:
    with pytest.raises(ValidationError):
        ManagerVerdict(verdict=VerdictKind.APPROVE, reason="", clauses=CLAUSE)


@pytest.mark.parametrize(
    "clauses",
    [[""], ["   "], ["C1", " \n"]],
    ids=["an empty clause", "a whitespace clause", "a blank clause beside a real one"],
)
def test_verdict_with_a_blank_clause_raises(clauses: list[str]) -> None:
    with pytest.raises(ValidationError, match="blank"):
        ManagerVerdict(verdict=VerdictKind.APPROVE, reason="fits", clauses=clauses)


def test_settle_forces_an_approve_whose_clauses_are_all_blank() -> None:
    unchecked = ManagerVerdict.model_construct(
        verdict=VerdictKind.APPROVE, reason="fits", clauses=["", "  "]
    )

    settled, forced_reason = settle_verdict(unchecked, candidate(), 0)

    assert settled.verdict is VerdictKind.ESCALATE
    assert forced_reason == "approve cites no soul clause"


def test_settle_passes_an_approve_with_a_clause_through() -> None:
    settled, forced_reason = settle_verdict(APPROVE, candidate(), 0)

    assert settled == APPROVE
    assert forced_reason is None


def test_settle_forces_an_approve_with_no_clause() -> None:
    settled, forced_reason = settle_verdict(
        verdict(VerdictKind.APPROVE, clauses=[]), candidate(), 0
    )

    assert settled.verdict is VerdictKind.ESCALATE
    assert forced_reason is not None
    assert "clause" in forced_reason
    assert "approve" in settled.reason


def test_settle_forces_a_needs_human_candidate_even_for_a_valid_answer() -> None:
    settled, forced_reason = settle_verdict(ANSWER, candidate(CandidateKind.NEEDS_HUMAN), 0)

    assert settled.verdict is VerdictKind.ESCALATE
    assert forced_reason is not None


def test_settle_leaves_an_escalate_alone_on_a_needs_human_candidate() -> None:
    settled, forced_reason = settle_verdict(ESCALATE, candidate(CandidateKind.NEEDS_HUMAN), 0)

    assert settled == ESCALATE
    assert forced_reason is None


def test_settle_forces_a_reject_at_the_turn_cap_but_not_an_approve() -> None:
    capped = settle_verdict(REJECT, candidate(), MAX_MANAGER_TURNS_PER_STAGE)
    approved = settle_verdict(APPROVE, candidate(), MAX_MANAGER_TURNS_PER_STAGE)

    assert capped[0].verdict is VerdictKind.ESCALATE
    assert capped[1] is not None
    assert approved == (APPROVE, None)


def test_settle_allows_a_reject_below_the_turn_cap() -> None:
    assert settle_verdict(REJECT, candidate(), MAX_MANAGER_TURNS_PER_STAGE - 1) == (REJECT, None)


@pytest.mark.parametrize(
    ("proposed", "kind"),
    [
        (ANSWER, CandidateKind.GATE),
        (APPROVE, CandidateKind.QUESTIONS),
        (REJECT, CandidateKind.QUESTIONS),
    ],
    ids=[
        "answer on a gate is forced",
        "approve on questions is forced",
        "reject on questions is forced",
    ],
)
def test_settle_forces_a_verdict_that_does_not_fit_the_candidate(
    proposed: ManagerVerdict, kind: CandidateKind
) -> None:
    settled, forced_reason = settle_verdict(proposed, candidate(kind), 0)

    assert settled.verdict is VerdictKind.ESCALATE
    assert forced_reason is not None


def test_settle_passes_an_answer_on_a_questions_candidate() -> None:
    assert settle_verdict(ANSWER, candidate(CandidateKind.QUESTIONS), 0) == (ANSWER, None)


def test_applied_turns_counts_applied_reject_and_answer_for_that_stage_only() -> None:
    records: list[ManagerRecord] = [
        decision(REJECT, is_applied=True),
        decision(ANSWER, is_applied=True),
        decision(REJECT, is_applied=False),
        decision(APPROVE, is_applied=True),
        decision(REJECT, is_applied=True, stage="plan"),
        human_outcome(VerdictKind.REJECT),
    ]

    assert applied_turns(records, "T-0001", "discuss") == 2


@pytest.mark.parametrize(
    ("records", "mode", "expected"),
    [
        ([], ManagerMode.SHADOW, Action.RUN),
        (
            [decision(APPROVE, is_applied=True, mode=ManagerMode.AUTONOMOUS)],
            ManagerMode.AUTONOMOUS,
            Action.NONE,
        ),
        ([decision(ESCALATE, mode=ManagerMode.AUTONOMOUS)], ManagerMode.AUTONOMOUS, Action.NONE),
        ([decision(APPROVE)], ManagerMode.AUTONOMOUS, Action.APPLY_STORED),
        ([decision(APPROVE)], ManagerMode.SHADOW, Action.NONE),
        (
            [decision(APPROVE, mode=ManagerMode.AUTONOMOUS)],
            ManagerMode.AUTONOMOUS,
            Action.APPLY_STORED,
        ),
        ([decision(APPROVE, decision_id="T-0001-discuss-3")], ManagerMode.SHADOW, Action.RUN),
    ],
    ids=[
        "no decision runs the manager",
        "an applied autonomous decision is done",
        "an unapplied autonomous escalate decision is done",
        "a stored shadow decision is applied once the mode is autonomous",
        "a stored shadow decision stays stored in shadow mode",
        "an autonomous decision recorded but not applied is replayed",
        "a decision for an earlier journal state does not count",
    ],
)
def test_next_action(records: list[ManagerRecord], mode: ManagerMode, expected: Action) -> None:
    assert next_action(records, candidate(), mode) is expected


def test_agreement_counts_approve_then_human_approve_as_agreed() -> None:
    report = agreement_report([decision(APPROVE), human_outcome(VerdictKind.APPROVE)])

    assert report == AgreementReport(
        approved_total=1,
        approved_agreed=1,
        rejected_total=0,
        rejected_agreed=0,
        escalated_then_approved=0,
        escalated_then_rejected=0,
        undecided_by_human=0,
        closed=0,
        applied_approved=0,
        applied_rejected=0,
        applied_answered=0,
    )


def test_agreement_counts_approve_then_human_reject_as_not_agreed() -> None:
    report = agreement_report([decision(APPROVE), human_outcome(VerdictKind.REJECT)])

    assert (report.approved_total, report.approved_agreed) == (1, 0)


def test_agreement_counts_reject_then_human_reject_as_agreed() -> None:
    report = agreement_report([decision(REJECT), human_outcome(VerdictKind.REJECT)])

    assert (report.rejected_total, report.rejected_agreed) == (1, 1)


def test_agreement_counts_escalate_then_human_approve_only_on_its_own_line() -> None:
    report = agreement_report([decision(ESCALATE), human_outcome(VerdictKind.APPROVE)])

    assert report == AgreementReport(
        approved_total=0,
        approved_agreed=0,
        rejected_total=0,
        rejected_agreed=0,
        escalated_then_approved=1,
        escalated_then_rejected=0,
        undecided_by_human=0,
        closed=0,
        applied_approved=0,
        applied_rejected=0,
        applied_answered=0,
    )


def test_agreement_counts_escalate_then_human_reject_on_its_own_line() -> None:
    report = agreement_report([decision(ESCALATE), human_outcome(VerdictKind.REJECT)])

    assert report.escalated_then_rejected == 1


def test_agreement_counts_a_decision_with_no_human_outcome_as_undecided() -> None:
    report = agreement_report([decision(APPROVE)])

    assert (report.approved_total, report.undecided_by_human) == (0, 1)


def test_agreement_keeps_autonomous_decisions_off_the_shadow_lines() -> None:
    records: list[ManagerRecord] = [
        decision(APPROVE, mode=ManagerMode.AUTONOMOUS, is_applied=True),
        human_outcome(VerdictKind.REJECT),
    ]

    assert agreement_report(records) == AgreementReport(
        approved_total=0,
        approved_agreed=0,
        rejected_total=0,
        rejected_agreed=0,
        escalated_then_approved=0,
        escalated_then_rejected=0,
        undecided_by_human=0,
        closed=0,
        applied_approved=1,
        applied_rejected=0,
        applied_answered=0,
    )


@pytest.mark.parametrize(
    ("records", "expected"),
    [
        (
            [decision(APPROVE), decision(APPROVE), human_outcome(VerdictKind.APPROVE)],
            (1, 1, 0, 0, 0),
        ),
        (
            [decision(APPROVE), decision(REJECT), human_outcome(VerdictKind.REJECT)],
            (1, 0, 0, 0, 0),
        ),
        ([decision(REJECT), decision(REJECT)], (0, 0, 0, 0, 1)),
        (
            [
                decision(APPROVE),
                decision(APPROVE, decision_id="T-0001-discuss-5"),
                human_outcome(VerdictKind.APPROVE),
                human_outcome(VerdictKind.APPROVE, decision_id="T-0001-discuss-5"),
            ],
            (2, 2, 0, 0, 0),
        ),
    ],
    ids=[
        "a shadow decision settled twice counts once",
        "the first record of a decision wins",
        "an undecided decision settled twice is one undecided",
        "distinct decisions still count separately",
    ],
)
def test_agreement_counts_each_shadow_decision_once(
    records: list[ManagerRecord], expected: tuple[int, int, int, int, int]
) -> None:
    report = agreement_report(records)

    assert (
        report.approved_total,
        report.approved_agreed,
        report.rejected_total,
        report.rejected_agreed,
        report.undecided_by_human,
    ) == expected


def applied(verdict: ManagerVerdict, decision_id: str) -> DecisionRecord:
    return decision(verdict, mode=ManagerMode.AUTONOMOUS, is_applied=True, decision_id=decision_id)


@pytest.mark.parametrize(
    ("records", "expected"),
    [
        ([], (0, 0, 0)),
        (
            [applied(APPROVE, "T-0001-discuss-2"), applied(REJECT, "T-0001-plan-5")],
            (1, 1, 0),
        ),
        ([applied(ANSWER, "T-0001-implement-7")], (0, 0, 1)),
        (
            [applied(APPROVE, "T-0001-discuss-2"), applied(APPROVE, "T-0001-discuss-2")],
            (1, 0, 0),
        ),
        ([decision(APPROVE, mode=ManagerMode.AUTONOMOUS, is_applied=False)], (0, 0, 0)),
        ([decision(ESCALATE, mode=ManagerMode.AUTONOMOUS)], (0, 0, 0)),
        (
            [decision(APPROVE), decision(APPROVE, mode=ManagerMode.AUTONOMOUS, is_applied=True)],
            (1, 0, 0),
        ),
    ],
    ids=[
        "no decisions applies nothing",
        "an applied approve and an applied reject",
        "an applied answer",
        "a decision recorded twice counts once",
        "an unapplied autonomous decision is not counted",
        "an autonomous escalation is not counted",
        "a shadow verdict applied after the flip counts once",
    ],
)
def test_agreement_counts_applied_autonomous_decisions(
    records: list[ManagerRecord], expected: tuple[int, int, int]
) -> None:
    report = agreement_report(records)

    assert (report.applied_approved, report.applied_rejected, report.applied_answered) == expected


def closed(decision_id: str = "T-0001-discuss-4") -> ClosedRecord:
    return ClosedRecord(
        kind="closed", decision_id=decision_id, reason="task cancelled", at=FIXED_NOW
    )


def test_agreement_counts_a_closed_decision_as_closed_not_undecided() -> None:
    report = agreement_report([decision(ESCALATE), closed()])

    assert (report.closed, report.undecided_by_human) == (1, 0)


def test_agreement_counts_a_decision_closed_twice_once() -> None:
    report = agreement_report([decision(ESCALATE), closed(), closed()])

    assert (report.closed, report.undecided_by_human) == (1, 0)


def test_agreement_prefers_a_human_outcome_over_a_closed_record() -> None:
    report = agreement_report([decision(APPROVE), human_outcome(VerdictKind.APPROVE), closed()])

    assert (report.approved_agreed, report.closed, report.undecided_by_human) == (1, 0, 0)


def test_agreement_ignores_answers() -> None:
    report = agreement_report([decision(ANSWER), human_outcome(VerdictKind.ANSWER)])

    assert report.undecided_by_human == 0
    assert report.approved_total == 0


AUTONOMOUS = ManagerMode.AUTONOMOUS


def awaiting(
    *,
    found: Candidate | None = None,
    records: Sequence[ManagerRecord] = (),
    mode: ManagerMode | None = AUTONOMOUS,
    entered_at: datetime | None = FIXED_NOW,
    now: datetime = FIXED_NOW + timedelta(minutes=1),
) -> bool:
    return is_awaiting_manager(found or candidate(), records, mode, entered_at, now)


def test_no_candidate_is_not_awaiting() -> None:
    assert not is_awaiting_manager(None, [], AUTONOMOUS, FIXED_NOW, FIXED_NOW)


@pytest.mark.parametrize(
    ("is_awaiting", "expected"),
    [
        (awaiting(), True),
        (awaiting(mode=ManagerMode.SHADOW), False),
        (awaiting(mode=None), False),
        (awaiting(entered_at=None), False),
        (awaiting(now=FIXED_NOW + MANAGER_GRACE), False),
        (awaiting(now=FIXED_NOW + MANAGER_GRACE - timedelta(seconds=1)), True),
        (awaiting(records=[decision(ESCALATE, mode=AUTONOMOUS)]), False),
        (awaiting(records=[decision(APPROVE, mode=AUTONOMOUS)]), True),
    ],
    ids=[
        "autonomous within grace is awaiting",
        "shadow is not awaiting",
        "no mode is not awaiting",
        "unknown entry time is not awaiting",
        "after the grace window is not awaiting",
        "just inside the grace window is awaiting",
        "an escalate decision is not awaiting",
        "a non-escalate decision is still awaiting",
    ],
)
def test_is_awaiting_manager(is_awaiting: bool, expected: bool) -> None:
    assert is_awaiting is expected


def test_soul_puts_floor_before_global_before_project() -> None:
    soul = assemble_soul("FLOOR-TEXT", "GLOBAL-TEXT", "PROJECT-TEXT")

    assert (
        soul.text.index("FLOOR-TEXT")
        < soul.text.index("GLOBAL-TEXT")
        < soul.text.index("PROJECT-TEXT")
    )


def test_soul_hash_is_stable_for_equal_inputs_and_twelve_hex_chars() -> None:
    first = assemble_soul("f", "g", "p")
    second = assemble_soul("f", "g", "p")

    assert first.hash == second.hash
    assert len(first.hash) == 12
    int(first.hash, 16)


def test_soul_hash_changes_when_project_text_changes() -> None:
    assert assemble_soul("f", "g", "p").hash != assemble_soul("f", "g", "p2").hash


def test_soul_omits_a_missing_project_layer() -> None:
    soul = assemble_soul("f", "g", None)

    assert "Project soul" not in soul.text
    assert soul.hash != assemble_soul("f", "g", "p").hash


def test_manager_records_parse_by_kind() -> None:
    adapter = TypeAdapter[ManagerRecord](ManagerRecord)
    original = decision(APPROVE)

    assert adapter.validate_python(original.model_dump(mode="json")) == original
    assert isinstance(
        adapter.validate_python(human_outcome(VerdictKind.APPROVE).model_dump(mode="json")),
        HumanOutcomeRecord,
    )
    assert isinstance(adapter.validate_python(closed().model_dump(mode="json")), ClosedRecord)


@pytest.mark.parametrize(
    ("manager", "expected"),
    [
        (None, False),
        (ManagerConfig(provider="codex", model="checker", mode=ManagerMode.SHADOW), False),
        (ManagerConfig(provider="codex", model="checker", mode=ManagerMode.AUTONOMOUS), True),
    ],
)
def test_is_autonomous_table(manager: ManagerConfig | None, expected: bool) -> None:
    config = FactoryConfig(
        target=TargetConfig(repo_url="git@github.com:o/r.git"), yolo=True, manager=manager
    )

    assert is_autonomous(config) is expected


@pytest.mark.parametrize(
    ("is_stopped", "is_usage_paused", "is_day_over_budget", "expected"),
    [
        pytest.param(False, False, False, Hold.NONE, id="nothing holds"),
        pytest.param(True, False, False, Hold.STOPPED, id="stop"),
        pytest.param(False, True, False, Hold.NEW_RUNS_PAUSED, id="usage pause"),
        pytest.param(False, False, True, Hold.NEW_RUNS_PAUSED, id="day budget"),
        pytest.param(False, True, True, Hold.NEW_RUNS_PAUSED, id="pause and budget"),
        pytest.param(True, True, True, Hold.STOPPED, id="stop wins over pause and budget"),
        pytest.param(True, True, False, Hold.STOPPED, id="stop wins over pause"),
        pytest.param(True, False, True, Hold.STOPPED, id="stop wins over budget"),
    ],
)
def test_hold_for(
    is_stopped: bool, is_usage_paused: bool, is_day_over_budget: bool, expected: Hold
) -> None:
    assert hold_for(is_stopped, is_usage_paused, is_day_over_budget) is expected
