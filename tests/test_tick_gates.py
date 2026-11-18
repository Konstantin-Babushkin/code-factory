import json
import logging
from collections import deque
from pathlib import Path

import pytest
from factories import CHECKOUT, REPO_URL
from tick_harness import PLAN, REVIEW_ARTIFACTS, SPEC, TASK_ID, THREAD, Rig, rig_for

from code_factory.models import (
    Organize,
    Outcome,
    Pipeline,
    PrState,
    StageKind,
    StageSpec,
    TargetConfig,
    Task,
)
from code_factory.pipeline import default_pipeline
from code_factory.ports import CodeHostError, SourceControlError
from code_factory.status import Status
from code_factory.tick import CHANGES_REQUESTED_FEEDBACK

PR_URL = "https://code.example/o/r/pull/1"
SECOND_TASK = "T-0002"
SECOND_PR_URL = "https://code.example/o/r/pull/2"
NOTE = "Reviewer requested changes on {pr_url}; read the review comments with gh and address them"
FOLLOW_UP = StageSpec(name="announce", kind=StageKind.COMMAND, run="echo merged")


def waiting_at_review(
    rig: Rig,
    *states: PrState,
    pr_state: PrState | None = None,
    task_id: str = TASK_ID,
    pr_url: str = PR_URL,
    has_thread: bool = True,
    pipeline: Pipeline | None = None,
) -> Task:
    task = rig.seed(
        "human_review",
        status=Status.WAITING,
        task_id=task_id,
        has_thread=has_thread,
        pipeline=pipeline,
        changes={"pr_url": pr_url, "pr_state": pr_state},
    )
    rig.code_host.states[pr_url] = deque(states)
    return task


def journal_reasons(rig: Rig, task_id: str = TASK_ID) -> list[str]:
    return [entry.reason for entry in rig.store.read_journal(task_id)]


def records_named(caplog: pytest.LogCaptureFixture, message: str) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.message == message]


def test_the_note_names_the_pr_and_points_at_the_review_comments() -> None:
    assert CHANGES_REQUESTED_FEEDBACK == NOTE


