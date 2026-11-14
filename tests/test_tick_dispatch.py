import logging
from datetime import timedelta
from pathlib import Path

import pytest
from fakes import FakeAgentIDE
from tick_harness import (
    BRANCH,
    BRIEF_TEXT,
    PID,
    PLAN,
    REVIEW_ARTIFACTS,
    SPEC,
    TASK_ID,
    THREAD,
    TICKS,
    VERDICT,
    VERIFY_LOG,
    rig_for,
)

from code_factory.models import PrState, SendReceipt, ThreadState
from code_factory.ports import AgentIDEError, AgentIDEUnavailable, PushRejected, ThreadNotFound
from code_factory.reports import report_command
from code_factory.status import Status

SECRET = "SECRET-9"


class UnavailableOnSend(FakeAgentIDE):
    def send(self, thread_id: str, message: str) -> SendReceipt:
        del thread_id, message
        error = AgentIDEUnavailable("thread send", "down")
        raise error


def warnings_named(caplog: pytest.LogCaptureFixture, message: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.levelno == logging.WARNING and r.message == message]


def test_agent_message_holds_the_brief_the_artifact_block_the_feedback_and_the_report_contract(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("plan", artifacts={"spec": SPEC})
    rig.store.write_feedback(TASK_ID, "plan", "FEEDBACK-TEXT")

    rig.tick()

    message = rig.ide.sent[0].message
    assert BRIEF_TEXT in message
    assert "goal: retry cap lives in factory.yaml" in message
    assert "outcome" not in message.split("## Spec")[1].split("## Feedback")[0]
    assert "FEEDBACK-TEXT" in message
    assert message.endswith(f"When done, run:\n\n{report_command(TASK_ID, 'plan')}\n")
    assert rig.read("runs/01-plan/prompt.md") == message


def test_missing_consumed_artifact_counts_a_failed_start_and_names_the_artifact(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("plan")

    with caplog.at_level(logging.WARNING):
        rig.tick()

    task = rig.task()
    assert (task.status, task.stage, task.run) == (Status.QUEUED, "plan", None)
    assert task.stage_attempts == {"plan": 1}
    assert task.last_error is not None
    assert "spec" in task.last_error
    assert task.not_before == rig.clock.current + timedelta(seconds=60)
    assert rig.store.read_journal(TASK_ID)[-1].reason == "stage cannot start"
    assert not list(rig.task_dir().glob("runs/*"))
    assert rig.ide.sent == []
    (record,) = warnings_named(caplog, "stage cannot start")
    assert "spec" in record.__dict__["reason"]


def test_command_stage_without_a_worktree_fails_setup_before_dispatch(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.seed("run_checks", artifacts={"spec": SPEC}, changes={"worktree": None})

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage, task.run) == (Status.QUEUED, "run_checks", None)
    assert task.attempt == 0
    assert task.stage_attempts == {"run_checks": 1}
    assert task.last_error is not None
    assert "no worktree yet" in task.last_error
    journal = rig.store.read_journal(TASK_ID)
    assert journal[-1].reason == "stage cannot start"
    assert all(entry.reason != "dispatch" for entry in journal)
    assert rig.processes.spawned == []
    assert not list(rig.task_dir().glob("runs/*"))


def test_a_task_that_cannot_start_fails_when_its_attempts_run_out(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.seed("plan")

    for _ in range(3):
        rig.tick()
        rig.clock.advance(minutes=30)

    task = rig.task()
    assert (task.status, task.stage_attempts, task.not_before) == (
        Status.FAILED,
        {"plan": 3},
        None,
    )
    assert task.last_error is not None
    assert "spec" in task.last_error


class VanishedThread(FakeAgentIDE):
    def show(self, thread_id: str) -> ThreadState:
        error = ThreadNotFound("thread show", thread_id)
        raise error


class OddShape(FakeAgentIDE):
    def show(self, thread_id: str) -> ThreadState:
        del thread_id
        error = AgentIDEError("thread show", "unexpected output shape")
        raise error


@pytest.mark.parametrize(
    ("ide", "expected_error"),
    [
        (VanishedThread(), "thread thread-1 not found"),
        (OddShape(), "unexpected output shape"),
    ],
    ids=["thread gone", "bare ide error"],
)
def test_an_ide_error_while_preparing_is_counted_and_backed_off(
    tmp_path: Path, ide: FakeAgentIDE, expected_error: str
) -> None:
    rig = rig_for(tmp_path)
    rig.ide = ide
    rig.seed("plan", artifacts={"spec": SPEC})

    rig.tick()

    task = rig.task()
    assert (task.status, task.run, task.stage_attempts) == (Status.QUEUED, None, {"plan": 1})
    assert task.last_error is not None
    assert expected_error in task.last_error
    assert task.not_before == rig.clock.current + timedelta(seconds=60)
    assert not list(rig.task_dir().glob("runs/*"))


def test_a_backed_off_task_takes_no_slot_from_a_healthy_task(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.configure(max_running=1)
    rig.seed("plan")
    rig.seed("discuss", task_id="T-0002", has_thread=False)

    rig.tick()

    assert rig.task().stage_attempts == {"plan": 1}
    assert rig.task("T-0002").status is Status.QUEUED

    rig.tick()

    assert rig.task("T-0002").status is Status.RUNNING


def test_a_task_that_cannot_start_does_not_block_the_next_task(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.seed("plan")
    rig.seed("discuss", task_id="T-0002", has_thread=False)

    rig.tick()

    assert rig.task().status is Status.QUEUED
    assert rig.task("T-0002").status is Status.RUNNING
    assert len(rig.ide.started) == 1


def test_secrets_of_the_container_never_reach_the_sent_message_or_prompt_md(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    rig.environ["GH_TOKEN"] = SECRET
    rig.seed("plan", artifacts={"spec": SPEC}, brief=f"use the token {SECRET} to log in")

    rig.tick()

    message = rig.ide.sent[0].message
    prompt = rig.read("runs/01-plan/prompt.md")
    assert SECRET not in message
    assert SECRET not in prompt
    assert "use the token *** to log in" in message
    assert prompt == message


def test_secrets_never_reach_review_md_or_the_pr_body(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.environ["GH_TOKEN"] = SECRET
    artifacts = {**REVIEW_ARTIFACTS, "verify_log": {**VERIFY_LOG, "output_tail": f"key {SECRET}"}}
    rig.seed("human_review", artifacts=artifacts)

    rig.tick()

    review = rig.read("review.md")
    assert SECRET not in review
    assert "key ***" in review
    assert rig.code_host.created[0].body == review


def test_command_stage_is_started_in_the_task_worktree_and_the_lease_is_saved(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("run_checks", artifacts={"spec": SPEC})

    rig.tick()

    task = rig.task()
    (argv,) = rig.processes.spawned
    assert argv[4] == "make verify"
    assert argv[-2] == str(task.worktree)
    assert argv[-1].endswith("runs/01-run_checks/pid")
    assert task.status is Status.RUNNING
    assert task.run is not None
    assert task.run.sent_at == rig.clock.current
    assert rig.read("runs/01-run_checks/pid") == f"{PID} {TICKS}\n"
    assert rig.read("runs/01-run_checks/prompt.md") == ""


def test_rebase_stage_is_started_and_the_base_sha_is_saved_on_the_task(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.seed("rebase")

    rig.tick()

    task = rig.task()
    assert task.status is Status.RUNNING
    assert task.run is not None
    assert task.run.sent_at is not None
    assert task.base_sha == "base-sha-1"
    assert rig.source_control.rebased == [(task.worktree, "base-sha-1")]


def test_publish_body_leads_with_summary_debt_item_and_notes(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    artifacts = {
        **REVIEW_ARTIFACTS,
        "spec": {**SPEC, "reviewer_summary": "Makes the retry cap configurable."},
        "verdict": {**VERDICT, "issues": ["The new error path has no test."]},
    }
    rig.seed("human_review", artifacts=artifacts, changes={"source": "docs/tech_debt/active/x.md"})
    rig.store.create_run_dir(TASK_ID, "discuss")
    rig.store.create_run_dir(TASK_ID, "plan")

    rig.tick()

    visible = rig.read("review.md").split("<details>")[0]
    assert visible.splitlines()[0] == "Makes the retry cap configurable."
    assert "Closes debt: docs/tech_debt/active/x.md" in visible
    assert "\u2705 Checks passed" in visible
    assert "- The new error path has no test." in visible


def test_publish_stage_saves_the_rendered_body_as_review_md_and_opens_one_draft_pr(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("human_review", artifacts=REVIEW_ARTIFACTS, changes={"cost_usd": 1.5})
    rig.store.create_run_dir(TASK_ID, "discuss")
    rig.store.create_run_dir(TASK_ID, "plan")

    rig.tick()

    review = rig.read("review.md")
    (created,) = rig.code_host.created
    task = rig.task()
    assert created.body == review
    assert "goal: retry cap lives in factory.yaml" in review
    assert "exit 0 — 1348 passed" in review
    assert "USD" not in review
    assert (task.pr_url, task.pr_state) == ("https://code.example/o/r/pull/1", PrState.OPEN)
    assert rig.source_control.pushed == [(task.worktree, BRANCH)]


def test_a_permanent_start_error_fails_the_run_with_backoff_and_keeps_the_task_queued(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("human_review", artifacts=REVIEW_ARTIFACTS)
    rig.source_control.error = PushRejected(BRANCH, "stale lease")

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage, task.run) == (Status.QUEUED, "human_review", None)
    assert task.last_error == "push failed: stale lease"
    assert task.stage_attempts == {"human_review": 1}
    assert task.not_before == rig.clock.current + timedelta(seconds=60)
    assert rig.code_host.created == []
    assert [entry.reason for entry in rig.store.read_journal(TASK_ID)][-2:] == [
        "dispatch",
        "run failed",
    ]


def test_a_transient_error_on_send_leaves_the_intent_lease_for_the_next_tick(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    rig.ide = UnavailableOnSend()
    rig.seed("plan", artifacts={"spec": SPEC})

    with caplog.at_level(logging.WARNING):
        rig.tick()

    task = rig.task()
    assert (task.status, task.attempt) == (Status.RUNNING, 1)
    assert task.run is not None
    assert task.run.sent_at is None
    assert task.stage_attempts == {}
    assert rig.exists("runs/01-plan/prompt.md")
    assert len(warnings_named(caplog, "ide unavailable; retried next tick")) == 1


def test_an_ide_outage_while_preparing_changes_nothing(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.seed("plan", artifacts={"spec": SPEC})
    rig.ide.error = AgentIDEUnavailable("thread show", "down")
    before = rig.snapshot()

    rig.tick()

    assert rig.snapshot() == before
    assert rig.task().status is Status.QUEUED


def test_implement_is_sent_to_the_task_thread_on_the_task_branch(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.seed("implement", artifacts={"spec": SPEC, "plan": PLAN})

    rig.tick()

    (sent,) = rig.ide.sent
    task = rig.task()
    assert sent.thread_id == THREAD
    assert (task.thread_id, task.branch) == (THREAD, BRANCH)
    assert "files_touched" in sent.message
