import json
import os
import re
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from code_factory.models import AgentChoice, FactoryConfig, ModelPrice, T3Config, VerifierConfig
from code_factory.process import ProcessResult, run
from code_factory.status import Status
from code_factory.task_store import dump_yaml

pytestmark = pytest.mark.smoke

DOCKER_EXEC = ("docker", "exec", "-i", "factory")
CLEAN_ENV = ("env", "-i")
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRATCH_ROOT = "/tmp/cf-smoke-"
TASKS_ROOT = "/factory/tasks/cf-smoke-"
REPOS_ROOT = "/factory/repos/cf-smoke-"

TICK_INTERVAL_SECONDS = 20.0
PIPELINE_LIMIT_SECONDS = 3600.0
DEFAULT_MERGE_WAIT_MINUTES = 30.0
CALL_TIMEOUT_SECONDS = 120.0
BUILD_TIMEOUT_SECONDS = 300.0
INSTALL_TIMEOUT_SECONDS = 600.0
TICK_TIMEOUT_SECONDS = 900.0
STALL_TIMEOUT_MINUTES = 20

TASK_TITLE = "Add HELLO.md"
TASK_BRIEF = (
    "Create HELLO.md at the repository root containing the single line: "
    "hello from code-factory. Change nothing else.\n"
)
E2E_TASK_TITLE = "Add HELLO.md with an e2e check"
E2E_TEST_PATH = "e2e/check_hello.sh"
E2E_COMMAND = f"sh {E2E_TEST_PATH}"
E2E_TASK_BRIEF = (
    "Create HELLO.md at the repository root containing the single line: "
    "hello from code-factory. Also add the shell script "
    f"{E2E_TEST_PATH}: it exits 0 only when HELLO.md exists and contains exactly "
    "that line, and exits 1 otherwise. It is this task's e2e test: list it in the "
    "spec's e2e_tests. Change nothing else.\n"
)
VERIFY_COMMAND = "test -f HELLO.md"
BASE_REF = "main"
GATE_ARTIFACTS = {"discuss": "spec", "plan": "plan"}
REVIEW_STAGE = "human_review"
VERIFY_REVIEW_STAGE = "ai_review"
PLANNING_FILES = (".planning/ROADMAP.md", ".planning/STATE.md")
ROADMAP_HEAD_LINES = 30
TASK_ID_PATTERN = re.compile(r"T-\d{4,}")

TRANSCRIPT_TOTALS_SCRIPT = """
import json
import pathlib
import sys
from datetime import datetime

since = datetime.fromisoformat(sys.argv[1])
by_message_id = {}
for path in pathlib.Path.home().joinpath(".claude", "projects").rglob("*.jsonl"):
    for text in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            line = json.loads(text)
        except json.JSONDecodeError:
            continue
        if not isinstance(line, dict) or line.get("type") != "assistant":
            continue
        message = line.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("usage"), dict):
            continue
        if datetime.fromisoformat(line["timestamp"]) < since:
            continue
        by_message_id[message["id"]] = message
totals = {}
for message in by_message_id.values():
    usage = message["usage"]
    row = totals.setdefault(
        message["model"],
        {"model": message["model"], "input": 0, "output": 0, "cache_write": 0, "cache_read": 0},
    )
    row["input"] += usage.get("input_tokens", 0)
    row["output"] += usage.get("output_tokens", 0)
    row["cache_write"] += usage.get("cache_creation_input_tokens", 0)
    row["cache_read"] += usage.get("cache_read_input_tokens", 0)
print(json.dumps(list(totals.values())))
"""


