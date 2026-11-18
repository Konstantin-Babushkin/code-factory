import json
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import fakes
from factories import init_store, make_task, seed_task, snapshot_store, without_last_tick
from fakes import (
    CLAUDE_PROVIDER,
    FakeAgentIDE,
    FakeCodeHost,
    FakeSourceControl,
    FakeUsageSource,
    thread_state,
)

from code_factory.models import Pipeline, StageKind, Task, ThreadStatus
from code_factory.ports import UsageSource
from code_factory.stages.command import CommandExecutor
from code_factory.status import Status
from code_factory.task_store import TaskStore, dump_yaml, write_text_atomic
from code_factory.tick import Collaborators, Tick, TickReport
from code_factory.usage import CompositeUsage

TASK_ID = "T-0001"
BRANCH = "cf/T-0001-sample-task"
THREAD = "thread-1"
BRIEF_TEXT = "Make the retry cap configurable"
PID = 4242
TICKS = 777

SPEC: dict[str, object] = {
    "outcome": "ok",
    "goal": "retry cap lives in factory.yaml",
    "non_goals": [],
    "acceptance_checks": ["cap read from config"],
    "open_questions": [],
    "ambiguity": 0.1,
    "e2e_waiver": "no behavior change",
    "spec_file": "/tasks/T-0001/spec.md",
}
PLAN: dict[str, object] = {
    "outcome": "ok",
    "summary": "read the cap from config",
    "steps": ["edit config loader"],
    "plan_file": "/tasks/T-0001/plan.md",
}
IMPLEMENTATION: dict[str, object] = {
    "outcome": "ok",
    "summary": "cap is configurable",
    "files_touched": ["a.py"],
}
VERIFY_LOG: dict[str, object] = {"outcome": "ok", "exit_code": 0, "output_tail": "1348 passed"}
VERDICT: dict[str, object] = {
    "outcome": "ok",
    "goal_met": True,
    "checks_run": ["make verify"],
    "issues": [],
}
ACCEPTANCE_REPORT: dict[str, object] = {
    "outcome": "ok",
    "cases": ["1. cap | ran: make verify | expected: exit 0 | observed: ok | pass"],
    "all_passed": True,
}
E2E_LOG: dict[str, object] = {
    "outcome": "ok",
    "exit_code": 0,
    "output_tail": "waived: no behavior change",
}
FAILED_VERIFY_LOG: dict[str, object] = {
    "outcome": "fail",
    "exit_code": 2,
    "output_tail": "FAILED test_cap",
}
REVIEW_ARTIFACTS: dict[str, dict[str, object]] = {
    "spec": SPEC,
    "implementation": IMPLEMENTATION,
    "verify_log": VERIFY_LOG,
    "e2e_log": E2E_LOG,
    "verdict": VERDICT,
    "acceptance_report": ACCEPTANCE_REPORT,
}


@dataclass
class Clock:
    current: datetime

    def __call__(self) -> datetime:
        return self.current

    def advance(self, *, minutes: float = 0, seconds: float = 0) -> None:
        self.current += timedelta(minutes=minutes, seconds=seconds)


@dataclass
class ProcessLog:
    spawned: list[tuple[str, ...]] = field(default_factory=list)
    killed: list[int] = field(default_factory=list)

    def spawn(self, argv: Sequence[str], _env: Mapping[str, str]) -> int:
        self.spawned.append(tuple(argv))
        Path(argv[-1]).write_text(f"{PID} {TICKS}\n", encoding="utf-8")
        return PID

    def start_ticks(self, _pid: int) -> int | None:
        return TICKS

    def kill(self, pid: int) -> bool:
        self.killed.append(pid)
        return True


