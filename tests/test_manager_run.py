import json
import logging
import shutil
from collections import deque
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import pytest
from factories import FIXED_NOW, make_task
from fakes import thread_state
from tick_harness import BRANCH, SPEC, TASK_ID, THREAD, Rig, rig_for

from code_factory import lifecycle
from code_factory.manager import (
    MAX_MANAGER_TURNS_PER_STAGE,
    ClosedRecord,
    DecisionRecord,
    HumanOutcomeRecord,
    ManagerRecord,
    ManagerVerdict,
    VerdictKind,
    agreement_report,
)
from code_factory.manager_run import (
    APPLY_LOCK_POLL_SECONDS,
    APPLY_LOCK_WAIT_SECONDS,
    MAX_INLINED_FILE_CHARS,
    MAX_START_ATTEMPTS,
    TASK_GONE,
    Closure,
    ManagerReport,
    ManagerRunner,
    decision_resolution,
)
from code_factory.manager_store import GlobalSoulMissingError, ManagerRun, ManagerStore
from code_factory.models import (
    BudgetConfig,
    DaySpend,
    JournalEntry,
    ManagerConfig,
    ManagerMode,
    Organize,
    Outcome,
    TargetConfig,
    ThreadStatus,
    UsagePause,
    VerifierConfig,
)
from code_factory.operations import Actor, Operations, StateChange
from code_factory.ports import AgentIDEUnavailable, ThreadNotFound
from code_factory.status import Status
from code_factory.task_store import JOURNAL_FILE

SOUL = "Approve a spec whose acceptance checks are concrete."
CLAUSE = "acceptance checks are concrete"
REASON = "the checks are concrete and testable"
NOTES = "name the config key the cap is read from"
ANSWER = "use factory.yaml, key retry_cap"
QUESTIONS = "Where should the cap live?"
RUN_START = FIXED_NOW - timedelta(minutes=10)


def approve(clauses: list[str] | None = None) -> ManagerVerdict:
    return ManagerVerdict(
        verdict=VerdictKind.APPROVE,
        reason=REASON,
        clauses=[CLAUSE] if clauses is None else clauses,
    )


def reject() -> ManagerVerdict:
    return ManagerVerdict(
        verdict=VerdictKind.REJECT, reason=REASON, clauses=[CLAUSE], reject_notes=NOTES
    )


def answer() -> ManagerVerdict:
    return ManagerVerdict(
        verdict=VerdictKind.ANSWER, reason=REASON, clauses=[CLAUSE], answer_text=ANSWER
    )


@dataclass
class ManagerRig:
    rig: Rig
    manager_store: ManagerStore
    operations: Operations
    runner: ManagerRunner
    sleeps: list[float]

    def advance(self) -> ManagerReport:
        return self.runner.advance(self.rig.store.load_config())

    def decision_id(self, stage: str = "discuss") -> str:
        return f"{TASK_ID}-{stage}-{len(self.journal())}"

    def journal(self) -> list[JournalEntry]:
        return self.rig.store.read_journal(TASK_ID)

    def records(self) -> list[ManagerRecord]:
        return self.manager_store.read_records()

    def decisions(self) -> list[DecisionRecord]:
        return [record for record in self.records() if isinstance(record, DecisionRecord)]

    def manager_thread(self, decision_id: str) -> str:
        run = self.manager_store.read_run(decision_id)
        assert run is not None
        return run.thread_id

    def finish_with(self, decision_id: str, verdict: ManagerVerdict) -> None:
        self.manager_store.write_verdict(decision_id, verdict)
        self.rig.ide.finish(self.manager_thread(decision_id))

    def decide(self, verdict: ManagerVerdict) -> str:
        decision_id = self.decision_id()
        self.advance()
        self.finish_with(decision_id, verdict)
        self.advance()
        return decision_id

    def set_mode(self, mode: ManagerMode) -> None:
        self.rig.configure(
            yolo=True,
            verifier=VerifierConfig(provider="codex", model="gpt-5"),
            manager=ManagerConfig(mode=mode),
        )


def manager_rig(
    tmp_path: Path, mode: ManagerMode = ManagerMode.AUTONOMOUS, has_soul: bool = True
) -> ManagerRig:
    rig = rig_for(tmp_path)
    rig.clock.current = FIXED_NOW
    customizations = tmp_path / "customizations"
    customizations.mkdir()
    if has_soul:
        (customizations / "soul.md").write_text(SOUL, encoding="utf-8")
    manager_store = ManagerStore(rig.store.tasks_dir, customizations)
    operations = Operations(rig.store, now=rig.clock, ide=rig.ide)
    sleeps: list[float] = []
    runner = ManagerRunner(
        rig.store,
        manager_store,
        operations,
        rig.ide,
        rig.source_control,
        rig.clock,
        sleep=sleeps.append,
    )
    built = ManagerRig(rig, manager_store, operations, runner, sleeps)
    built.set_mode(mode)
    return built


def dispatch_entry(stage: str, to_status: Status, outcome: Outcome | None = None) -> JournalEntry:
    return JournalEntry(
        at=RUN_START,
        from_stage=stage,
        from_status=Status.RUNNING,
        to_stage=stage,
        to_status=to_status,
        reason="stage done",
        event="stage_done",
        outcome=outcome,
    )


def waiting_at_discuss(m: ManagerRig) -> None:
    task = m.rig.seed("discuss", status=Status.WAITING)
    m.rig.store.save_transition(task, dispatch_entry("discuss", Status.WAITING))


def blocked_at(m: ManagerRig, stage: str, outcome: Outcome) -> None:
    seeded = m.rig.seed(stage, status=Status.WAITING)
    blocked = seeded.model_copy(update={"status": Status.BLOCKED, "resume_status": Status.QUEUED})
    m.rig.store.save_transition(blocked, dispatch_entry(stage, Status.BLOCKED, outcome))
    m.rig.store.write_questions(TASK_ID, QUESTIONS)


def manager_branch(m: ManagerRig) -> str:
    return f"{BRANCH}-mgr-{len(m.journal())}"


def test_shadow_decision_is_logged_and_the_task_keeps_waiting(tmp_path: Path) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    journal_before = m.journal()

    decision_id = m.decide(approve())

    (decision,) = m.decisions()
    assert decision.decision_id == decision_id
    assert decision.mode is ManagerMode.SHADOW
    assert decision.verdict.verdict is VerdictKind.APPROVE
    assert decision.is_applied is False
    assert decision.thread_id == m.manager_thread(decision_id)
    assert (m.rig.task().stage, m.rig.task().status) == ("discuss", Status.WAITING)
    assert m.journal() == journal_before


