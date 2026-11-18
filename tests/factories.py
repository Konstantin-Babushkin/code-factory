import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from fakes import (
    FakeAgentIDE,
    FakeCodeHost,
    FakeNotifier,
    FakeRunnerHistory,
    FakeSourceControl,
    FakeTickRunner,
    FakeUsageSource,
    claude_composite,
)

from code_factory import cli
from code_factory.alerts import NoNotifier
from code_factory.models import (
    FactoryConfig,
    JournalEntry,
    ManagerConfig,
    Pipeline,
    RunLease,
    StageSpec,
    TargetConfig,
    Task,
    TaskKind,
)
from code_factory.operations import Operations
from code_factory.pipeline import default_pipeline
from code_factory.ports import AgentIDE
from code_factory.status import FINISHED_STATUSES, PARKED_STATUSES, Status
from code_factory.task_store import DASHBOARD_FILE, DAY_SPEND_FILE, LAST_TICK_FILE, TaskStore
from code_factory.tick import Collaborators
from code_factory.watchdog import WatchdogCollaborators

FIXED_NOW = datetime(2026, 11, 6, 10, 0, tzinfo=UTC)
REPO_URL = "git@github.com:o/r.git"
CHECKOUT = Path("/factory/repos/r")


def make_task(
    status: Status = Status.QUEUED,
    *,
    stage: str = "discuss",
    task_id: str = "T-0001",
    slug: str = "sample-task",
    title: str = "Sample task",
    kind: TaskKind = TaskKind.FEATURE,
    priority: int = 2,
    created_at: datetime = FIXED_NOW,
    resume_status: Status | None = None,
    attempt: int = 0,
    stage_attempts: dict[str, int] | None = None,
    run: RunLease | None = None,
    last_error: str | None = None,
    source: str | None = None,
) -> Task:
    return Task(
        id=task_id,
        slug=slug,
        title=title,
        kind=kind,
        priority=priority,
        stage=None if status in FINISHED_STATUSES else stage,
        status=status,
        created_at=created_at,
        base_ref="main",
        resume_status=resume_status,
        attempt=attempt,
        stage_attempts=stage_attempts or {},
        run=run,
        last_error=last_error,
        source=source,
    )


def make_config(
    *,
    max_running: int = 3,
    wip_review_cap: int = 5,
    stage_caps: dict[str, int] | None = None,
    max_attempts_per_stage: int = 3,
    yolo: bool = False,
    manager: ManagerConfig | None = None,
) -> FactoryConfig:
    return FactoryConfig(
        target=TargetConfig(repo_url="git@github.com:o/r.git"),
        max_running=max_running,
        wip_review_cap=wip_review_cap,
        stage_caps=stage_caps or {},
        max_attempts_per_stage=max_attempts_per_stage,
        yolo=yolo,
        manager=manager,
    )


def resume_for(status: Status) -> Status | None:
    return Status.RUNNING if status in PARKED_STATUSES else None


def make_pipeline(*stages: StageSpec) -> Pipeline:
    return Pipeline(stages=list(stages), prompts={})


def init_store(root: Path) -> TaskStore:
    store = TaskStore(root)
    Operations(store, now=lambda: FIXED_NOW, ide=FakeAgentIDE()).init(REPO_URL, CHECKOUT)
    return store


def seed_task(
    store: TaskStore, task: Task, brief: str = "brief", pipeline: Pipeline | None = None
) -> None:
    entry = JournalEntry(
        at=FIXED_NOW,
        from_stage=None,
        from_status=None,
        to_stage=task.stage,
        to_status=task.status,
        reason="seeded",
    )
    store.create_task(task, brief, entry, pipeline or default_pipeline())


def snapshot_store(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


# Rewritten by every tick from the clock; a view, so replay checks ignore it (L30).
TICK_VIEW_FILES = (LAST_TICK_FILE, DAY_SPEND_FILE, DASHBOARD_FILE)


def without_last_tick(files: dict[str, bytes]) -> dict[str, bytes]:
    return {name: body for name, body in files.items() if name not in TICK_VIEW_FILES}


def fake_collaborators(
    ide: FakeAgentIDE | None = None,
    usage: FakeUsageSource | None = None,
    gsd_version: Callable[[], str | None] = lambda: None,
) -> Collaborators:
    return Collaborators(
        ide=ide or FakeAgentIDE(),
        code_host_for=lambda _checkout: FakeCodeHost(),
        source_control=FakeSourceControl(),
        environ={"PATH": os.environ["PATH"], "HOME": str(Path.home())},
        usage=claude_composite(usage or FakeUsageSource()),
        gsd_version=gsd_version,
    )


PLENTY_OF_DISK_MB = 10**6


def watchdog_collaborators(
    notifier: FakeNotifier | None = None,
    run_tick: FakeTickRunner | None = None,
    ide: FakeAgentIDE | None = None,
    free_disk_mb: Callable[[Path], int] = lambda _path: PLENTY_OF_DISK_MB,
    runner_history: FakeRunnerHistory | None = None,
    runner_sha: Callable[[], str | None] = lambda: None,
    secrets: tuple[str, ...] = (),
) -> WatchdogCollaborators:
    channel = NoNotifier("alerts not configured") if notifier is None else notifier
    return WatchdogCollaborators(
        notifier_for=lambda _config: channel,
        run_tick=run_tick or FakeTickRunner(),
        ide=ide or FakeAgentIDE(),
        free_disk_mb=free_disk_mb,
        runner_history=runner_history or FakeRunnerHistory(),
        runner_sha=runner_sha,
        secrets=secrets,
    )


def set_config_block(store: TaskStore, **blocks: object) -> None:
    raw = yaml.safe_load(store.config_path.read_text(encoding="utf-8"))
    raw.update(blocks)
    store.config_path.write_text(yaml.safe_dump(raw), encoding="utf-8")


def run_cli(
    capsys: pytest.CaptureFixture[str],
    *argv: str,
    ide: AgentIDE | None = None,
    collaborators: Collaborators | None = None,
    watchdog: WatchdogCollaborators | None = None,
) -> tuple[int, str, str]:
    try:
        code = cli.main(
            list(argv),
            ide=FakeAgentIDE() if ide is None else ide,
            collaborators=collaborators or fake_collaborators(),
            watchdog=watchdog or watchdog_collaborators(),
        )
    except SystemExit as usage_exit:
        code = int(usage_exit.code or 0)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


SHAPED_GATE_NOTE = (
    "Result: the retry cap moves to factory.yaml\n"
    "Approach: read it at load\n"
    "Check: make verify\n"
    "Open: none\n"
    "File: spec.md"
)
