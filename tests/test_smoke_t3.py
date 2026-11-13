import os
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from pydantic import BaseModel, ConfigDict, Field

from code_factory.clients.git import GitClient
from code_factory.clients.t3 import T3Client
from code_factory.models import AgentChoice, ThreadSpec, ThreadState, ThreadStatus
from code_factory.process import ProcessError, ProcessResult, run, secret_values

pytestmark = pytest.mark.smoke

DOCKER_EXEC = ("docker", "exec", "-i", "factory")
CLEAN_ENV = ("env", "-i")
SMOKE_ROOT = "/tmp/cf-smoke-"
CALL_TIMEOUT_SECONDS = 120.0
POLL_SECONDS = 2.0
LIFECYCLE_LIMIT_SECONDS = 300.0
TAKEN_BRANCH_LIMIT_SECONDS = 120.0
SMOKE_TASK_ID = "T-9999"
AGENT_PROMPT = "Reply with the single word ok. Do not run any tools."
GIT_IDENTITY = ("-c", "user.name=cf-smoke", "-c", "user.email=cf-smoke@invalid")


class _Started(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    thread_id: str = Field(alias="threadId")


@dataclass(frozen=True)
class Layout:
    suffix: str
    root: Path
    checkout: Path


@dataclass(frozen=True)
class Settled:
    state: ThreadState
    branch_set_after_seconds: float | None


def host_env() -> dict[str, str]:
    return {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}


def container_value(name: str) -> str:
    result = run(
        (*DOCKER_EXEC, "printenv", name), cwd=None, env=host_env(), timeout=CALL_TIMEOUT_SECONDS
    )
    assert result.returncode == 0, f"cannot read {name} in the factory container"
    return result.stdout.strip()


def prefix(tool: str) -> tuple[str, ...]:
    return (
        *DOCKER_EXEC,
        *CLEAN_ENV,
        f"PATH={container_value('PATH')}",
        f"HOME={container_value('HOME')}",
        tool,
    )


def t3_client() -> T3Client:
    return T3Client(
        prefix("t3"),
        env=host_env(),
        timeout_seconds=CALL_TIMEOUT_SECONDS,
        secrets=secret_values(os.environ),
    )


def git_client() -> GitClient:
    return GitClient(prefix("git"), env=host_env(), timeout_seconds=CALL_TIMEOUT_SECONDS)


def agent() -> AgentChoice:
    return AgentChoice(
        provider=os.environ.get("CF_SMOKE_PROVIDER", "claudeAgent"),
        model=os.environ.get("CF_SMOKE_MODEL", "claude-sonnet-5-5"),
    )


def in_container(*argv: str) -> ProcessResult:
    return run((*DOCKER_EXEC, *argv), cwd=None, env=host_env(), timeout=CALL_TIMEOUT_SECONDS)


def make_layout() -> Layout:
    suffix = uuid.uuid4().hex[:8]
    root = Path(f"{SMOKE_ROOT}{suffix}")
    origin = root / "origin.git"
    checkout = root / "repo"
    script = "; ".join(
        (
            "set -e",
            f"mkdir -p {root}",
            f"git init -q --bare --initial-branch=main {origin}",
            f"git init -q --initial-branch=main {checkout}",
            f"git -C {checkout} remote add origin {origin}",
            f"git -C {checkout} {' '.join(GIT_IDENTITY)} commit -q --allow-empty -m init",
            f"git -C {checkout} push -q -u origin main",
        )
    )
    created = in_container("sh", "-c", script)
    assert created.returncode == 0, f"cannot build the throwaway repo: {created.stderr.strip()}"
    return Layout(suffix=suffix, root=root, checkout=checkout)


def tear_down(layout: Layout) -> None:
    try:
        removed = run(
            (*prefix("t3"), "project", "remove", str(layout.checkout), "--force"),
            cwd=None,
            env=host_env(),
            timeout=CALL_TIMEOUT_SECONDS,
        )
        if removed.returncode != 0:
            print(f"SMOKE CLEANUP t3 project remove failed: {removed.stderr.strip()}")
        deleted = in_container("rm", "-rf", str(layout.root))
        if deleted.returncode != 0:
            print(f"SMOKE CLEANUP rm failed: {deleted.stderr.strip()}")
    except (ProcessError, AssertionError) as error:
        print(f"SMOKE CLEANUP failed, remove {layout.root} by hand: {error}")


def settle(
    t3: T3Client,
    thread_id: str,
    *,
    is_settled: Callable[[ThreadState], bool],
    limit_seconds: float,
) -> Settled:
    started = time.monotonic()
    branch_seen: float | None = None
    while True:
        state = t3.show(thread_id)
        elapsed = time.monotonic() - started
        if branch_seen is None and state.branch is not None:
            branch_seen = elapsed
        if is_settled(state):
            return Settled(state=state, branch_set_after_seconds=branch_seen)
        if elapsed > limit_seconds:
            pytest.fail(f"thread {thread_id} still {state.status} after {limit_seconds}s")
        time.sleep(POLL_SECONDS)


def run_has_ended(state: ThreadState) -> bool:
    if state.status is ThreadStatus.BUSY:
        return False
    return state.branch is not None or state.status is not ThreadStatus.IDLE


def is_not_busy(state: ThreadState) -> bool:
    return state.status is not ThreadStatus.BUSY


def test_thread_lifecycle_in_container() -> None:
    layout = make_layout()
    try:
        t3 = t3_client()
        branch = f"cf/smoke-{layout.suffix}"
        t3.ensure_project(layout.checkout)
        t3.ensure_project(layout.checkout)
        assert t3.find_thread(layout.checkout, branch, SMOKE_TASK_ID) is None

        spec = ThreadSpec("9999 smoke", "main", branch, SMOKE_TASK_ID, agent())
        start = t3.start_thread(layout.checkout, AGENT_PROMPT, spec)
        found_by_title = t3.find_thread(layout.checkout, branch, SMOKE_TASK_ID) == start.thread_id

        settled = settle(
            t3, start.thread_id, is_settled=run_has_ended, limit_seconds=LIFECYCLE_LIMIT_SECONDS
        )
        state = settled.state
        print(
            f"SMOKE PROBE branch_null_seconds={settled.branch_set_after_seconds} "
            f"found_by_title={found_by_title}"
        )
        assert state.status is ThreadStatus.IDLE
        assert state.branch == branch
        assert state.worktree_path is not None
        assert state.last_message
        assert state.link
        if start.run_id is not None:
            assert state.latest_run_id == start.run_id
        assert t3.find_thread(layout.checkout, branch, SMOKE_TASK_ID) == start.thread_id

        git_client().clean_up(layout.checkout, state.worktree_path, branch)
        after = t3.show(start.thread_id)
        print(
            f"SMOKE PROBE show_after_cleanup status={after.status} "
            f"branch={after.branch} worktree={after.worktree_path}"
        )
    finally:
        tear_down(layout)


def test_start_on_taken_branch_fails_inside_t3() -> None:
    layout = make_layout()
    try:
        branch = f"cf/smoke-taken-{layout.suffix}"
        t3 = t3_client()
        t3.ensure_project(layout.checkout)
        made = in_container("git", "-C", str(layout.checkout), "branch", branch)
        assert made.returncode == 0, f"cannot create the taken branch: {made.stderr.strip()}"

        chosen = agent()
        started = run(
            (
                *prefix("t3"),
                "thread",
                "start",
                str(layout.checkout),
                "-",
                f"--title={branch} probe",
                "--worktree=main",
                f"--branch={branch}",
                f"--provider={chosen.provider}",
                f"--model={chosen.model}",
                "--json",
            ),
            cwd=None,
            env=host_env(),
            timeout=CALL_TIMEOUT_SECONDS,
            stdin_text="hi",
        )
        assert started.returncode == 0, f"t3 refused the start itself: {started.stderr.strip()}"
        thread_id = _Started.model_validate_json(started.stdout).thread_id

        settled = settle(
            t3, thread_id, is_settled=is_not_busy, limit_seconds=TAKEN_BRANCH_LIMIT_SECONDS
        )
        print(
            f"SMOKE PROBE taken_branch status={settled.state.status} branch={settled.state.branch}"
        )
        assert settled.state.status is ThreadStatus.FAILED
    finally:
        tear_down(layout)


def test_ping_reaches_the_container_server() -> None:
    layout = make_layout()
    try:
        t3 = t3_client()
        t3.ensure_project(layout.checkout)

        t3.ping(layout.checkout)
    finally:
        tear_down(layout)
