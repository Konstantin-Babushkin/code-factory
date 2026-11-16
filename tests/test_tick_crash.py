from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fakes import FakeAgentIDE, FakeCodeHost
from journals import dispatch
from tick_harness import (
    PLAN,
    REVIEW_ARTIFACTS,
    SPEC,
    TASK_ID,
    THREAD,
    ProcessLog,
    Rig,
    rig_for,
)

from code_factory.models import (
    JournalEntry,
    PrRef,
    SendReceipt,
    Task,
    ThreadSpec,
    ThreadStart,
    ThreadStatus,
)
from code_factory.pipeline import default_pipeline
from code_factory.ports import AgentIDEOutcomeUnknown
from code_factory.status import Status
from code_factory.task_store import JOURNAL_FILE, TaskStore, append_journal_line

STAGE_DONE_FAIL = "stage done fail"
STAGE_DONE_OK = "stage done ok"


class SimulatedCrash(BaseException):
    def __init__(self, point: str) -> None:
        super().__init__(f"crash after {point}")
        self.point = point


def outcome_unknown() -> AgentIDEOutcomeUnknown:
    return AgentIDEOutcomeUnknown("thread send", "timed out")


@dataclass
class CrashingIDE(FakeAgentIDE):
    crash_after: set[str] = field(default_factory=set)
    unknown_send: str | None = None

    def start_thread(self, checkout: Path, message: str, spec: ThreadSpec) -> ThreadStart:
        started = super().start_thread(checkout, message, spec)
        self._crash("start_thread")
        return started

    def send(self, thread_id: str, message: str) -> SendReceipt:
        if self.unknown_send == "before":
            self.unknown_send = None
            raise outcome_unknown()
        receipt = super().send(thread_id, message)
        self.finish(thread_id, ThreadStatus.BUSY)
        if self.unknown_send == "after":
            self.unknown_send = None
            raise outcome_unknown()
        self._crash("send")
        return receipt

    def _crash(self, point: str) -> None:
        if point in self.crash_after:
            self.crash_after.discard(point)
            raise SimulatedCrash(point)


class CrashingStore(TaskStore):
    def __init__(self, tasks_dir: Path) -> None:
        super().__init__(tasks_dir)
        self.save_crashes: dict[str, str] = {}
        self.is_artifact_crash_armed = False

    def save_transition(self, task: Task, entry: JournalEntry) -> None:
        mode = self.save_crashes.pop(entry.reason, None)
        if mode == "before":
            raise SimulatedCrash(entry.reason)
        if mode == "task_file_only":
            self.save_task(task)
            raise SimulatedCrash(entry.reason)
        super().save_transition(task, entry)
        if mode == "after":
            raise SimulatedCrash(entry.reason)

    def write_artifact(self, task_id: str, name: str, report_json: str) -> None:
        super().write_artifact(task_id, name, report_json)
        if self.is_artifact_crash_armed:
            self.is_artifact_crash_armed = False
            raise SimulatedCrash(name)


@dataclass
class CrashingProcessLog(ProcessLog):
    is_crash_armed: bool = False

    def spawn(self, argv: Sequence[str], _env: Mapping[str, str]) -> int:
        pid = super().spawn(argv, _env)
        if self.is_crash_armed:
            self.is_crash_armed = False
            raise SimulatedCrash("spawn")
        return pid


@dataclass
class CrashingCodeHost(FakeCodeHost):
    is_crash_armed: bool = False

    def create_draft_pr(self, *, base: str, head: str, title: str, body: str) -> PrRef:
        created = super().create_draft_pr(base=base, head=head, title=title, body=body)
        if self.is_crash_armed:
            self.is_crash_armed = False
            raise SimulatedCrash("create_draft_pr")
        return created


def crashing_rig(tmp_path: Path) -> tuple[Rig, CrashingIDE, CrashingStore]:
    rig = rig_for(tmp_path)
    ide = CrashingIDE()
    store = CrashingStore(rig.store.tasks_dir)
    rig.ide, rig.store = ide, store
    return rig, ide, store


def finish_command(rig: Rig, exit_code: int, output: str) -> None:
    run = rig.task().run
    assert run is not None
    rig.store.write_run_file(TASK_ID, run.run_dir, "verify.log", output)
    rig.store.write_run_file(TASK_ID, run.run_dir, "exit_code", f"{exit_code}\n")