@dataclass
class Rig:
    store: TaskStore
    clock: Clock
    ide: FakeAgentIDE = field(default_factory=FakeAgentIDE)
    code_host: FakeCodeHost = field(default_factory=FakeCodeHost)
    source_control: FakeSourceControl = field(default_factory=FakeSourceControl)
    processes: ProcessLog = field(default_factory=ProcessLog)
    usage: FakeUsageSource = field(default_factory=FakeUsageSource)
    readers: dict[str, UsageSource] | None = None
    installed_gsd: str | None = None
    runner_sha: str | None = None
    environ: dict[str, str] = field(
        default_factory=lambda: {"PATH": "/usr/bin", "HOME": "/home/test"}
    )

    def make_tick(self) -> Tick:
        readers = self.readers if self.readers is not None else {CLAUDE_PROVIDER: self.usage}
        collaborators = Collaborators(
            ide=self.ide,
            code_host_for=lambda _checkout: self.code_host,
            source_control=self.source_control,
            environ=self.environ,
            usage=CompositeUsage(readers, default_provider=CLAUDE_PROVIDER),
            gsd_version=lambda: self.installed_gsd,
            runner_sha=self.runner_sha,
        )
        tick = Tick(self.store, collaborators, self.clock)
        tick.executors[StageKind.COMMAND] = CommandExecutor(
            source_control=self.source_control,
            environ=self.environ,
            spawn=self.processes.spawn,
            kill=self.processes.kill,
            start_ticks=self.processes.start_ticks,
        )
        return tick

    def tick(self) -> TickReport:
        return self.make_tick().run()

    def task(self, task_id: str = TASK_ID) -> Task:
        return self.store.load_task(task_id)

    def configure(self, **changes: object) -> None:
        config = self.store.load_config().model_copy(update=changes)
        write_text_atomic(self.store.config_path, dump_yaml(config))

    def snapshot(self) -> dict[str, bytes]:
        return without_last_tick(snapshot_store(self.store.tasks_dir))

    def seed(
        self,
        stage: str,
        *,
        status: Status = Status.QUEUED,
        artifacts: Mapping[str, Mapping[str, object]] | None = None,
        has_thread: bool = True,
        brief: str = BRIEF_TEXT,
        task_id: str = TASK_ID,
        pipeline: Pipeline | None = None,
        changes: Mapping[str, object] | None = None,
    ) -> Task:
        branch = f"cf/{task_id}-sample-task"
        facts: dict[str, object] = {}
        if has_thread:
            facts = {
                "thread_id": THREAD,
                "branch": branch,
                "worktree": fakes.FAKE_WORKTREES_ROOT / branch.replace("/", "-"),
            }
            self.idle_thread(branch)
        task = make_task(status, stage=stage, task_id=task_id).model_copy(
            update={**facts, **(changes or {})}
        )
        seed_task(self.store, task, brief=brief, pipeline=pipeline)
        for name, body in (artifacts or {}).items():
            self.store.write_artifact(task_id, name, json.dumps(body))
        return task

    def idle_thread(self, branch: str = BRANCH) -> None:
        self.ide.threads[branch] = THREAD
        self.ide.latest_runs[THREAD] = "run-0"
        self.ide.states[THREAD] = deque(
            [thread_state(THREAD, ThreadStatus.IDLE, branch=branch, latest_run_id="run-0")]
        )

    def settle_thread(
        self, status: ThreadStatus = ThreadStatus.IDLE, message: str | None = None
    ) -> None:
        self.ide.finish(THREAD, status, message)

    def write_report(self, body: Mapping[str, object], task_id: str = TASK_ID) -> None:
        run = self.task(task_id).run
        assert run is not None
        self.store.write_run_file(task_id, run.run_dir, "report.json", json.dumps(body))

    def task_dir(self, task_id: str = TASK_ID) -> Path:
        return next(self.store.tasks_dir.glob(f"{task_id}-*"))

    def read(self, relative: str, task_id: str = TASK_ID) -> str:
        return (self.task_dir(task_id) / relative).read_text(encoding="utf-8")

    def exists(self, relative: str, task_id: str = TASK_ID) -> bool:
        return (self.task_dir(task_id) / relative).exists()

    def artifact(self, name: str, task_id: str = TASK_ID) -> dict[str, object]:
        loaded: dict[str, object] = json.loads(self.read(f"artifacts/{name}.json", task_id))
        return loaded


def rig_for(tmp_path: Path) -> Rig:
    return Rig(store=init_store(tmp_path / "tasks"), clock=Clock(fakes.FAKE_NOW))
