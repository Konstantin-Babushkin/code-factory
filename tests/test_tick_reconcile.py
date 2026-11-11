import logging
from collections import deque
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path

import pytest
from tick_harness import (
    PID,
    PLAN,
    REVIEW_ARTIFACTS,
    SPEC,
    TASK_ID,
    THREAD,
    Rig,
    rig_for,
)

from code_factory import lifecycle
from code_factory.models import (
    Conflict,
    GateMode,
    Pipeline,
    T3Config,
    ThreadStatus,
    VerifierConfig,
)
from code_factory.pipeline import default_pipeline
from code_factory.ports import AgentIDEUnavailable
from code_factory.status import Status

SECOND_TASK = "T-0002"
SECOND_THREAD = "thread-2"
STAGE_WAIT = timedelta(seconds=61)


def pipeline_with(stage_name: str, **changes: object) -> Pipeline:
    base = default_pipeline()
    stages = [s.model_copy(update=changes) if s.name == stage_name else s for s in base.stages]
    return base.model_copy(update={"stages": stages})


def dispatched_discuss(
    tmp_path: Path,
    pipeline: Pipeline | None = None,
    changes: Mapping[str, object] | None = None,
) -> Rig:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False, pipeline=pipeline, changes=changes)
    rig.tick()
    return rig


def dispatched_command(tmp_path: Path, changes: Mapping[str, object] | None = None) -> Rig:
    rig = rig_for(tmp_path)
    rig.seed("run_checks", artifacts={"spec": SPEC, "plan": PLAN}, changes=changes)
    rig.tick()
    return rig


def finish_command(rig: Rig, exit_code: int, output: str) -> None:
    run = rig.task().run
    assert run is not None
    rig.store.write_run_file(TASK_ID, run.run_dir, "verify.log", output)
    rig.store.write_run_file(TASK_ID, run.run_dir, "exit_code", f"{exit_code}\n")


def reasons(rig: Rig) -> list[str]:
    return [entry.reason for entry in rig.store.read_journal(TASK_ID)]


def test_a_held_task_with_a_lease_is_skipped(tmp_path: Path) -> None:
    rig = dispatched_discuss(tmp_path)
    pinned = rig.store.load_pinned(TASK_ID)
    rig.store.save_task(lifecycle.transition(pinned.task, lifecycle.Hold(), pinned.pipeline))
    rig.write_report(SPEC)
    rig.settle_thread()
    before = rig.snapshot()

    rig.tick()

    assert rig.snapshot() == before
    assert rig.task().status is Status.HELD


def test_an_idle_thread_with_a_valid_report_applies_the_outcome(tmp_path: Path) -> None:
    rig = dispatched_discuss(tmp_path)
    rig.store.write_feedback(TASK_ID, "discuss", "old feedback")
    rig.write_report(SPEC)
    rig.settle_thread()

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage, task.run) == (Status.WAITING, "discuss", None)
    assert rig.artifact("spec")["goal"] == SPEC["goal"]
    assert not rig.exists("feedback/discuss.md")
    assert reasons(rig)[-1] == "stage done ok"


def test_an_idle_thread_without_a_report_is_nudged_once_then_counts_a_failed_attempt(
    tmp_path: Path,
) -> None:
    rig = dispatched_discuss(tmp_path)
    rig.settle_thread()

    rig.tick()
    nudged = rig.task()
    rig.settle_thread()
    rig.tick()

    failed = rig.task()
    assert len(rig.ide.sent) == 1
    assert nudged.run is not None
    assert nudged.run.nudged
    assert (failed.status, failed.stage, failed.run) == (Status.QUEUED, "discuss", None)
    assert failed.stage_attempts == {"discuss": 1}
    assert failed.last_error == "no report after nudge"
    assert failed.not_before == rig.clock.current + timedelta(seconds=60)
    assert rig.read("feedback/discuss.md") == (
        "The previous discuss run did not finish: no report after nudge"
    )
    assert reasons(rig)[-1] == "run failed"


def test_a_thread_waiting_for_an_answer_blocks_the_task_with_its_question(tmp_path: Path) -> None:
    rig = dispatched_discuss(tmp_path)
    rig.settle_thread(ThreadStatus.WAITING_FOR_ANSWER, "Which cap value?")

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage, task.run) == (Status.BLOCKED, "discuss", None)
    assert rig.read("questions.md") == "Which cap value?"
    assert task.stage_attempts == {}


def test_a_report_with_questions_blocks_the_task_and_writes_them(tmp_path: Path) -> None:
    rig = dispatched_discuss(tmp_path)
    rig.write_report({**SPEC, "outcome": "questions", "questions": "Which cap?"})
    rig.settle_thread()

    rig.tick()

    assert rig.task().status is Status.BLOCKED
    assert rig.read("questions.md") == "Which cap?"
    assert not rig.exists("artifacts/spec.json")