def test_a_merged_pr_cleans_up_and_finishes_the_task(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    task = waiting_at_review(rig, PrState.MERGED)

    with caplog.at_level(logging.INFO):
        report = rig.tick()

    finished = rig.task()
    assert (finished.status, finished.stage) == (Status.DONE, None)
    assert task.worktree is not None
    assert task.branch is not None
    assert rig.source_control.cleaned == [(CHECKOUT, task.worktree, task.branch)]
    assert journal_reasons(rig)[-1] == "pr merged"
    assert [applied.event for applied in report.applied] == ["approve"]
    assert rig.ide.organized == [(THREAD, Organize.ARCHIVE)]
    assert rig.ide.renamed[-1] == (THREAD, "0001 done · Sample task")
    assert records_named(caplog, "thread archived")


def test_a_failed_cleanup_keeps_the_task_waiting_and_the_next_tick_retries_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    task = waiting_at_review(rig, PrState.MERGED)
    rig.source_control.error = SourceControlError("clean up", "worktree is busy")

    with caplog.at_level(logging.WARNING):
        rig.tick()

    waiting = rig.task()
    assert (waiting.status, waiting.stage, waiting.pr_state) == (
        Status.WAITING,
        "human_review",
        None,
    )
    (failure,) = records_named(caplog, "cleanup failed")
    assert failure.levelno == logging.ERROR
    assert "worktree is busy" in getattr(failure, "reason", "")
    assert rig.source_control.cleaned == []

    rig.tick()

    assert rig.task().status is Status.DONE
    assert task.worktree is not None
    assert task.branch is not None
    assert rig.source_control.cleaned == [(CHECKOUT, task.worktree, task.branch)]


@pytest.mark.parametrize("hostile", ["main", "cf/T-0002-sample-task", "cf/T-0001-sample-task-x"])
def test_a_merged_pr_never_cleans_up_a_branch_the_runner_did_not_choose(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, hostile: str
) -> None:
    rig = rig_for(tmp_path)
    waiting_at_review(rig, PrState.MERGED)
    rig.store.save_task(rig.task().model_copy(update={"branch": hostile}))

    with caplog.at_level(logging.WARNING):
        rig.tick()

    waiting = rig.task()
    assert (waiting.status, waiting.stage) == (Status.WAITING, "human_review")
    assert rig.source_control.cleaned == []
    (failure,) = records_named(caplog, "cleanup failed")
    assert failure.levelno == logging.ERROR
    assert "branch guard" in getattr(failure, "reason", "")
    assert hostile in getattr(failure, "reason", "")


@pytest.mark.parametrize("hostile", ["main", "cf/T-0002-sample-task"])
def test_publishing_a_branch_the_runner_did_not_choose_is_a_counted_setup_failure(
    tmp_path: Path, hostile: str
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("human_review", artifacts=REVIEW_ARTIFACTS, changes={"branch": hostile})

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (Status.QUEUED, "human_review")
    assert task.last_error is not None
    assert hostile in task.last_error
    assert task.stage_attempts == {"human_review": 1}
    assert rig.source_control.pushed == []
    assert rig.code_host.created == []


def test_a_merged_pr_of_a_task_without_a_worktree_finishes_without_cleanup(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    waiting_at_review(rig, PrState.MERGED, has_thread=False)

    rig.tick()

    assert rig.task().status is Status.DONE
    assert rig.source_control.cleaned == []


def test_a_closed_pr_cancels_the_task_and_removes_nothing(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    waiting_at_review(rig, PrState.CLOSED)

    rig.tick()

    cancelled = rig.task()
    assert (cancelled.status, cancelled.stage) == (Status.CANCELLED, None)
    assert rig.source_control.cleaned == []
    assert journal_reasons(rig)[-1] == "pr closed"


def test_changes_requested_rejects_to_the_on_reject_stage_with_a_pointer(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    waiting_at_review(rig, PrState.CHANGES_REQUESTED)

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage, task.pr_state) == (
        Status.QUEUED,
        "implement",
        PrState.CHANGES_REQUESTED,
    )
    assert rig.read("feedback/implement.md") == NOTE.format(pr_url=PR_URL)
    assert journal_reasons(rig)[-2:] == ["pr changes requested", "stage cannot start"]


def test_the_requested_changes_reach_the_rerun_prompt(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    waiting_at_review(rig, PrState.CHANGES_REQUESTED)
    rig.store.write_artifact(TASK_ID, "spec", json.dumps(SPEC))
    rig.store.write_artifact(TASK_ID, "plan", json.dumps(PLAN))

    rig.tick()

    assert rig.task().status is Status.RUNNING
    assert NOTE.format(pr_url=PR_URL) in rig.ide.sent[-1].message


def test_a_pr_that_stays_changes_requested_after_the_republish_causes_no_second_reject(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    waiting_at_review(rig, PrState.CHANGES_REQUESTED, pr_state=PrState.CHANGES_REQUESTED)
    before = rig.snapshot()

    report = rig.tick()

    assert report.applied == []
    assert rig.snapshot() == before


def test_an_approval_then_new_requested_changes_cause_exactly_one_new_reject(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    waiting_at_review(
        rig, PrState.OPEN, PrState.CHANGES_REQUESTED, pr_state=PrState.CHANGES_REQUESTED
    )

    rig.tick()
    observed = rig.task()
    rig.tick()
    rejected = rig.task()
    rig.tick()

    assert (observed.status, observed.pr_state) == (Status.WAITING, PrState.OPEN)
    assert (rejected.status, rejected.stage) == (Status.QUEUED, "implement")
    assert journal_reasons(rig).count("pr changes requested") == 1


def test_an_open_pr_is_recorded_once(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    waiting_at_review(rig, PrState.OPEN)

    rig.tick()
    recorded = rig.snapshot()
    report = rig.tick()

    task = rig.task()
    assert (task.status, task.pr_state) == (Status.WAITING, PrState.OPEN)
    assert journal_reasons(rig).count("pr observed") == 1
    assert report.applied == []
    assert rig.snapshot() == recorded


def test_a_merge_that_does_not_end_the_pipeline_queues_the_next_stage_without_cleanup(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    base = default_pipeline()
    pipeline = base.model_copy(update={"stages": [*base.stages, FOLLOW_UP]})
    waiting_at_review(rig, PrState.MERGED, pipeline=pipeline)

    rig.tick()

    merged = [e for e in rig.store.read_journal(TASK_ID) if e.reason == "pr merged"]
    assert [(e.to_stage, e.to_status) for e in merged] == [("announce", Status.QUEUED)]
    assert rig.source_control.cleaned == []


def test_a_pr_state_error_leaves_that_task_alone_and_the_others_are_still_checked(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    waiting_at_review(rig, PrState.MERGED)
    waiting_at_review(rig, PrState.MERGED, task_id=SECOND_TASK, pr_url=SECOND_PR_URL)
    rig.code_host.error = CodeHostError("pr view", "gh is unreachable")

    with caplog.at_level(logging.WARNING):
        rig.tick()

    assert rig.task().status is Status.WAITING
    assert rig.task(SECOND_TASK).status is Status.DONE
    (warning,) = records_named(caplog, "pr state unavailable")
    assert getattr(warning, "task_id", "") == TASK_ID
    assert "gh is unreachable" in getattr(warning, "reason", "")


def test_a_missing_target_checkout_skips_the_pr_check(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    waiting_at_review(rig, PrState.MERGED)
    rig.configure(target=TargetConfig(repo_url=REPO_URL))
    before = rig.snapshot()

    with caplog.at_level(logging.WARNING):
        rig.tick()

    assert rig.snapshot() == before
    assert len(records_named(caplog, "pr state not checked")) == 1


def test_a_task_waiting_at_a_human_gate_without_a_pr_is_not_polled(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.seed("human_review", status=Status.WAITING)
    rig.code_host.error = CodeHostError("pr view", "must not be called")
    before = rig.snapshot()

    report = rig.tick()

    assert report.applied == []
    assert rig.snapshot() == before
    assert rig.code_host.error is not None


def finish_discuss_with(tmp_path: Path, outcome: Outcome) -> Rig:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False)
    rig.tick()
    rig.write_report({**SPEC, "outcome": outcome.value, "questions": "Which cap?"})
    rig.settle_thread()
    rig.tick()
    return rig


def test_stage_done_questions_journals_outcome_questions(tmp_path: Path) -> None:
    rig = finish_discuss_with(tmp_path, Outcome.QUESTIONS)

    entry = rig.store.read_journal(TASK_ID)[-1]

    assert (entry.event, entry.outcome) == ("stage_done", Outcome.QUESTIONS)


def test_stage_done_needs_human_journals_outcome_needs_human(tmp_path: Path) -> None:
    rig = finish_discuss_with(tmp_path, Outcome.NEEDS_HUMAN)

    entry = rig.store.read_journal(TASK_ID)[-1]

    assert (entry.event, entry.outcome) == ("stage_done", Outcome.NEEDS_HUMAN)