def test_shadow_records_the_human_outcome_after_the_human_approves(tmp_path: Path) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    decision_id = m.decide(approve())

    m.operations.approve(TASK_ID)
    m.advance()
    m.advance()

    outcomes = [record for record in m.records() if isinstance(record, HumanOutcomeRecord)]
    assert [(o.decision_id, o.outcome) for o in outcomes] == [(decision_id, VerdictKind.APPROVE)]


def test_autonomous_approve_moves_the_task_on_with_reason_manager_approve(
    tmp_path: Path,
) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)

    m.decide(approve())

    assert m.rig.task().stage == "plan"
    assert m.journal()[-1].reason == "manager approve"
    (decision,) = m.decisions()
    assert (decision.mode, decision.is_applied) == (ManagerMode.AUTONOMOUS, True)


def test_autonomous_reject_requeues_on_reject_stage_with_notes(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)

    m.decide(reject())

    task = m.rig.task()
    assert (task.stage, task.status) == ("discuss", Status.QUEUED)
    last = m.journal()[-1]
    assert last.reason == "manager reject"
    assert last.event == lifecycle.event_kind(lifecycle.Reject(False))
    assert NOTES in m.rig.store.read_brief(TASK_ID)
    assert NOTES in m.rig.store.read_feedback(TASK_ID, "discuss")