class _View(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class StatusTask(_View):
    id: str
    slug: str
    stage: str | None
    status: Status
    waiting_gate_kind: str | None
    pr_url: str | None
    last_error: str | None
    cost_usd: float


class StatusReport(_View):
    tasks: list[StatusTask]


class SessionRecord(_View):
    thread_id: str


class LeaseRecord(_View):
    agent_run_id: str | None = None
    session: SessionRecord | None = None


class TaskRecord(_View):
    branch: str | None = None
    worktree: Path | None = None
    thread_id: str | None = None
    run: LeaseRecord | None = None


class ShowThread(_View):
    latest_run_id: str | None = Field(default=None, alias="latestRunId")
    active_run_id: str | None = Field(default=None, alias="activeRunId")


class ShowReply(_View):
    thread: ShowThread


class SpecView(_View):
    e2e_tests: list[str] = Field(default_factory=list)
    e2e_waiver: str | None = None


class E2eLogView(_View):
    outcome: str
    exit_code: int
    output_tail: str


class ModelTotals(_View):
    model: str
    input: int
    output: int
    cache_write: int
    cache_read: int


class Move(StrEnum):
    TICK = "tick"
    APPROVE = "approve"
    AT_REVIEW = "at_review"
    DONE = "done"
    HALT = "halt"


@dataclass(frozen=True)
class SmokeSettings:
    target_repo: str
    verifier: AgentChoice
    implementer: AgentChoice | None
    prices: dict[str, ModelPrice]
    merge_wait_seconds: float


@dataclass(frozen=True)
class Layout:
    scratch: str
    tasks_dir: str
    checkout: str


@dataclass(frozen=True)
class Container:
    path: str
    home: str

    def run(
        self,
        *argv: str,
        timeout: float = CALL_TIMEOUT_SECONDS,
        stdin_text: str | None = None,
    ) -> ProcessResult:
        command = (*DOCKER_EXEC, *CLEAN_ENV, f"PATH={self.path}", f"HOME={self.home}", *argv)
        return run(command, cwd=None, env=host_env(), timeout=timeout, stdin_text=stdin_text)

    def must(
        self,
        *argv: str,
        timeout: float = CALL_TIMEOUT_SECONDS,
        stdin_text: str | None = None,
    ) -> str:
        result = self.run(*argv, timeout=timeout, stdin_text=stdin_text)
        assert result.returncode == 0, (
            f"{' '.join(argv[:3])} failed ({result.returncode}): {result.stderr.strip()}"
        )
        return result.stdout


def host_env() -> dict[str, str]:
    return {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}


def container_value(name: str) -> str:
    result = run(
        (*DOCKER_EXEC, "printenv", name), cwd=None, env=host_env(), timeout=CALL_TIMEOUT_SECONDS
    )
    assert result.returncode == 0, f"cannot read {name} in the factory container"
    return result.stdout.strip()


def parse_agent(name: str, text: str) -> AgentChoice:
    provider, separator, model = text.partition(":")
    if not (separator and provider and model):
        pytest.fail(f"{name} must look like provider:model, got {text!r}")
    return AgentChoice(provider=provider, model=model)


def smoke_settings() -> SmokeSettings:
    target_repo = os.environ.get("CF_SMOKE_TARGET_REPO", "")
    if not target_repo:
        pytest.skip("CF_SMOKE_TARGET_REPO not set")
    verifier_text = os.environ.get("CF_SMOKE_VERIFIER", "")
    prices_text = os.environ.get("CF_SMOKE_PRICES", "")
    if not verifier_text or not prices_text:
        pytest.fail("CF_SMOKE_VERIFIER and CF_SMOKE_PRICES are required (03-12 option A)")
    verifier = parse_agent("CF_SMOKE_VERIFIER", verifier_text)
    implementer_text = os.environ.get("CF_SMOKE_IMPLEMENTER", "")
    implementer = (
        parse_agent("CF_SMOKE_IMPLEMENTER", implementer_text) if implementer_text else None
    )
    try:
        prices = TypeAdapter(dict[str, ModelPrice]).validate_json(prices_text)
    except ValidationError as error:
        pytest.fail(f"CF_SMOKE_PRICES is not a JSON object of model prices: {error}")
    for chosen in (verifier, implementer):
        if chosen is not None and chosen.model not in prices:
            pytest.fail(f"CF_SMOKE_PRICES has no entry for {chosen.model}")
    wait_minutes = float(os.environ.get("CF_SMOKE_MERGE_WAIT_MINUTES", DEFAULT_MERGE_WAIT_MINUTES))
    return SmokeSettings(target_repo, verifier, implementer, prices, wait_minutes * 60)


def next_move(task: StatusTask) -> Move:
    match task.status:
        case Status.DONE:
            return Move.DONE
        case Status.FAILED | Status.BLOCKED | Status.HELD | Status.CANCELLED:
            return Move.HALT
        case Status.WAITING if task.stage in GATE_ARTIFACTS:
            return Move.APPROVE
        case Status.WAITING if task.stage == REVIEW_STAGE and task.pr_url is not None:
            return Move.AT_REVIEW
        case _:
            return Move.TICK


def one_line(text: str) -> str:
    return " | ".join(part for part in text.strip().splitlines()) or "none"


def find_values(node: object, key: str) -> list[str]:
    found: list[str] = []
    if isinstance(node, dict):
        for name, value in node.items():
            if name == key and isinstance(value, str):
                found.append(value)
            found.extend(find_values(value, key))
    elif isinstance(node, list):
        for item in node:
            found.extend(find_values(item, key))
    return found


def build_wheel(out_dir: Path) -> Path:
    result = run(
        ("uv", "build", "--wheel", "--out-dir", str(out_dir)),
        cwd=PROJECT_ROOT,
        env=host_env(),
        timeout=BUILD_TIMEOUT_SECONDS,
    )
    assert result.returncode == 0, f"uv build failed: {result.stderr.strip()}"
    wheels = sorted(out_dir.glob("*.whl"))
    assert len(wheels) == 1, f"expected one wheel in {out_dir}, found {wheels}"
    return wheels[0]


def install_build(box: Container, layout: Layout, wheel: Path) -> None:
    box.must("mkdir", "-p", layout.scratch)
    target = f"{layout.scratch}/{wheel.name}"
    copied = run(
        ("docker", "cp", str(wheel), f"factory:{target}"),
        cwd=None,
        env=host_env(),
        timeout=CALL_TIMEOUT_SECONDS,
    )
    assert copied.returncode == 0, f"docker cp failed: {copied.stderr.strip()}"
    box.must("uv", "tool", "install", "--force", target, timeout=INSTALL_TIMEOUT_SECONDS)
    installed = box.must("sh", "-c", "command -v code-factory")
    print(f"probe: installed_code_factory={one_line(installed)}")


def cf(box: Container, layout: Layout, *args: str, timeout: float = CALL_TIMEOUT_SECONDS) -> str:
    return box.must("code-factory", "--tasks-dir", layout.tasks_dir, *args, timeout=timeout)


def prepare_target(
    box: Container,
    layout: Layout,
    settings: SmokeSettings,
    e2e_command: str | None = None,
) -> None:
    box.must("git", "clone", "--quiet", settings.target_repo, layout.checkout)
    cf(box, layout, "init", "--target", settings.target_repo, "--checkout", layout.checkout)
    config_path = f"{layout.tasks_dir}/factory.yaml"
    written = FactoryConfig.model_validate(yaml.safe_load(box.must("cat", config_path)))
    gsd_version = box.must("cat", f"{box.home}/.claude/gsd-core/VERSION").strip()
    implementer = settings.implementer
    config = written.model_copy(
        update={
            "target": written.target.model_copy(
                update={
                    "base_ref": BASE_REF,
                    "verify_command": VERIFY_COMMAND,
                    "e2e_command": e2e_command,
                }
            ),
            "t3": None
            if implementer is None
            else T3Config(provider=implementer.provider, model=implementer.model),
            "verifier": VerifierConfig(
                provider=settings.verifier.provider, model=settings.verifier.model
            ),
            "prices": settings.prices,
            "stall_timeout_minutes": STALL_TIMEOUT_MINUTES,
            "gsd_version": gsd_version,
        }
    )
    box.must("tee", config_path, stdin_text=dump_yaml(config))


def add_task(
    box: Container, layout: Layout, title: str = TASK_TITLE, brief: str = TASK_BRIEF
) -> str:
    brief_path = f"{layout.scratch}/brief.md"
    box.must("tee", brief_path, stdin_text=brief)
    added = cf(box, layout, "add", title, "--brief", brief_path)
    task_id = added.split()[0]
    assert TASK_ID_PATTERN.fullmatch(task_id), f"unexpected add output: {added!r}"
    return task_id


def read_task(box: Container, layout: Layout, task_id: str) -> StatusTask:
    report = StatusReport.model_validate_json(cf(box, layout, "status", "--json", task_id))
    assert len(report.tasks) == 1, f"status did not return exactly {task_id}"
    return report.tasks[0]


def task_dir(layout: Layout, task: StatusTask) -> str:
    return f"{layout.tasks_dir}/{task.id}-{task.slug}"


def read_record(box: Container, layout: Layout, task: StatusTask) -> TaskRecord:
    text = box.must("cat", f"{task_dir(layout, task)}/task.yaml")
    return TaskRecord.model_validate(yaml.safe_load(text))


def tick(box: Container, layout: Layout) -> None:
    print(f"tick: {one_line(cf(box, layout, 'tick', timeout=TICK_TIMEOUT_SECONDS))}")


def halt(box: Container, layout: Layout, task: StatusTask) -> None:
    questions = box.run("cat", f"{task_dir(layout, task)}/questions.md")
    detail = questions.stdout.strip() if questions.returncode == 0 else "no questions.md"
    pytest.fail(
        f"{task.id} is {task.status} at {task.stage}: last_error={task.last_error!r}; "
        f"questions: {detail}"
    )


def show_gate(box: Container, layout: Layout, task: StatusTask) -> None:
    assert task.stage is not None
    artifact = GATE_ARTIFACTS[task.stage]
    print(f"artifact {artifact}:\n{cf_cat(box, layout, task, f'artifacts/{artifact}.json')}")
    probe_gsd_files(box, layout, task, task.stage)


def cf_cat(box: Container, layout: Layout, task: StatusTask, relative: str) -> str:
    return box.must("cat", f"{task_dir(layout, task)}/{relative}").rstrip()


def probe_gsd_files(box: Container, layout: Layout, task: StatusTask, stage: str) -> None:
    worktree = read_record(box, layout, task).worktree
    if worktree is None:
        print(f"probe: worktree_after_{stage}=none")
        return
    planning = box.run("ls", "-A", f"{worktree}/.planning")
    status = box.run("git", "-C", str(worktree), "status", "--short")
    roadmap = box.run("head", "-n", str(ROADMAP_HEAD_LINES), f"{worktree}/.planning/ROADMAP.md")
    listing = planning.stdout if planning.returncode == 0 else "no .planning"
    print(f"probe: planning_dir_after_{stage}={one_line(listing)}")
    print(f"probe: worktree_status_after_{stage}={one_line(status.stdout)}")
    print(f"probe: roadmap_head_after_{stage}={one_line(roadmap.stdout)}")


def sample_run_ids(
    box: Container,
    layout: Layout,
    task: StatusTask,
    settings: SmokeSettings,
    seen: set[str],
) -> None:
    record = read_record(box, layout, task)
    lease = record.run
    if lease is None or lease.agent_run_id is None:
        return
    thread_id = lease.session.thread_id if lease.session else record.thread_id
    key = f"{task.stage}:{lease.agent_run_id}"
    if thread_id is None or key in seen:
        return
    seen.add(key)
    raw = box.must("t3", "thread", "show", thread_id, "--json", "--messages=1")
    thread = ShowReply.model_validate_json(raw).thread
    print(
        f"probe: run_id_shape stage={task.stage} send={lease.agent_run_id} "
        f"show_latest={thread.latest_run_id} show_active={thread.active_run_id}"
    )
    if task.stage == VERIFY_REVIEW_STAGE:
        models = find_values(json.loads(raw), "model")
        print(
            f"probe: verifier_thread_model={models or 'absent_in_show_json'} "
            f"expected={settings.verifier.model}"
        )


def approve_or_wait(
    box: Container,
    layout: Layout,
    task: StatusTask,
    settings: SmokeSettings,
    seen: set[str],
) -> None:
    match next_move(task):
        case Move.APPROVE:
            show_gate(box, layout, task)
            print(f"approve: {one_line(cf(box, layout, 'approve', task.id))}")
        case Move.HALT:
            halt(box, layout, task)
        case _:
            sample_run_ids(box, layout, task, settings, seen)
            time.sleep(TICK_INTERVAL_SECONDS)


def drive_to_review(
    box: Container, layout: Layout, task_id: str, settings: SmokeSettings
) -> StatusTask:
    seen: set[str] = set()
    deadline = time.monotonic() + PIPELINE_LIMIT_SECONDS
    while time.monotonic() < deadline:
        tick(box, layout)
        task = read_task(box, layout, task_id)
        print(f"state: {task.id} {task.stage} {task.status}")
        if next_move(task) is Move.AT_REVIEW:
            return task
        if next_move(task) is Move.DONE:
            pytest.fail(f"{task.id} finished without stopping at the review gate")
        approve_or_wait(box, layout, task, settings, seen)
    pytest.fail(f"{task_id} did not reach the review gate within {PIPELINE_LIMIT_SECONDS}s")


def hand_summed_usd(box: Container, since: datetime, prices: dict[str, ModelPrice]) -> str:
    raw = box.must("python3", "-c", TRANSCRIPT_TOTALS_SCRIPT, since.isoformat())
    totals = TypeAdapter(list[ModelTotals]).validate_json(raw)
    parts: list[str] = []
    usd = 0.0
    for row in totals:
        price = prices.get(row.model)
        if price is None:
            parts.append(f"{row.model}=unpriced")
            continue
        cost = (
            row.input * price.input
            + row.output * price.output
            + row.cache_write * price.cache_write
            + row.cache_read * price.cache_read
        ) / 1_000_000
        usd += cost
        parts.append(f"{row.model}={cost:.4f}")
    return f"{usd:.4f} ({', '.join(parts) or 'no transcript usage'})"


def probe_review(
    box: Container,
    layout: Layout,
    task: StatusTask,
    settings: SmokeSettings,
    started: datetime,
) -> None:
    record = read_record(box, layout, task)
    branch = record.branch
    assert branch is not None, "the review task has no branch"
    print(f"probe: pr_url={task.pr_url}")
    print(f"review.md:\n{cf_cat(box, layout, task, 'review.md')}")
    print(f"probe: cost_usd={task.cost_usd}")
    print(f"probe: hand_summed_usd={hand_summed_usd(box, started, settings.prices)}")
    git = ("git", "-C", layout.checkout)
    commits = box.must(*git, "log", "--oneline", f"{BASE_REF}..{branch}")
    print(f"probe: task_commits={one_line(commits)}")
    print(f"diffstat:\n{box.must(*git, 'diff', '--stat', f'{BASE_REF}...{branch}').rstrip()}")
    changed = box.must(*git, "diff", "--name-only", f"{BASE_REF}...{branch}").split()
    touched = [name for name in changed if name in PLANNING_FILES]
    print(f"probe: files_changed={changed}")
    print(f"probe: roadmap_or_state_touched={touched or 'none'}")
    reports = box.must("find", f"{task_dir(layout, task)}/runs", "-name", "report.json")
    print(f"probe: reports_submitted_by_agents={one_line(reports)}")
    reachable = box.run("sh", "-c", "command -v code-factory")
    print(f"probe: code_factory_on_container_path={one_line(reachable.stdout) or 'MISSING'}")


def await_merge(box: Container, layout: Layout, task_id: str, settings: SmokeSettings) -> None:
    deadline = time.monotonic() + settings.merge_wait_seconds
    while time.monotonic() < deadline:
        tick(box, layout)
        task = read_task(box, layout, task_id)
        print(f"state: {task.id} {task.stage} {task.status}")
        match next_move(task):
            case Move.DONE:
                return
            case Move.HALT:
                halt(box, layout, task)
            case _:
                time.sleep(TICK_INTERVAL_SECONDS)
    pytest.fail(f"{task_id} not done {settings.merge_wait_seconds}s after the review gate")


def assert_task_git_state_gone(box: Container, layout: Layout, record: TaskRecord) -> None:
    assert record.worktree is not None
    assert record.branch is not None
    worktree_gone = box.run("test", "!", "-e", str(record.worktree)).returncode == 0
    branches = box.must("git", "-C", layout.checkout, "branch", "--list", record.branch)
    print(f"probe: worktree_gone={worktree_gone} local_branch_left={bool(branches.strip())}")
    assert worktree_gone, f"worktree {record.worktree} still exists after done"
    assert not branches.strip(), f"branch {record.branch} still exists after done"


def tear_down(box: Container, layout: Layout, *, is_clean: bool) -> None:
    box.run("rm", "-rf", layout.scratch)
    if not is_clean:
        print(f"SMOKE LEFT IN PLACE checkout={layout.checkout} tasks_dir={layout.tasks_dir}")
        return
    removed = box.run("t3", "project", "remove", layout.checkout, "--force")
    if removed.returncode != 0:
        print(f"SMOKE CLEANUP t3 project remove failed: {removed.stderr.strip()}")
    box.run("rm", "-rf", layout.checkout)


def new_layout() -> Layout:
    suffix = uuid.uuid4().hex[:8]
    return Layout(
        scratch=f"{SCRATCH_ROOT}{suffix}",
        tasks_dir=f"{TASKS_ROOT}{suffix}",
        checkout=f"{REPOS_ROOT}{suffix}",
    )


def assert_declared_e2e_suite_ran(box: Container, layout: Layout, task: StatusTask) -> None:
    spec = SpecView.model_validate_json(cf_cat(box, layout, task, "artifacts/spec.json"))
    log = E2eLogView.model_validate_json(cf_cat(box, layout, task, "artifacts/e2e_log.json"))
    print(f"probe: e2e_tests={spec.e2e_tests} e2e_waiver={spec.e2e_waiver!r}")
    print(
        f"probe: e2e_log outcome={log.outcome} exit_code={log.exit_code} tail={log.output_tail!r}"
    )
    assert E2E_TEST_PATH in spec.e2e_tests, f"spec did not declare {E2E_TEST_PATH}"
    assert not spec.e2e_waiver, "spec waived the e2e test the brief asked for"
    assert log.outcome == "ok", f"e2e stage outcome is {log.outcome}"
    assert log.exit_code == 0, f"the e2e suite exited {log.exit_code}"
    assert not log.output_tail.startswith("waived:"), "run_e2e recorded a waiver, not a run"
    branch = read_record(box, layout, task).branch
    assert branch is not None, "the review task has no branch"
    changed = box.must(
        "git", "-C", layout.checkout, "diff", "--name-only", f"{BASE_REF}...{branch}"
    )
    assert E2E_TEST_PATH in changed.split(), f"{E2E_TEST_PATH} is not in the task branch diff"


def test_conveyor_runs_the_declared_e2e_suite_before_review(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = smoke_settings()
    layout = new_layout()
    box = Container(path=container_value("PATH"), home=container_value("HOME"))
    is_clean = False
    try:
        install_build(box, layout, build_wheel(tmp_path))
        prepare_target(box, layout, settings, e2e_command=E2E_COMMAND)
        task_id = add_task(box, layout, E2E_TASK_TITLE, E2E_TASK_BRIEF)
        review_task = drive_to_review(box, layout, task_id, settings)
        assert_declared_e2e_suite_ran(box, layout, review_task)
        with capsys.disabled():
            print(f"\nclose this draft PR and delete its branch by hand: {review_task.pr_url}")
        is_clean = True
    finally:
        tear_down(box, layout, is_clean=is_clean)


def test_conveyor_takes_a_task_to_a_hand_merged_pr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = smoke_settings()
    started = datetime.now(UTC)
    layout = new_layout()
    box = Container(path=container_value("PATH"), home=container_value("HOME"))
    is_clean = False
    try:
        install_build(box, layout, build_wheel(tmp_path))
        prepare_target(box, layout, settings)
        task_id = add_task(box, layout)
        review_task = drive_to_review(box, layout, task_id, settings)
        probe_review(box, layout, review_task, settings, started)
        record = read_record(box, layout, review_task)
        with capsys.disabled():
            print(f"\nmerge this PR by hand: {review_task.pr_url}")
        await_merge(box, layout, task_id, settings)
        assert_task_git_state_gone(box, layout, record)
        final = read_task(box, layout, task_id)
        print(f"probe: final_status={final.status} final_cost_usd={final.cost_usd}")
        print(f"probe: tasks_dir_kept={layout.tasks_dir}")
        is_clean = True
    finally:
        tear_down(box, layout, is_clean=is_clean)
