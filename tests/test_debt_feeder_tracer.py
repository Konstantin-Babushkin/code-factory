from pathlib import Path

import fakes
from factories import init_store, set_config_block
from fakes import FakeAgentIDE, FakeCodeHost, FakeUsageSource
from gitrepos import Repos, commit_file, make_repos, publish_base
from tick_harness import Clock

from code_factory.clients.git import GitClient
from code_factory.models import Task, TaskKind
from code_factory.status import Status
from code_factory.task_store import TaskStore
from code_factory.tick import Collaborators, Tick, TickReport
from code_factory.usage import CompositeUsage

ITEM_PATH = "docs/tech_debt/active/2026-11-01-retry-cap.md"
ITEM_TEXT = (
    "# Retry cap is hard-coded\n\nSeverity: must\nDate: 2026-11-01\n\n"
    "## Context\nThe cap lives in code.\n"
)


def origin_with_item(tmp_path: Path) -> Repos:
    repos = make_repos(tmp_path)
    (repos.checkout / "docs/tech_debt/active").mkdir(parents=True)
    commit_file(repos.checkout, repos.env, ITEM_PATH, ITEM_TEXT, "docs: file retry cap debt")
    publish_base(repos)
    return repos


def store_for(tmp_path: Path, repos: Repos, *, is_enabled: bool) -> TaskStore:
    store = init_store(tmp_path / "tasks")
    set_config_block(
        store,
        target={"repo_url": "git@github.com:o/r.git", "checkout": str(repos.checkout)},
        debt_feeder={"enabled": is_enabled},
    )
    return store


def tick_over_real_git(store: TaskStore, repos: Repos) -> Tick:
    usage = FakeUsageSource()
    collaborators = Collaborators(
        ide=FakeAgentIDE(),
        code_host_for=lambda _checkout: FakeCodeHost(),
        source_control=GitClient(("git",), env=repos.env, timeout_seconds=30),
        environ={"PATH": "/usr/bin", "HOME": "/home/test"},
        usage=CompositeUsage(
            {fakes.CLAUDE_PROVIDER: usage}, default_provider=fakes.CLAUDE_PROVIDER
        ),
        gsd_version=lambda: None,
    )
    return Tick(store, collaborators, Clock(fakes.FAKE_NOW))


def test_tracer_idle_tick_feeds_one_backlog_item_and_dispatches_it(tmp_path: Path) -> None:
    repos = origin_with_item(tmp_path)
    store = store_for(tmp_path, repos, is_enabled=True)

    report: TickReport = tick_over_real_git(store, repos).run()

    task: Task = store.load_task("T-0001")
    assert (task.kind, task.source, task.title) == (
        TaskKind.DEBT,
        ITEM_PATH,
        "Retry cap is hard-coded",
    )
    assert task.status is Status.RUNNING
    brief = store.read_brief("T-0001")
    assert ITEM_PATH in brief
    assert "The cap lives in code." in brief
    assert [decision.task_id for decision in report.decisions] == ["T-0001"]
    assert report.decisions[0].stage is not None


def test_tracer_second_tick_feeds_nothing_more(tmp_path: Path) -> None:
    repos = origin_with_item(tmp_path)
    store = store_for(tmp_path, repos, is_enabled=True)
    tick_over_real_git(store, repos).run()

    tick_over_real_git(store, repos).run()

    assert [task.id for task in store.load_tasks().tasks] == ["T-0001"]


def test_tracer_disabled_feeder_creates_nothing(tmp_path: Path) -> None:
    repos = origin_with_item(tmp_path)
    store = store_for(tmp_path, repos, is_enabled=False)

    tick_over_real_git(store, repos).run()

    assert store.load_tasks().tasks == []