def test_questions_block_is_answered_and_requeued_at_the_same_stage(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    blocked_at(m, "implement", Outcome.QUESTIONS)
    decision_id = m.decision_id("implement")

    m.advance()
    (started,) = m.rig.ide.started
    assert QUESTIONS in started.message
    tasks_dir = m.rig.store.tasks_dir.absolute()
    assert f'code-factory --tasks-dir "{tasks_dir}" manager verdict {decision_id}' in (
        started.message
    )
    m.finish_with(decision_id, answer())
    m.advance()

    task = m.rig.task()
    assert (task.stage, task.status) == ("implement", Status.QUEUED)
    assert m.journal()[-1].reason == "manager answer"
    assert ANSWER in (m.rig.store.read_answers(TASK_ID) or "")


def test_needs_human_block_is_escalated_without_starting_a_thread(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    blocked_at(m, "implement", Outcome.NEEDS_HUMAN)
    journal_before = m.journal()

    m.advance()
    m.advance()

    assert m.rig.ide.started == []
    (decision,) = m.decisions()
    assert decision.verdict.verdict is VerdictKind.ESCALATE
    assert decision.forced_reason is not None
    assert decision.is_applied is False
    assert m.journal() == journal_before


def test_verdict_without_clauses_is_escalated_and_nothing_applied(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    journal_before = m.journal()

    m.decide(approve(clauses=[]))

    (decision,) = m.decisions()
    assert decision.verdict.verdict is VerdictKind.ESCALATE
    assert decision.forced_reason == "approve cites no soul clause"
    assert decision.is_applied is False
    assert m.journal() == journal_before
    assert m.rig.task().status is Status.WAITING


def test_fourth_manager_reject_on_one_stage_is_escalated(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    for number in range(MAX_MANAGER_TURNS_PER_STAGE):
        m.manager_store.append_record(
            DecisionRecord(
                kind="decision",
                decision_id=f"{TASK_ID}-discuss-old{number}",
                task_id=TASK_ID,
                stage="discuss",
                journal_len=number,
                mode=ManagerMode.AUTONOMOUS,
                verdict=reject(),
                soul_hash="abc",
                thread_id=None,
                is_applied=True,
                forced_reason=None,
                at=FIXED_NOW,
            )
        )
    journal_before = m.journal()

    m.decide(reject())

    last = m.decisions()[-1]
    assert last.verdict.verdict is VerdictKind.ESCALATE
    assert last.forced_reason is not None
    assert "turn cap" in last.forced_reason
    assert m.journal() == journal_before


def test_thread_gone_escalates_and_leaves_the_task_unchanged(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    task_before = m.rig.task()
    m.advance()

    del m.rig.ide.states[m.manager_thread(decision_id)]
    report = m.advance()

    (decision,) = m.decisions()
    assert decision.verdict.verdict is VerdictKind.ESCALATE
    assert decision.forced_reason == "manager thread not found"
    assert report.settled == [decision_id]
    assert m.rig.task() == task_before


def test_run_past_timeout_escalates(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    m.advance()

    m.rig.clock.advance(minutes=ManagerConfig().timeout_minutes - 1)
    m.advance()
    assert m.decisions() == []
    m.rig.clock.advance(minutes=2)
    m.advance()

    (decision,) = m.decisions()
    assert decision.verdict.verdict is VerdictKind.ESCALATE
    assert decision.forced_reason is not None
    assert "timeout" in decision.forced_reason
    assert m.rig.task().status is Status.WAITING
    run = m.manager_store.read_run(decision_id)
    assert run is not None
    assert [branch for _, _, branch in m.rig.source_control.cleaned] == [run.branch]


def test_no_verdict_after_one_nudge_escalates(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    m.advance()
    thread_id = m.manager_thread(decision_id)

    m.rig.ide.finish(thread_id)
    m.advance()
    (nudge,) = m.rig.ide.sent
    assert nudge.thread_id == thread_id
    tasks_dir = m.rig.store.tasks_dir.absolute()
    assert f'code-factory --tasks-dir "{tasks_dir}" manager verdict {decision_id}' in nudge.message
    assert m.decisions() == []

    m.rig.ide.finish(thread_id)
    m.advance()

    assert len(m.rig.ide.sent) == 1
    (decision,) = m.decisions()
    assert decision.forced_reason == "no verdict after one nudge"
    assert m.rig.task().status is Status.WAITING


def test_replayed_advance_after_a_crash_adopts_the_thread_and_starts_no_second_one(
    tmp_path: Path,
) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    branch = manager_branch(m)
    m.rig.ide.threads[branch] = "thread-crashed"
    m.rig.ide.latest_runs["thread-crashed"] = "run-9"
    m.rig.ide.states["thread-crashed"] = deque(
        [thread_state("thread-crashed", ThreadStatus.BUSY, branch=branch, latest_run_id="run-9")]
    )

    report = m.advance()

    assert m.rig.ide.started == []
    assert report.started == [decision_id]
    run = m.manager_store.read_run(decision_id)
    assert run is not None
    assert (run.thread_id, run.agent_run_id, run.branch) == ("thread-crashed", "run-9", branch)


class HumanApprovesFirst(Operations):
    def approve(self, task_id: str, actor: Actor = Actor.OPERATOR) -> StateChange:
        super().approve(task_id, Actor.OPERATOR)
        return super().approve(task_id, actor)


def test_human_approving_mid_run_is_not_applied_twice(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    racing = HumanApprovesFirst(m.rig.store, now=m.rig.clock, ide=m.rig.ide)
    m.runner = ManagerRunner(
        m.rig.store, m.manager_store, racing, m.rig.ide, m.rig.source_control, m.rig.clock
    )
    waiting_at_discuss(m)

    m.decide(approve())
    m.advance()

    reasons = [entry.reason for entry in m.journal()]
    assert reasons.count("operator approve") == 1
    assert "manager approve" not in reasons
    (decision,) = m.decisions()
    assert decision.is_applied is False
    assert m.rig.task().stage == "plan"


def test_lock_held_past_the_wait_bound_keeps_the_verdict_and_applies_on_the_next_advance(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    m.advance()
    m.finish_with(decision_id, approve())

    with caplog.at_level(logging.INFO, logger="code_factory.manager_run"), m.rig.store.tick_lock():
        report = m.advance()

    assert sum(m.sleeps) == APPLY_LOCK_WAIT_SECONDS
    assert "manager apply deferred: tick holds the lock" in caplog.messages
    assert report.skipped == [decision_id]
    assert m.records() == []
    assert m.manager_store.read_verdict(decision_id) == approve()
    assert m.rig.task().status is Status.WAITING

    m.advance()

    assert m.rig.task().stage == "plan"
    (decision,) = m.decisions()
    assert decision.is_applied is True


def test_lock_released_while_waiting_applies_the_verdict_in_the_same_pass(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    m.advance()
    m.finish_with(decision_id, approve())
    tick = ExitStack()
    tick.enter_context(m.rig.store.tick_lock())

    def tick_finishes_on_third_poll(seconds: float) -> None:
        m.sleeps.append(seconds)
        if len(m.sleeps) == 3:
            tick.close()

    m.runner.sleep = tick_finishes_on_third_poll
    with caplog.at_level(logging.INFO, logger="code_factory.manager_run"):
        report = m.advance()

    assert m.sleeps == [APPLY_LOCK_POLL_SECONDS] * 3
    assert report.skipped == []
    assert m.rig.task().stage == "plan"
    (decision,) = m.decisions()
    assert decision.is_applied is True
    assert "manager apply waited for the lock" in caplog.messages
    assert "manager apply deferred: tick holds the lock" not in caplog.messages


def test_flip_to_autonomous_applies_the_stored_shadow_verdict_once(tmp_path: Path) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    decision_id = m.decide(approve())

    m.set_mode(ManagerMode.AUTONOMOUS)
    m.advance()
    m.advance()

    reasons = [entry.reason for entry in m.journal()]
    assert reasons.count("manager approve") == 1
    assert [(d.decision_id, d.mode, d.is_applied) for d in m.decisions()] == [
        (decision_id, ManagerMode.SHADOW, False),
        (decision_id, ManagerMode.AUTONOMOUS, True),
    ]
    assert not any(isinstance(record, HumanOutcomeRecord) for record in m.records())
    assert len(m.rig.ide.started) == 1


def precedents_section(message: str) -> str:
    return message.split("\n## Precedents\n", 1)[1].split("\n## How to decide\n", 1)[0]


def back_at_the_discuss_gate(m: ManagerRig) -> None:
    requeued = m.rig.task()
    m.rig.store.save_transition(
        requeued.model_copy(update={"status": Status.WAITING}),
        dispatch_entry("discuss", Status.WAITING),
    )


def test_manager_reject_note_is_not_a_precedent_in_the_next_decision_prompt(
    tmp_path: Path,
) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    m.decide(reject())
    back_at_the_discuss_gate(m)

    m.advance()

    first, second = m.rig.ide.started
    assert NOTES not in precedents_section(second.message)
    assert "No precedents yet" in precedents_section(second.message)
    assert first.spec.branch != second.spec.branch


def test_manager_threads_for_two_stages_of_one_task_have_different_titles(
    tmp_path: Path,
) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    m.advance()
    approved_discuss = m.rig.task()
    m.rig.store.save_transition(
        approved_discuss.model_copy(update={"stage": "plan", "status": Status.WAITING}),
        dispatch_entry("plan", Status.WAITING),
    )

    m.advance()

    discuss, plan = m.rig.ide.started
    assert discuss.spec.title != plan.spec.title
    assert discuss.spec.title.startswith("0001 manager discuss gate")
    assert plan.spec.title.startswith("0001 manager plan gate")


def test_human_reject_note_is_a_precedent_in_the_next_decision_prompt(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    m.operations.reject(TASK_ID, NOTES, needs_respec=False)
    back_at_the_discuss_gate(m)

    m.advance()

    (started,) = m.rig.ide.started
    assert NOTES in precedents_section(started.message)
    assert "Precedent 1" in started.message


def test_manager_answer_is_not_a_precedent_but_a_human_answer_is(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    blocked_at(m, "implement", Outcome.QUESTIONS)
    m.rig.store.append_answers(TASK_ID, "## Answers 2026-11-18 09:00 UTC", "human said sqlite")
    decision_id = m.decision_id("implement")
    m.advance()
    m.finish_with(decision_id, answer())
    m.advance()
    blocked_at_again = m.rig.task().model_copy(
        update={"status": Status.BLOCKED, "resume_status": Status.QUEUED}
    )
    m.rig.store.save_transition(
        blocked_at_again, dispatch_entry("implement", Status.BLOCKED, Outcome.QUESTIONS)
    )

    m.advance()

    _, second = m.rig.ide.started
    assert "human said sqlite" in precedents_section(second.message)
    assert ANSWER not in precedents_section(second.message)


def test_advance_is_a_no_op_without_a_manager_section(tmp_path: Path) -> None:
    m = manager_rig(tmp_path, has_soul=False)
    waiting_at_discuss(m)
    m.rig.configure(manager=None)
    before = m.rig.snapshot()

    report = m.advance()

    assert report == ManagerReport()
    assert m.rig.ide.started == []
    assert m.rig.snapshot() == before


def test_missing_global_soul_raises(tmp_path: Path) -> None:
    m = manager_rig(tmp_path, has_soul=False)
    waiting_at_discuss(m)

    with pytest.raises(GlobalSoulMissingError):
        m.advance()

    assert m.rig.ide.started == []


def test_logs_carry_ids_but_never_the_verdict_text(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)

    with caplog.at_level(logging.DEBUG):
        decision_id = m.decide(reject())

    manager_logs = [r for r in caplog.records if r.name == "code_factory.manager_run"]
    assert any(getattr(r, "decision_id", None) == decision_id for r in manager_logs)
    for record in manager_logs:
        text = f"{record.getMessage()} {record.__dict__}"
        assert REASON not in text
        assert NOTES not in text
        assert SOUL not in text


MOVED_ON = "recorded after the task moved on"


def started_run(m: ManagerRig, decision_id: str) -> ManagerRun:
    run = m.manager_store.read_run(decision_id)
    assert run is not None
    return run


def cleaned_branches(m: ManagerRig) -> list[str]:
    return [branch for _, _, branch in m.rig.source_control.cleaned]


def test_human_acting_before_the_poll_still_records_the_shadow_decision_and_releases(
    tmp_path: Path,
) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    m.advance()
    m.operations.approve(TASK_ID)
    m.finish_with(decision_id, approve())

    m.advance()
    m.advance()

    (decision,) = m.decisions()
    assert (decision.decision_id, decision.mode, decision.is_applied) == (
        decision_id,
        ManagerMode.SHADOW,
        False,
    )
    assert decision.verdict.verdict is VerdictKind.APPROVE
    assert decision.forced_reason == MOVED_ON
    assert cleaned_branches(m) == [started_run(m, decision_id).branch]
    assert started_run(m, decision_id).is_released is True
    outcomes = [r for r in m.records() if isinstance(r, HumanOutcomeRecord)]
    assert [(o.decision_id, o.outcome) for o in outcomes] == [(decision_id, VerdictKind.APPROVE)]


def test_crash_after_the_record_before_the_release_only_releases(tmp_path: Path) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    m.advance()
    m.finish_with(decision_id, approve())
    m.manager_store.append_record(
        DecisionRecord(
            kind="decision",
            decision_id=decision_id,
            task_id=TASK_ID,
            stage="discuss",
            journal_len=len(m.journal()),
            mode=ManagerMode.SHADOW,
            verdict=approve(),
            soul_hash="abc",
            thread_id=m.manager_thread(decision_id),
            is_applied=False,
            forced_reason=None,
            at=FIXED_NOW,
        )
    )

    m.advance()

    assert len(m.decisions()) == 1
    assert cleaned_branches(m) == [started_run(m, decision_id).branch]
    assert started_run(m, decision_id).is_released is True


def test_crash_after_an_autonomous_apply_before_the_record_records_it_unapplied(
    tmp_path: Path,
) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    m.advance()
    m.finish_with(decision_id, approve())
    m.operations.approve(TASK_ID, actor=Actor.MANAGER)

    m.advance()

    reasons = [entry.reason for entry in m.journal()]
    assert reasons.count("manager approve") == 1
    (decision,) = m.decisions()
    assert (decision.mode, decision.is_applied) == (ManagerMode.AUTONOMOUS, False)
    assert decision.forced_reason == MOVED_ON
    assert started_run(m, decision_id).is_released is True


def test_orphan_run_without_a_verdict_keeps_polling_then_records_the_shadow_decision(
    tmp_path: Path,
) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    m.advance()
    m.operations.approve(TASK_ID)

    m.advance()
    assert m.decisions() == []
    assert m.rig.source_control.cleaned == []

    m.finish_with(decision_id, reject())
    m.advance()

    (decision,) = m.decisions()
    assert decision.verdict.verdict is VerdictKind.REJECT
    assert decision.forced_reason == MOVED_ON
    assert started_run(m, decision_id).is_released is True


def archived_threads(m: ManagerRig) -> list[str]:
    return [t for t, action in m.rig.ide.organized if action is Organize.ARCHIVE]


def test_an_applied_approve_archives_the_manager_thread(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decide(approve())

    assert started_run(m, decision_id).is_released is True
    assert archived_threads(m) == [m.manager_thread(decision_id)]


def test_a_failed_archive_does_not_block_the_release_or_retry(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    m.rig.ide.archive_error = AgentIDEUnavailable("thread archive", "t3 down")
    waiting_at_discuss(m)
    decision_id = m.decide(approve())

    assert started_run(m, decision_id).is_released is True
    m.advance()
    assert len(archived_threads(m)) == 1


def test_a_vanished_manager_thread_still_releases(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    m.rig.ide.archive_error = ThreadNotFound("thread archive", "t-gone")
    waiting_at_discuss(m)
    decision_id = m.decide(approve())

    assert started_run(m, decision_id).is_released is True


def test_released_run_is_not_swept_again(tmp_path: Path) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    decision_id = m.decide(approve())
    assert started_run(m, decision_id).is_released is True
    records_before = m.records()

    m.rig.ide.error = AgentIDEUnavailable("thread show", "a sweep must not ask")
    m.advance()

    assert m.rig.ide.error is not None
    assert m.records() == records_before
    assert len(m.rig.source_control.cleaned) == 1


def wrong_branch_thread(m: ManagerRig) -> None:
    branch = manager_branch(m)
    m.rig.ide.threads[branch] = "thread-foreign"
    m.rig.ide.states["thread-foreign"] = deque(
        [thread_state("thread-foreign", ThreadStatus.IDLE, branch="cf/other", latest_run_id="r")]
    )


def test_deterministic_start_failure_escalates_at_once(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    wrong_branch_thread(m)

    report = m.advance()

    (decision,) = m.decisions()
    assert decision.decision_id == decision_id
    assert decision.verdict.verdict is VerdictKind.ESCALATE
    assert decision.forced_reason is not None
    assert "could not start" in decision.forced_reason
    assert report.settled == [decision_id]
    assert m.manager_store.read_run(decision_id) is None
    m.advance()
    assert len(m.decisions()) == 1


def test_transient_start_failure_escalates_on_the_third_failure_and_not_before(
    tmp_path: Path,
) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()

    for attempt in range(1, MAX_START_ATTEMPTS + 1):
        assert m.decisions() == []
        m.rig.ide.error = AgentIDEUnavailable("thread list", "t3 down")
        m.advance()
        failure = m.manager_store.read_start_failure(decision_id)
        assert failure is not None
        assert failure.attempts == attempt

    (decision,) = m.decisions()
    assert decision.verdict.verdict is VerdictKind.ESCALATE
    assert decision.forced_reason is not None
    assert "t3 down" in decision.forced_reason
    assert m.rig.ide.started == []


def test_start_after_transient_failures_runs_normally_and_keeps_the_attempt_record(
    tmp_path: Path,
) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    for _ in range(MAX_START_ATTEMPTS - 1):
        m.rig.ide.error = AgentIDEUnavailable("thread list", "t3 down")
        m.advance()

    report = m.advance()

    assert report.started == [decision_id]
    assert m.decisions() == []
    failure = m.manager_store.read_start_failure(decision_id)
    assert failure is not None
    assert failure.attempts == MAX_START_ATTEMPTS - 1
    m.finish_with(decision_id, approve())
    m.advance()
    assert m.rig.task().stage == "plan"


def test_corrupt_task_with_a_shadow_decision_does_not_stop_other_tasks(tmp_path: Path) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    m.rig.seed("discuss", status=Status.WAITING, task_id="T-0002", has_thread=False)
    m.manager_store.append_record(
        DecisionRecord(
            kind="decision",
            decision_id="T-0002-discuss-1",
            task_id="T-0002",
            stage="discuss",
            journal_len=1,
            mode=ManagerMode.SHADOW,
            verdict=approve(),
            soul_hash="abc",
            thread_id=None,
            is_applied=False,
            forced_reason=None,
            at=FIXED_NOW,
        )
    )
    (m.rig.task_dir("T-0002") / JOURNAL_FILE).write_text("not json\n", encoding="utf-8")
    waiting_at_discuss(m)
    decision_id = m.decision_id()

    report = m.advance()

    assert report.started == [decision_id]
    m.finish_with(decision_id, approve())
    m.advance()
    assert [d.decision_id for d in m.decisions()] == ["T-0002-discuss-1", decision_id]


def test_stored_shadow_verdict_is_rechecked_against_the_cap_when_applied(tmp_path: Path) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    decision_id = m.decide(reject())
    for number in range(MAX_MANAGER_TURNS_PER_STAGE):
        m.manager_store.append_record(
            DecisionRecord(
                kind="decision",
                decision_id=f"{TASK_ID}-discuss-old{number}",
                task_id=TASK_ID,
                stage="discuss",
                journal_len=number,
                mode=ManagerMode.AUTONOMOUS,
                verdict=reject(),
                soul_hash="abc",
                thread_id=None,
                is_applied=True,
                forced_reason=None,
                at=FIXED_NOW,
            )
        )
    journal_before = m.journal()

    m.set_mode(ManagerMode.AUTONOMOUS)
    m.advance()

    last = m.decisions()[-1]
    assert (last.decision_id, last.mode, last.is_applied) == (
        decision_id,
        ManagerMode.AUTONOMOUS,
        False,
    )
    assert last.verdict.verdict is VerdictKind.ESCALATE
    assert last.forced_reason is not None
    assert "turn cap" in last.forced_reason
    assert m.journal() == journal_before


SOUL_CHANGED = "soul changed since the shadow verdict"


def test_flip_to_autonomous_after_a_soul_change_escalates_the_stored_verdict(
    tmp_path: Path,
) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    decision_id = m.decide(approve())
    (tmp_path / "customizations" / "soul.md").write_text(
        f"{SOUL}\nNever approve a spec without a rollback.", encoding="utf-8"
    )
    journal_before = m.journal()

    m.set_mode(ManagerMode.AUTONOMOUS)
    m.advance()
    m.advance()

    shadow, forced = m.decisions()
    assert (shadow.decision_id, shadow.mode) == (decision_id, ManagerMode.SHADOW)
    assert (forced.decision_id, forced.mode, forced.is_applied) == (
        decision_id,
        ManagerMode.AUTONOMOUS,
        False,
    )
    assert forced.verdict.verdict is VerdictKind.ESCALATE
    assert forced.forced_reason == SOUL_CHANGED
    assert forced.soul_hash != shadow.soul_hash
    assert m.journal() == journal_before
    assert m.rig.task().status is Status.WAITING


def test_unreadable_brief_is_a_bounded_start_failure_then_escalates(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    (m.rig.task_dir() / "brief.md").write_bytes(b"\xff\xfe broken")

    for attempt in range(1, MAX_START_ATTEMPTS + 1):
        assert m.decisions() == []
        m.advance()
        failure = m.manager_store.read_start_failure(decision_id)
        assert failure is not None
        assert failure.attempts == attempt

    (decision,) = m.decisions()
    assert decision.verdict.verdict is VerdictKind.ESCALATE
    assert decision.forced_reason is not None
    assert "not valid UTF-8" in decision.forced_reason
    assert m.rig.ide.started == []
    m.advance()
    assert len(m.decisions()) == 1


@pytest.mark.parametrize("missing", ["task branch", "target.checkout"])
def test_missing_branch_or_checkout_escalates_at_once_naming_it(
    tmp_path: Path, missing: str
) -> None:
    m = manager_rig(tmp_path)
    if missing == "task branch":
        task = m.rig.seed("discuss", status=Status.WAITING, changes={"branch": None})
        m.rig.store.save_transition(task, dispatch_entry("discuss", Status.WAITING))
    else:
        waiting_at_discuss(m)
        repo_url = m.rig.store.load_config().target.repo_url
        m.rig.configure(target=TargetConfig(repo_url=repo_url))
    decision_id = m.decision_id()

    report = m.advance()

    (decision,) = m.decisions()
    assert decision.verdict.verdict is VerdictKind.ESCALATE
    assert decision.forced_reason is not None
    assert missing in decision.forced_reason
    assert report.settled == [decision_id]
    assert m.rig.ide.started == []
    m.advance()
    assert len(m.decisions()) == 1


SPEC_BODY = "# Spec\n\nEvery acceptance check names a runnable command."
NOT_INLINED = "spec_file not inlined"


def copied_spec_path(m: ManagerRig) -> Path:
    path = m.rig.task_dir() / "runs" / "01-discuss" / "spec_file-spec.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def prompt_with_spec_file(m: ManagerRig, value: str) -> str:
    m.rig.store.write_artifact(TASK_ID, "spec", json.dumps({**SPEC, "spec_file": value}))
    m.advance()
    (started,) = m.rig.ide.started
    return started.message


def test_spec_file_text_is_inlined_into_the_decision_prompt(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    spec_file = copied_spec_path(m)
    spec_file.write_text(SPEC_BODY, encoding="utf-8")

    message = prompt_with_spec_file(m, str(spec_file))

    assert f"### spec_file_text\n\n```\n{SPEC_BODY}\n```" in message


def test_spec_file_over_the_cap_is_truncated_with_a_marker(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    spec_file = copied_spec_path(m)
    spec_file.write_text("x" * (MAX_INLINED_FILE_CHARS + 500), encoding="utf-8")

    message = prompt_with_spec_file(m, str(spec_file))

    assert f"[truncated at {MAX_INLINED_FILE_CHARS} chars]" in message
    assert "x" * MAX_INLINED_FILE_CHARS in message
    assert "x" * (MAX_INLINED_FILE_CHARS + 1) not in message


SECRET = "text from outside the task directory"


def outside_file(m: ManagerRig) -> Path:
    path = m.rig.task_dir().parent / "outside.md"
    path.write_text(SECRET, encoding="utf-8")
    return path


def refused_spec_file(m: ManagerRig, case: str) -> str:
    match case:
        case "dot-dot escape":
            outside_file(m)
            return str(m.rig.task_dir() / "runs" / ".." / ".." / "outside.md")
        case "relative escape":
            outside_file(m)
            return "../outside.md"
        case "absolute path outside":
            return str(outside_file(m))
        case "missing file":
            return str(copied_spec_path(m))
        case _:
            spec_file = copied_spec_path(m)
            spec_file.write_bytes(b"\xff\xfe not text")
            return str(spec_file)


@pytest.mark.parametrize(
    "case",
    ["dot-dot escape", "relative escape", "absolute path outside", "missing file", "non-UTF-8"],
)
def test_spec_file_that_cannot_be_inlined_leaves_a_note(tmp_path: Path, case: str) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    value = refused_spec_file(m, case)

    message = prompt_with_spec_file(m, value)

    assert NOT_INLINED in message
    assert SECRET not in message
    assert m.decisions() == []


def pause_usage(m: ManagerRig) -> None:
    m.rig.store.write_usage_pause(
        UsagePause(
            until=FIXED_NOW + timedelta(minutes=30),
            hit_at=FIXED_NOW - timedelta(minutes=30),
            task_id=TASK_ID,
            run_id="implement:1",
        )
    )


def exhaust_day_budget(m: ManagerRig, spend_day: date) -> None:
    m.rig.configure(budget_usd=BudgetConfig(per_day=5.0))
    m.rig.store.write_day_spend(DaySpend(day=spend_day, usd=6.0))


def test_stop_present_starts_polls_and_applies_nothing(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    m.advance()
    m.finish_with(decision_id, approve())
    journal_before = m.journal()
    m.rig.store.request_stop()

    report = m.advance()

    assert report == ManagerReport()
    assert m.journal() == journal_before
    assert m.decisions() == []
    run = m.manager_store.read_run(decision_id)
    assert run is not None
    assert run.is_released is False


def test_stop_present_starts_no_thread(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    m.rig.store.request_stop()

    report = m.advance()

    assert report == ManagerReport()
    assert m.rig.ide.started == []
    assert m.manager_store.read_run(m.decision_id()) is None


def test_stop_logs_the_reason_once(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    m.rig.store.request_stop()

    with caplog.at_level(logging.INFO):
        m.advance()

    stopped = [r for r in caplog.records if r.getMessage() == "manager stopped"]
    assert [getattr(r, "reason", None) for r in stopped] == ["STOP present"]


def test_usage_pause_starts_no_new_thread_but_applies_a_written_verdict(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    m.advance()
    m.finish_with(decision_id, approve())
    pause_usage(m)

    m.advance()

    assert m.rig.task().stage == "plan"
    (decision,) = m.decisions()
    assert decision.is_applied is True


def test_usage_pause_starts_no_new_thread(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    pause_usage(m)

    report = m.advance()

    assert report.started == []
    assert m.rig.ide.started == []
    assert m.manager_store.read_run(m.decision_id()) is None


def test_exhausted_day_budget_starts_no_new_thread(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    exhaust_day_budget(m, FIXED_NOW.date())

    report = m.advance()

    assert report.started == []
    assert m.rig.ide.started == []


def test_exhausted_day_budget_still_applies_a_written_verdict(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    m.advance()
    m.finish_with(decision_id, approve())
    exhaust_day_budget(m, FIXED_NOW.date())

    m.advance()

    assert m.rig.task().stage == "plan"


def test_a_held_manager_still_escalates_a_needs_human_block(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    blocked_at(m, "implement", Outcome.NEEDS_HUMAN)
    pause_usage(m)

    m.advance()

    (decision,) = m.decisions()
    assert decision.verdict.verdict is VerdictKind.ESCALATE


def test_stale_day_spend_from_yesterday_does_not_hold(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    exhaust_day_budget(m, FIXED_NOW.date() - timedelta(days=1))

    report = m.advance()

    assert report.started == [m.decision_id()]


def test_clearing_stop_resumes_the_manager(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    m.rig.store.request_stop()
    assert m.advance().started == []

    m.rig.store.clear_stop()
    report = m.advance()

    assert report.started == [m.decision_id()]


def idle_run_without_a_verdict(m: ManagerRig) -> str:
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    m.advance()
    m.rig.ide.finish(m.manager_thread(decision_id))
    return decision_id


def test_usage_pause_does_not_nudge_an_idle_run_without_a_verdict(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    m = manager_rig(tmp_path)
    decision_id = idle_run_without_a_verdict(m)
    pause_usage(m)

    with caplog.at_level(logging.INFO):
        m.advance()

    assert m.rig.ide.sent == []
    run = m.manager_store.read_run(decision_id)
    assert run is not None
    assert run.nudged is False
    skipped = [r for r in caplog.records if r.getMessage() == "manager nudge skipped"]
    assert [getattr(r, "reason", None) for r in skipped] == ["new runs paused"]


def test_nudge_still_happens_without_a_hold(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    decision_id = idle_run_without_a_verdict(m)

    m.advance()

    (nudge,) = m.rig.ide.sent
    assert decision_id in nudge.message


def steer_entry(
    event: lifecycle.Event, to_status: Status, actor: Actor = Actor.OPERATOR
) -> JournalEntry:
    kind = lifecycle.event_kind(event)
    return JournalEntry(
        at=FIXED_NOW,
        from_stage="discuss",
        from_status=Status.WAITING,
        to_stage="discuss",
        to_status=to_status,
        reason=f"{actor.value} {kind}",
        event=kind,
    )


AT_GATE = dispatch_entry("discuss", Status.WAITING)
AT_QUESTIONS = dispatch_entry("discuss", Status.BLOCKED, Outcome.QUESTIONS)
HOLD = steer_entry(lifecycle.Hold(), Status.HELD)
RESUME = steer_entry(lifecycle.Resume(), Status.WAITING)
HUMAN_APPROVE = steer_entry(lifecycle.Approve(), Status.QUEUED)
HUMAN_REJECT = steer_entry(lifecycle.Reject(), Status.QUEUED)
MANAGER_APPROVE = steer_entry(lifecycle.Approve(), Status.QUEUED, Actor.MANAGER)
CANCEL = steer_entry(lifecycle.Cancel(), Status.CANCELLED)
ANSWERED = steer_entry(lifecycle.Answer(), Status.QUEUED)
LEFT_THE_GATE = JournalEntry(
    at=FIXED_NOW,
    from_stage="discuss",
    from_status=Status.WAITING,
    to_stage="plan",
    to_status=Status.QUEUED,
    reason="operator rewind",
)
PLAN_APPROVE = steer_entry(lifecycle.Approve(), Status.QUEUED).model_copy(
    update={"from_stage": "plan", "to_stage": "implement"}
)


@pytest.mark.parametrize(
    ("journal", "status", "expected"),
    [
        ([AT_GATE, HOLD, RESUME, HUMAN_APPROVE], Status.QUEUED, VerdictKind.APPROVE),
        ([AT_GATE, HUMAN_REJECT], Status.QUEUED, VerdictKind.REJECT),
        ([AT_GATE, HUMAN_APPROVE, HUMAN_REJECT], Status.QUEUED, VerdictKind.APPROVE),
        ([AT_GATE, HUMAN_APPROVE], Status.DONE, VerdictKind.APPROVE),
        ([AT_GATE, CANCEL], Status.CANCELLED, Closure("task cancelled")),
        ([AT_GATE, HOLD, CANCEL], Status.CANCELLED, Closure("task cancelled")),
        ([AT_GATE, MANAGER_APPROVE], Status.DONE, Closure("task done")),
        ([AT_GATE], Status.WAITING, None),
        ([AT_GATE, HOLD], Status.HELD, None),
        ([AT_GATE, HOLD, RESUME], Status.WAITING, None),
        ([AT_GATE, MANAGER_APPROVE], Status.QUEUED, None),
        ([AT_QUESTIONS, ANSWERED], Status.QUEUED, None),
        ([AT_QUESTIONS, ANSWERED, AT_GATE, HUMAN_APPROVE], Status.QUEUED, None),
        ([AT_QUESTIONS, ANSWERED], Status.DONE, Closure("task done")),
        ([AT_QUESTIONS, CANCEL], Status.CANCELLED, Closure("task cancelled")),
        ([AT_GATE, LEFT_THE_GATE, PLAN_APPROVE], Status.QUEUED, None),
        ([AT_GATE, PLAN_APPROVE], Status.QUEUED, None),
    ],
    ids=[
        "hold resume approve is the human approve",
        "a human reject",
        "the first human outcome wins",
        "an approve that finished the task is still the outcome",
        "a cancelled gate closes",
        "a held then cancelled gate closes",
        "a manager approve is no human outcome; the task finished",
        "still waiting stays undecided",
        "a hold does not close",
        "a resume does not close",
        "a manager approve on a live task stays undecided",
        "an answered question stays undecided",
        "a later gate approve is not the question's outcome",
        "an answered question on a done task closes",
        "a cancelled question closes",
        "an approve after the visit ended is not this gate's outcome",
        "an approve from another stage is not this gate's outcome",
    ],
)
def test_decision_resolution_rule(
    journal: list[JournalEntry], status: Status, expected: VerdictKind | Closure | None
) -> None:
    resume_status = Status.WAITING if status is Status.HELD else None
    task = make_task(status, resume_status=resume_status)

    assert decision_resolution(journal, 1, "discuss", task) == expected


def closed_records(m: ManagerRig) -> list[ClosedRecord]:
    return [record for record in m.records() if isinstance(record, ClosedRecord)]


def finish_every_open_run(m: ManagerRig, verdict: ManagerVerdict) -> None:
    for decision_id in m.manager_store.list_run_ids():
        run = m.manager_store.read_run(decision_id)
        assert run is not None
        if not run.is_released and m.manager_store.read_verdict(decision_id) is None:
            m.finish_with(decision_id, verdict)


def human_outcomes(m: ManagerRig) -> list[tuple[str, VerdictKind]]:
    return [
        (record.decision_id, record.outcome)
        for record in m.records()
        if isinstance(record, HumanOutcomeRecord)
    ]


def test_shadow_hold_resume_keeps_one_decision_and_one_human_outcome(tmp_path: Path) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    decision_id = m.decide(approve())

    m.operations.hold(TASK_ID)
    m.advance()
    m.operations.resume(TASK_ID)
    m.advance()
    finish_every_open_run(m, approve())
    m.advance()
    m.operations.approve(TASK_ID)
    m.advance()

    assert len(m.rig.ide.started) == 1
    assert [d.decision_id for d in m.decisions()] == [decision_id]
    assert human_outcomes(m) == [(decision_id, VerdictKind.APPROVE)]
    assert closed_records(m) == []


def test_verdict_written_during_a_hold_belongs_to_the_same_visit(tmp_path: Path) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    m.advance()
    m.operations.hold(TASK_ID)
    m.finish_with(decision_id, approve())
    m.advance()

    m.operations.resume(TASK_ID)
    m.advance()
    finish_every_open_run(m, approve())
    m.advance()
    m.operations.approve(TASK_ID)
    m.advance()

    assert len(m.rig.ide.started) == 1
    assert [d.decision_id for d in m.decisions()] == [decision_id]
    assert human_outcomes(m) == [(decision_id, VerdictKind.APPROVE)]


def test_autonomous_verdict_written_during_a_hold_is_applied_once_after_resume(
    tmp_path: Path,
) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    m.advance()
    m.operations.hold(TASK_ID)
    m.finish_with(decision_id, approve())
    m.advance()
    assert m.rig.task().status is Status.HELD

    m.operations.resume(TASK_ID)
    m.advance()
    m.advance()

    assert len(m.rig.ide.started) == 1
    assert m.rig.task().stage == "plan"
    assert [entry.reason for entry in m.journal()].count("manager approve") == 1
    assert [(d.decision_id, d.is_applied) for d in m.decisions()] == [
        (decision_id, False),
        (decision_id, True),
    ]


def test_cancelled_task_closes_its_shadow_decision(tmp_path: Path) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    decision_id = m.decide(approve())

    m.operations.cancel(TASK_ID)
    m.advance()

    (record,) = closed_records(m)
    assert (record.decision_id, record.reason) == (decision_id, "task cancelled")
    report = agreement_report(m.records())
    assert (report.closed, report.undecided_by_human) == (1, 0)


def test_closed_decision_is_not_rescanned_or_counted_undecided(tmp_path: Path) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    m.decide(approve())
    m.operations.cancel(TASK_ID)
    m.advance()

    shutil.rmtree(m.rig.task_dir(TASK_ID))
    m.advance()
    m.advance()

    (record,) = closed_records(m)
    assert record.reason == "task cancelled"
    report = agreement_report(m.records())
    assert (report.closed, report.undecided_by_human) == (1, 0)


def test_shadow_decision_of_a_deleted_task_closes_as_gone(tmp_path: Path) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    decision_id = m.decide(approve())

    shutil.rmtree(m.rig.task_dir(TASK_ID))
    m.advance()

    (record,) = closed_records(m)
    assert (record.decision_id, record.reason) == (decision_id, TASK_GONE.reason)


def test_corrupt_start_file_escalates_instead_of_looping(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    decision_id = m.decision_id()
    start_file = m.manager_store.run_dir(decision_id) / "start.json"
    start_file.parent.mkdir(parents=True)
    start_file.write_text("not json", encoding="utf-8")
    m.rig.ide.error = AgentIDEUnavailable("thread list", "t3 down")

    report = m.advance()

    (decision,) = m.decisions()
    assert decision.decision_id == decision_id
    assert decision.verdict.verdict is VerdictKind.ESCALATE
    assert decision.forced_reason is not None
    assert str(start_file) in decision.forced_reason
    assert report.settled == [decision_id]
    m.rig.ide.error = AgentIDEUnavailable("thread list", "t3 down")
    m.advance()
    assert len(m.decisions()) == 1


OPEN_QUESTION = "an open question in the agent thread; answer it there"


def agent_thread_asks(m: ManagerRig) -> None:
    m.rig.ide.states[THREAD] = deque(
        [thread_state(THREAD, ThreadStatus.WAITING_FOR_ANSWER, branch=BRANCH)]
    )


def test_open_question_in_the_agent_thread_escalates_instead_of_approving(
    tmp_path: Path,
) -> None:
    m = manager_rig(tmp_path)
    waiting_at_discuss(m)
    agent_thread_asks(m)
    journal_before = m.journal()

    decision_id = m.decide(approve())

    (decision,) = m.decisions()
    assert decision.decision_id == decision_id
    assert decision.verdict.verdict is VerdictKind.ESCALATE
    assert decision.forced_reason == OPEN_QUESTION
    assert decision.is_applied is False
    assert m.journal() == journal_before
    assert m.rig.task().status is Status.WAITING


def test_open_question_in_the_agent_thread_escalates_instead_of_answering(
    tmp_path: Path,
) -> None:
    m = manager_rig(tmp_path)
    blocked_at(m, "implement", Outcome.QUESTIONS)
    agent_thread_asks(m)
    decision_id = m.decision_id("implement")
    journal_before = m.journal()

    m.advance()
    m.finish_with(decision_id, answer())
    m.advance()
    m.advance()

    (decision,) = m.decisions()
    assert (decision.verdict.verdict, decision.forced_reason) == (
        VerdictKind.ESCALATE,
        OPEN_QUESTION,
    )
    assert m.journal() == journal_before
    assert m.rig.store.read_answers(TASK_ID) is None


def test_open_question_check_is_skipped_for_a_task_without_a_thread(tmp_path: Path) -> None:
    m = manager_rig(tmp_path)
    seeded = m.rig.seed(
        "implement", status=Status.WAITING, has_thread=False, changes={"branch": BRANCH}
    )
    blocked = seeded.model_copy(update={"status": Status.BLOCKED, "resume_status": Status.QUEUED})
    m.rig.store.save_transition(
        blocked, dispatch_entry("implement", Status.BLOCKED, Outcome.QUESTIONS)
    )
    m.rig.store.write_questions(TASK_ID, QUESTIONS)
    decision_id = m.decision_id("implement")

    m.advance()
    m.finish_with(decision_id, answer())
    m.advance()

    assert m.journal()[-1].reason == "manager answer"
    (decision,) = m.decisions()
    assert decision.is_applied is True


def test_unreadable_agent_thread_records_nothing_and_applies_on_the_next_advance(
    tmp_path: Path,
) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    decision_id = m.decide(approve())
    m.set_mode(ManagerMode.AUTONOMOUS)
    journal_before = m.journal()

    m.rig.ide.error = AgentIDEUnavailable("thread show", "t3 down")
    report = m.advance()

    assert report.skipped == [decision_id]
    assert len(m.decisions()) == 1
    assert m.journal() == journal_before

    m.advance()

    assert m.rig.task().stage == "plan"
    assert [(d.mode, d.is_applied) for d in m.decisions()] == [
        (ManagerMode.SHADOW, False),
        (ManagerMode.AUTONOMOUS, True),
    ]


def test_flip_to_autonomous_with_the_gate_question_open_escalates_once(tmp_path: Path) -> None:
    m = manager_rig(tmp_path, ManagerMode.SHADOW)
    waiting_at_discuss(m)
    decision_id = m.decide(approve())
    agent_thread_asks(m)
    m.set_mode(ManagerMode.AUTONOMOUS)
    journal_before = m.journal()

    m.advance()
    m.advance()

    assert [(d.decision_id, d.mode, d.verdict.verdict) for d in m.decisions()] == [
        (decision_id, ManagerMode.SHADOW, VerdictKind.APPROVE),
        (decision_id, ManagerMode.AUTONOMOUS, VerdictKind.ESCALATE),
    ]
    assert m.decisions()[-1].forced_reason == OPEN_QUESTION
    assert m.journal() == journal_before
    assert len(m.rig.ide.started) == 1