def journal_reasons(rig: Rig) -> list[str]:
    return [entry.reason for entry in rig.store.read_journal(TASK_ID)]


def assert_quiet(rig: Rig) -> None:
    before = rig.snapshot()
    report = rig.tick()
    assert report.applied == []
    assert rig.snapshot() == before


def test_a_crash_after_the_intent_save_is_resent_once_by_the_next_tick(tmp_path: Path) -> None:
    rig, ide, store = crashing_rig(tmp_path)
    rig.seed("plan", artifacts={"spec": SPEC})
    store.save_crashes["dispatch"] = "after"

    with pytest.raises(SimulatedCrash):
        rig.tick()
    crashed = rig.task()
    rig.tick()

    task = rig.task()
    assert crashed.run is not None
    assert crashed.run.sent_at is None
    assert len(ide.sent) == 1
    assert task.run is not None
    assert task.run.sent_at is not None
    assert task.run.agent_run_id == "run-1"
    assert (task.attempt, task.stage_attempts) == (1, {})
    assert journal_reasons(rig) == ["seeded", "dispatch"]
    assert_quiet(rig)


def test_a_crash_after_start_thread_adopts_the_thread_through_find_thread(tmp_path: Path) -> None:
    rig, ide, _ = crashing_rig(tmp_path)
    rig.seed("discuss", has_thread=False)
    ide.crash_after.add("start_thread")

    with pytest.raises(SimulatedCrash):
        rig.tick()
    assert rig.task().thread_id is None
    rig.tick()

    task = rig.task()
    assert len(ide.started) == 1
    assert ide.sent == []
    assert task.thread_id == THREAD
    assert task.run is not None
    assert task.run.agent_run_id == "run-1"
    assert_quiet(rig)


def test_a_crash_after_send_adopts_the_run_by_baseline_and_sends_once(tmp_path: Path) -> None:
    rig, ide, _ = crashing_rig(tmp_path)
    rig.seed("plan", artifacts={"spec": SPEC})
    ide.crash_after.add("send")

    with pytest.raises(SimulatedCrash):
        rig.tick()
    rig.tick()

    task = rig.task()
    assert len(ide.sent) == 1
    assert task.run is not None
    assert (task.run.agent_run_id, task.run.sent_at is None) == ("run-1", False)
    assert_quiet(rig)


def test_an_unknown_outcome_after_the_send_was_recorded_is_adopted_not_resent(
    tmp_path: Path,
) -> None:
    rig, ide, _ = crashing_rig(tmp_path)
    rig.seed("plan", artifacts={"spec": SPEC})
    ide.unknown_send = "after"

    rig.tick()
    assert rig.task().run is not None
    rig.tick()

    task = rig.task()
    assert len(ide.sent) == 1
    assert task.run is not None
    assert task.run.agent_run_id == "run-1"
    assert task.stage_attempts == {}
    assert_quiet(rig)


def test_an_unknown_outcome_before_the_send_was_recorded_is_sent_exactly_once(
    tmp_path: Path,
) -> None:
    rig, ide, _ = crashing_rig(tmp_path)
    rig.seed("plan", artifacts={"spec": SPEC})
    ide.unknown_send = "before"

    rig.tick()
    assert ide.sent == []
    rig.tick()

    task = rig.task()
    assert len(ide.sent) == 1
    assert task.run is not None
    assert task.run.agent_run_id == "run-1"
    assert_quiet(rig)


def test_a_crash_after_the_artifact_write_is_replayed_to_the_same_result(tmp_path: Path) -> None:
    rig, _, store = crashing_rig(tmp_path)
    rig.seed("discuss", has_thread=False)
    rig.tick()
    rig.write_report(SPEC)
    rig.settle_thread()
    store.is_artifact_crash_armed = True

    with pytest.raises(SimulatedCrash):
        rig.tick()
    assert rig.task().status is Status.RUNNING
    rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (Status.WAITING, "discuss")
    assert rig.artifact("spec")["goal"] == SPEC["goal"]
    assert journal_reasons(rig).count(STAGE_DONE_OK) == 1
    assert_quiet(rig)