def test_a_busy_thread_silent_past_the_stall_timeout_is_a_counted_failure_with_backoff(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = dispatched_discuss(tmp_path)
    rig.clock.advance(minutes=16)

    with caplog.at_level(logging.INFO):
        rig.tick()

    task = rig.task()
    assert (task.status, task.stage, task.run) == (Status.QUEUED, "discuss", None)
    assert task.stage_attempts == {"discuss": 1}
    assert task.last_error == "run stalled: 16 min > 15 min"
    assert task.not_before == rig.clock.current + timedelta(seconds=60)
    assert reasons(rig)[-1] == "run stalled"
    messages = [record.message for record in caplog.records]
    assert "run unhealthy" in messages
    assert "agent ide has no interrupt" in messages


def test_a_busy_thread_with_fresh_activity_is_left_alone(tmp_path: Path) -> None:
    rig = dispatched_discuss(tmp_path)
    rig.clock.advance(minutes=5)
    before = rig.snapshot()

    rig.tick()

    assert rig.snapshot() == before
    assert rig.task().status is Status.RUNNING


def test_a_run_past_its_stage_timeout_is_cancelled_through_the_executor_and_fails(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    rig.configure(stage_timeout_minutes={"run_checks": 1})
    rig.seed("run_checks")
    rig.tick()
    rig.clock.advance(minutes=2)

    rig.tick()

    task = rig.task()
    assert rig.processes.killed == [PID]
    assert (task.status, task.stage) == (Status.QUEUED, "run_checks")
    assert task.last_error == "run timed_out: 2 min > 1 min"
    assert task.stage_attempts == {"run_checks": 1}
    assert reasons(rig)[-1] == "run timed_out"


def test_a_failed_thread_counts_an_attempt_and_the_backoff_doubles_on_the_second_failure(
    tmp_path: Path,
) -> None:
    rig = dispatched_discuss(tmp_path, changes={"stage_attempts": {"discuss": 1}, "attempt": 1})
    rig.settle_thread(ThreadStatus.FAILED)

    rig.tick()

    task = rig.task()
    assert task.stage_attempts == {"discuss": 2}
    assert task.last_error == "agent run failed"
    assert task.not_before == rig.clock.current + timedelta(seconds=120)


def test_the_third_run_error_fails_the_task_and_writes_no_feedback(tmp_path: Path) -> None:
    rig = dispatched_discuss(tmp_path, changes={"stage_attempts": {"discuss": 2}, "attempt": 2})
    rig.settle_thread(ThreadStatus.FAILED)

    rig.tick()

    task = rig.task()
    assert (task.status, task.run, task.not_before) == (Status.FAILED, None, None)
    assert task.last_error == "agent run failed"
    assert not rig.exists("feedback/discuss.md")


@pytest.mark.parametrize(
    ("ambiguity", "status", "stage"),
    [(0.1, Status.RUNNING, "plan"), (0.5, Status.WAITING, "discuss")],
)
def test_an_auto_gate_reads_the_value_from_the_report_of_its_own_stage(
    tmp_path: Path, ambiguity: float, status: Status, stage: str
) -> None:
    pipeline = pipeline_with("discuss", gate=GateMode.AUTO, gate_field="ambiguity")
    rig = dispatched_discuss(tmp_path, pipeline)
    rig.write_report({**SPEC, "ambiguity": ambiguity})
    rig.settle_thread()

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (status, stage)


@pytest.mark.parametrize(
    ("ambiguity", "status", "stage"),
    [(0.1, Status.RUNNING, "implement"), (0.5, Status.WAITING, "plan")],
)
def test_an_auto_gate_falls_back_to_the_value_in_a_consumed_artifact(
    tmp_path: Path, ambiguity: float, status: Status, stage: str
) -> None:
    pipeline = pipeline_with("plan", gate=GateMode.AUTO, gate_field="ambiguity")
    rig = rig_for(tmp_path)
    rig.seed("plan", artifacts={"spec": {**SPEC, "ambiguity": ambiguity}}, pipeline=pipeline)
    rig.tick()
    rig.write_report(PLAN)
    rig.settle_thread()

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (status, stage)
    assert rig.artifact("plan")["summary"] == PLAN["summary"]


def test_a_failing_command_routes_back_with_its_output_as_feedback_for_the_next_message(
    tmp_path: Path,
) -> None:
    rig = dispatched_command(tmp_path)
    finish_command(rig, 2, "FAILED test_cap\n")

    rig.tick()

    task = rig.task()
    feedback = rig.read("feedback/implement.md")
    assert (task.status, task.stage) == (Status.QUEUED, "implement")
    assert task.not_before == rig.clock.current + timedelta(seconds=60)
    assert task.stage_attempts == {"run_checks": 1}
    assert task.last_error == "stage run_checks reported fail"
    assert feedback.startswith("The previous run_checks run reported fail:\n\n")
    assert "exit_code: 2" in feedback
    assert "FAILED test_cap" in feedback
    assert reasons(rig)[-1] == "stage done fail"
    assert rig.ide.sent == []

    rig.clock.advance(seconds=61)
    rig.tick()

    (sent,) = rig.ide.sent
    assert "FAILED test_cap" in sent.message


def test_a_failing_command_waits_for_its_backoff_before_the_next_dispatch(tmp_path: Path) -> None:
    rig = dispatched_command(tmp_path)
    finish_command(rig, 2, "boom\n")
    rig.tick()
    rig.clock.advance(seconds=30)

    rig.tick()

    assert rig.ide.sent == []
    assert rig.task().stage == "implement"


def test_the_third_failure_of_a_command_fails_the_task_and_dispatches_nothing_more(
    tmp_path: Path,
) -> None:
    rig = dispatched_command(tmp_path, {"stage_attempts": {"run_checks": 2}, "attempt": 2})
    finish_command(rig, 1, "still red\n")

    rig.tick()
    rig.clock.advance(minutes=30)
    rig.tick()

    task = rig.task()
    assert (task.status, task.stage, task.not_before) == (Status.FAILED, "run_checks", None)
    assert task.last_error == "stage run_checks reported fail"
    assert not rig.exists("feedback/implement.md")
    assert len(rig.processes.spawned) == 1
    assert rig.ide.sent == []


def test_a_passing_command_stores_its_log_as_an_artifact_and_advances(tmp_path: Path) -> None:
    rig = dispatched_command(tmp_path)
    finish_command(rig, 0, "1348 passed\n")

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (Status.QUEUED, "ai_review")
    assert rig.artifact("verify_log")["exit_code"] == 0
    assert "1348 passed" in str(rig.artifact("verify_log")["output_tail"])


def test_a_failing_review_verdict_feeds_its_issues_to_the_next_implement_message(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    rig.configure(
        t3=T3Config(provider="claudeAgent", model="claude-opus-5-5"),
        verifier=VerifierConfig(provider="claudeAgent", model="claude-sonnet-5-5"),
    )
    artifacts = {k: v for k, v in REVIEW_ARTIFACTS.items() if k != "verdict"}
    rig.seed("ai_review", artifacts={**artifacts, "plan": PLAN})
    rig.tick()
    rig.write_report(
        {
            "outcome": "fail",
            "goal_met": False,
            "checks_run": ["read diff"],
            "issues": ["cap ignored"],
        }
    )
    rig.ide.finish(SECOND_THREAD)

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (Status.QUEUED, "implement")
    assert task.stage_attempts == {"ai_review": 1}
    assert "cap ignored" in rig.read("feedback/implement.md")
    assert not rig.exists("artifacts/verdict.json")

    rig.clock.advance(seconds=61)
    rig.tick()

    assert "cap ignored" in rig.ide.sent[-1].message


def test_a_clean_rebase_finishes_on_the_next_tick_and_stores_its_result(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.seed("rebase")
    rig.tick()

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (Status.RUNNING, "run_checks")
    assert rig.artifact("rebase_result")["base_sha"] == "base-sha-1"


def test_a_rebase_that_stays_in_conflict_blocks_the_task_with_the_files_listed(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    rig.configure(max_attempts_per_stage=1)
    conflict = Conflict(("a.py", "b.py"))
    rig.source_control.rebase_outcomes = deque([conflict])
    rig.source_control.continue_outcomes = deque([conflict])
    rig.seed("rebase")
    rig.tick()
    rig.settle_thread()

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage, task.run) == (Status.BLOCKED, "rebase", None)
    assert "a.py" in rig.read("questions.md")
    assert "b.py" in rig.read("questions.md")
    assert len(rig.source_control.aborted) == 1


def test_a_published_pr_waits_at_the_human_gate_with_its_url(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.seed("human_review", artifacts=REVIEW_ARTIFACTS)
    rig.tick()

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage, task.run) == (Status.WAITING, "human_review", None)
    assert task.pr_url == "https://code.example/o/r/pull/1"
    assert len(rig.code_host.created) == 1


def test_an_ide_outage_on_poll_leaves_that_task_alone_and_still_reconciles_the_others(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False)
    rig.seed("discuss", has_thread=False, task_id=SECOND_TASK)
    rig.tick()
    for task_id in (TASK_ID, SECOND_TASK):
        rig.write_report(SPEC, task_id)
    rig.ide.finish(THREAD)
    rig.ide.finish(SECOND_THREAD)
    first_before = rig.task()
    rig.ide.error = AgentIDEUnavailable("thread show", "down")

    with caplog.at_level(logging.WARNING):
        rig.tick()

    assert rig.task() == first_before
    assert rig.task(SECOND_TASK).status is Status.WAITING
    assert "ide unavailable; retried next tick" in [r.message for r in caplog.records]


def test_a_failed_stage_logs_the_transition_with_outcome_and_backoff_end(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = dispatched_command(tmp_path)
    finish_command(rig, 2, "boom\n")

    with caplog.at_level(logging.INFO):
        rig.tick()

    (record,) = [
        r
        for r in caplog.records
        if r.message == "task transition" and r.__dict__["reason"] == "stage done fail"
    ]
    assert record.__dict__["outcome"] == "fail"
    assert record.__dict__["not_before"] == (rig.clock.current + timedelta(seconds=60)).isoformat()
    assert record.__dict__["run_id"] == "run_checks:1"
    assert (record.__dict__["from_stage"], record.__dict__["to_stage"]) == (
        "run_checks",
        "implement",
    )
