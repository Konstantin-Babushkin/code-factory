from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path

import fakes
import pytest
from tick_harness import BRANCH, PLAN, REVIEW_ARTIFACTS, SPEC, TASK_ID, Rig, rig_for

from code_factory.models import JournalEntry, Task
from code_factory.pipeline import default_pipeline
from code_factory.status import Status
from code_factory.task_store import TaskStore

E2E_TEST = "tests/e2e/test_cap.py"
WORKTREE = fakes.FAKE_WORKTREES_ROOT / BRANCH.replace("/", "-")
DECLARED_SPEC: dict[str, object] = {
    **{key: value for key, value in SPEC.items() if key != "e2e_waiver"},
    "e2e_tests": [E2E_TEST],
}


class SimulatedCrash(BaseException):
    pass


class CrashAfterDispatchStore(TaskStore):
    is_crash_armed = True

    def save_transition(self, task: Task, entry: JournalEntry) -> None:
        super().save_transition(task, entry)
        if self.is_crash_armed and entry.reason == "dispatch":
            self.is_crash_armed = False
            raise SimulatedCrash


def seeded(tmp_path: Path, spec: Mapping[str, object]) -> Rig:
    rig = rig_for(tmp_path)
    artifacts = {**REVIEW_ARTIFACTS, "plan": PLAN, "spec": spec}
    rig.seed(
        "run_e2e",
        artifacts=artifacts,
        pipeline=default_pipeline(),
        changes={"base_sha": "base-sha-1"},
    )
    return rig


def test_a_waived_task_passes_run_e2e_and_moves_to_ai_review(tmp_path: Path) -> None:
    rig = seeded(tmp_path, SPEC)

    rig.tick()
    rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (Status.QUEUED, "ai_review")
    assert rig.processes.spawned == []
    assert str(rig.artifact("e2e_log")["output_tail"]).startswith("waived: no behavior change")


def test_an_untouched_declared_test_returns_to_implement_with_the_reason(
    tmp_path: Path,
) -> None:
    rig = seeded(tmp_path, DECLARED_SPEC)
    rig.source_control.changed[WORKTREE] = ["src/cap.py"]

    rig.tick()
    rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (Status.QUEUED, "implement")
    assert task.stage_attempts == {"run_e2e": 1}
    assert E2E_TEST in rig.read("feedback/implement.md")
    assert rig.processes.spawned == []


def test_a_touched_declared_test_runs_the_configured_suite_once(tmp_path: Path) -> None:
    rig = seeded(tmp_path, DECLARED_SPEC)
    rig.configure(target=rig.store.load_config().target.model_copy(update={"e2e_command": "e2e"}))
    rig.source_control.changed[WORKTREE] = [E2E_TEST]

    rig.tick()
    rig.tick()

    [argv] = rig.processes.spawned
    assert "e2e" in argv
    assert rig.task().stage == "run_e2e"


def test_a_failing_suite_returns_to_implement_with_its_log_as_feedback(tmp_path: Path) -> None:
    rig = seeded(tmp_path, DECLARED_SPEC)
    rig.configure(target=rig.store.load_config().target.model_copy(update={"e2e_command": "e2e"}))
    rig.source_control.changed[WORKTREE] = [E2E_TEST]
    rig.tick()
    rig.tick()
    run = rig.task().run
    assert run is not None
    rig.store.write_run_file(TASK_ID, run.run_dir, "verify.log", "1 failed: test_cap\n")
    rig.store.write_run_file(TASK_ID, run.run_dir, "exit_code", "1\n")

    rig.tick()
    rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (Status.QUEUED, "implement")
    assert task.stage_attempts == {"run_e2e": 1}
    assert "1 failed: test_cap" in rig.read("feedback/implement.md")


def test_declared_tests_without_a_configured_suite_cannot_start(tmp_path: Path) -> None:
    rig = seeded(tmp_path, DECLARED_SPEC)
    rig.source_control.changed[WORKTREE] = [E2E_TEST]

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage, task.run) == (Status.QUEUED, "run_e2e", None)
    assert task.stage_attempts == {"run_e2e": 1}
    assert task.last_error is not None
    assert "target.e2e_command" in task.last_error
    assert task.not_before == rig.clock.current + timedelta(seconds=60)
    assert rig.processes.spawned == []


@pytest.mark.parametrize(
    ("spec", "error"),
    [
        pytest.param(None, "consumed artifact spec is missing", id="missing"),
        pytest.param({**SPEC, "e2e_tests": "a.py"}, "e2e_tests must be", id="invalid"),
    ],
)
def test_an_unreadable_e2e_declaration_cannot_start(
    tmp_path: Path, spec: dict[str, object] | None, error: str
) -> None:
    rig = rig_for(tmp_path)
    artifacts = {**REVIEW_ARTIFACTS, "plan": PLAN}
    if spec is None:
        del artifacts["spec"]
    else:
        artifacts["spec"] = spec
    rig.seed(
        "run_e2e",
        artifacts=artifacts,
        pipeline=default_pipeline(),
        changes={"base_sha": "base-sha-1"},
    )

    rig.tick()

    task = rig.task()
    assert (task.status, task.stage, task.run) == (Status.QUEUED, "run_e2e", None)
    assert task.last_error is not None
    assert error in task.last_error


def test_a_crash_after_dispatch_still_records_the_waiver_on_the_next_tick(
    tmp_path: Path,
) -> None:
    rig = rig_for(tmp_path)
    rig.store = CrashAfterDispatchStore(rig.store.tasks_dir)
    rig.seed(
        "run_e2e",
        artifacts={**REVIEW_ARTIFACTS, "plan": PLAN},
        pipeline=default_pipeline(),
        changes={"base_sha": "base-sha-1"},
    )

    with pytest.raises(SimulatedCrash):
        rig.tick()
    crashed = rig.task()
    rig.tick()
    rig.tick()

    assert crashed.run is not None
    assert crashed.run.sent_at is None
    assert rig.task().stage == "ai_review"
    assert str(rig.artifact("e2e_log")["output_tail"]).startswith("waived:")