def test_a_crash_before_the_stage_done_save_applies_it_once_on_the_next_tick(
    tmp_path: Path,
) -> None:
    rig, _, store = crashing_rig(tmp_path)
    rig.seed("run_checks", artifacts={"spec": SPEC, "plan": PLAN})
    rig.tick()
    finish_command(rig, 2, "FAILED test_cap\n")
    store.save_crashes[STAGE_DONE_FAIL] = "before"

    with pytest.raises(SimulatedCrash):
        rig.tick()
    assert rig.task().stage_attempts == {}
    rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (Status.QUEUED, "implement")
    assert task.stage_attempts == {"run_checks": 1}
    assert journal_reasons(rig).count(STAGE_DONE_FAIL) == 1
    assert "FAILED test_cap" in rig.read("feedback/implement.md")
    assert_quiet(rig)


def test_a_crash_inside_the_stage_done_save_counts_the_failure_once(tmp_path: Path) -> None:
    rig, _, store = crashing_rig(tmp_path)
    rig.seed("run_checks", artifacts={"spec": SPEC, "plan": PLAN})
    rig.tick()
    finish_command(rig, 2, "FAILED test_cap\n")
    store.save_crashes[STAGE_DONE_FAIL] = "task_file_only"

    with pytest.raises(SimulatedCrash):
        rig.tick()
    rig.tick()
    rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (Status.QUEUED, "implement")
    assert task.stage_attempts == {"run_checks": 1}
    assert len(rig.processes.spawned) == 1
    assert_quiet(rig)


def test_a_crash_after_the_command_spawn_launches_the_process_once(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    processes = CrashingProcessLog(is_crash_armed=True)
    rig.processes = processes
    rig.seed("run_checks", artifacts={"spec": SPEC, "plan": PLAN})

    with pytest.raises(SimulatedCrash):
        rig.tick()
    assert rig.exists("runs/01-run_checks/pid")
    rig.tick()
    finish_command(rig, 0, "1348 passed\n")
    rig.tick()

    task = rig.task()
    assert len(processes.spawned) == 1
    assert (task.status, task.stage) == (Status.QUEUED, "ai_review")
    assert rig.artifact("verify_log")["exit_code"] == 0


def test_a_crash_after_the_pr_create_reuses_the_pr_and_opens_only_one(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    host = CrashingCodeHost(is_crash_armed=True)
    rig.code_host = host
    rig.seed("human_review", artifacts=REVIEW_ARTIFACTS)

    with pytest.raises(SimulatedCrash):
        rig.tick()
    assert rig.task().pr_url is None
    rig.tick()
    rig.tick()

    task = rig.task()
    assert len(host.created) == 1
    assert task.pr_url == "https://code.example/o/r/pull/1"
    assert (task.status, task.stage) == (Status.WAITING, "human_review")
    assert_quiet(rig)


def test_an_orphan_run_dir_from_a_crash_before_the_dispatch_save_is_not_counted_in_the_pr_body(
    tmp_path: Path,
) -> None:
    rig, _, store = crashing_rig(tmp_path)
    pipeline = default_pipeline()
    prompts = {**pipeline.prompts, "human_review": "Cost $cost over $attempts runs.\n"}
    rig.seed(
        "human_review",
        artifacts=REVIEW_ARTIFACTS,
        pipeline=pipeline.model_copy(update={"prompts": prompts}),
    )
    store.create_run_dir(TASK_ID, "implement")
    append_journal_line(rig.task_dir() / JOURNAL_FILE, dispatch(1, "implement", "implement:1"))
    store.save_crashes["dispatch"] = "before"

    with pytest.raises(SimulatedCrash):
        rig.tick()
    assert rig.task().run is None
    assert rig.exists("runs/02-human_review/prompt.md")
    rig.tick()

    assert "over 1 runs" in rig.code_host.created[0].body
    assert "over 1 runs" in rig.read("review.md")


def test_two_clean_ticks_in_a_row_with_a_busy_thread_change_no_file(tmp_path: Path) -> None:
    rig, _, _ = crashing_rig(tmp_path)
    rig.seed("discuss", has_thread=False)
    rig.tick()

    assert_quiet(rig)
    assert_quiet(rig)
