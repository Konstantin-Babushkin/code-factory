import logging
import os
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from factories import make_task
from fakes import FAKE_NOW, FakeSourceControl

from code_factory.e2e import E2eDeclaration
from code_factory.models import (
    FactoryConfig,
    Outcome,
    RunFacts,
    RunLease,
    StageKind,
    StageSpec,
    TargetConfig,
    Task,
)
from code_factory.process import ProcessStartError, spawn_detached
from code_factory.reports import VerifyLog
from code_factory.stages.command import (
    EXIT_FILE,
    LOG_FILE,
    PID_FILE,
    RETRY_MARKER,
    STARTED_FILE,
    CommandExecutor,
    spawn_with_env,
)
from code_factory.stages.registry import (
    Finished,
    PollResult,
    RunError,
    RunIntent,
    Running,
    StageContext,
    StageSetupError,
    Started,
)
from code_factory.status import Status

LOGGER_NAME = "code_factory.stages.command"
WAIT_SECONDS = 5.0
HOME = "/home/factory"
BASE_ENVIRON = {"PATH": os.environ["PATH"], "HOME": HOME, "LANG": "C.UTF-8"}
RECORDED_PID = 4242
RECORDED_TICKS = 777


class SimulatedCrashError(Exception):
    pass


def command_stage(run: str | None) -> StageSpec:
    return StageSpec(name="check", kind=StageKind.COMMAND, run=run)


def ctx_of(
    run_dir: Path,
    worktree: Path | None,
    *,
    run: str | None = "echo ok",
    verify_command: str = "make verify",
) -> StageContext:
    task: Task = make_task(Status.RUNNING, stage="check", task_id="T-0001")
    task = task.model_copy(update={"worktree": worktree})
    lease = RunLease(id="check:1", run_dir="01-check", sent_at=FAKE_NOW)
    config = FactoryConfig(
        target=TargetConfig(repo_url="git@github.com:o/r.git", verify_command=verify_command)
    )
    return StageContext(
        task=task,
        stage=command_stage(run),
        run=lease,
        run_dir=run_dir,
        message="",
        config=config,
        now=FAKE_NOW,
    )


def setup_dirs(tmp_path: Path) -> tuple[Path, Path]:
    worktree = tmp_path / "worktree"
    run_dir = tmp_path / "runs" / "01-check"
    worktree.mkdir()
    run_dir.mkdir(parents=True)
    return run_dir, worktree


def wait_for_result(executor: CommandExecutor, ctx: StageContext) -> PollResult:
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        result = executor.poll(ctx)
        if not isinstance(result, Running):
            return result
        time.sleep(0.05)
    pytest.fail("command did not finish in time")


def wait_until(condition: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return condition()


def finished_log(result: PollResult) -> VerifyLog:
    assert isinstance(result, Finished)
    assert isinstance(result.report, VerifyLog)
    return result.report


def run_to_end(
    tmp_path: Path,
    run: str | None,
    *,
    environ: Mapping[str, str] = BASE_ENVIRON,
    verify_command: str = "make verify",
) -> tuple[VerifyLog, Path, Path]:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = ctx_of(run_dir, worktree, run=run, verify_command=verify_command)
    executor = CommandExecutor(source_control=FakeSourceControl(), environ=environ)
    executor.start(ctx)
    return finished_log(wait_for_result(executor, ctx)), run_dir, worktree


def is_alive(pid: int) -> bool:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except FileNotFoundError:
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


def test_prepare_has_no_baseline(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)

    assert (
        CommandExecutor(source_control=FakeSourceControl(), environ=BASE_ENVIRON).prepare(
            ctx_of(run_dir, worktree)
        )
        == RunIntent()
    )


def test_a_passing_command_finishes_with_ok_evidence(tmp_path: Path) -> None:
    log, run_dir, _ = run_to_end(tmp_path, "echo ok")

    assert (log.outcome, log.exit_code, log.output_tail) == (Outcome.OK, 0, "ok\n")
    assert (run_dir / STARTED_FILE).is_file()
    assert re.fullmatch(r"\d+ \d+\n", (run_dir / PID_FILE).read_text(encoding="utf-8")) is not None


def test_a_stage_without_run_uses_the_target_verify_command(tmp_path: Path) -> None:
    log, _, _ = run_to_end(tmp_path, None, verify_command="echo from-config")

    assert "from-config" in log.output_tail


def test_a_failing_command_runs_twice_and_reports_the_second_exit_code(tmp_path: Path) -> None:
    log, run_dir, _ = run_to_end(tmp_path, "echo fail; exit 3")

    assert (log.outcome, log.exit_code) == (Outcome.FAIL, 3)
    assert log.output_tail == f"fail\n\n{RETRY_MARKER}\nfail\n"
    assert (run_dir / LOG_FILE).read_text(encoding="utf-8") == log.output_tail


def test_a_flaky_command_passes_on_the_built_in_retry(tmp_path: Path) -> None:
    flaky = "if [ -f counter ]; then exit 0; fi; touch counter; exit 1"

    log, _, _ = run_to_end(tmp_path, flaky)

    assert (log.outcome, log.exit_code) == (Outcome.OK, 0)


def test_the_command_reaches_sh_unchanged_and_runs_in_the_worktree(tmp_path: Path) -> None:
    command = 'printf \'%s\' "a b" > q.txt; echo "$HOME"'

    log, _, worktree = run_to_end(tmp_path, command)

    assert (worktree / "q.txt").read_text(encoding="utf-8") == "a b"
    assert log.output_tail == f"{HOME}\n"


def test_the_child_env_holds_only_path_home_and_lang(tmp_path: Path) -> None:
    environ = {**BASE_ENVIRON, "GH_TOKEN": "SECRET-1", "OTHER": "x"}

    log, _, _ = run_to_end(tmp_path, "env | sort", environ=environ)

    names = {line.split("=", 1)[0] for line in log.output_tail.splitlines()}
    assert {"PATH", "HOME", "LANG"} <= names
    assert "GH_TOKEN" not in names
    assert "OTHER" not in names
    assert "SECRET-1" not in log.output_tail


def test_container_secret_values_are_redacted_from_the_tail(tmp_path: Path) -> None:
    environ = {**BASE_ENVIRON, "GH_TOKEN": "SECRET-1"}

    log, _, _ = run_to_end(tmp_path, "echo SECRET-1", environ=environ)

    assert "SECRET-1" not in log.output_tail
    assert "***" in log.output_tail


def test_the_tail_keeps_only_the_last_4000_characters(tmp_path: Path) -> None:
    log, run_dir, _ = run_to_end(tmp_path, "yes x | head -c 9000; echo END")

    assert len(log.output_tail) == 4000
    assert log.output_tail.endswith("END\n")
    assert len((run_dir / LOG_FILE).read_text(encoding="utf-8")) > 4000


def test_start_twice_spawns_once(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    calls: list[Sequence[str]] = []

    def counting_spawn(argv: Sequence[str], env: Mapping[str, str]) -> int:
        calls.append(argv)
        return spawn_detached(argv, env=env)

    executor = CommandExecutor(
        source_control=FakeSourceControl(), environ=BASE_ENVIRON, spawn=counting_spawn
    )
    ctx = ctx_of(run_dir, worktree, run="echo once >> out.txt")

    first = executor.start(ctx)
    second = executor.start(ctx)

    assert len(calls) == 1
    assert first == second == Started(ctx.run, RunFacts())
    finished_log(wait_for_result(executor, ctx))
    assert (worktree / "out.txt").read_text(encoding="utf-8") == "once\n"


def test_start_with_only_an_exit_file_launches_nothing_and_poll_finishes(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    (run_dir / EXIT_FILE).write_text("0\n", encoding="utf-8")
    (run_dir / LOG_FILE).write_text("earlier output\n", encoding="utf-8")

    calls: list[Sequence[str]] = []

    def recording_spawn(argv: Sequence[str], env: Mapping[str, str]) -> int:
        calls.append(argv)
        return spawn_detached(argv, env=env)

    executor = CommandExecutor(
        source_control=FakeSourceControl(), environ=BASE_ENVIRON, spawn=recording_spawn
    )
    ctx = ctx_of(run_dir, worktree)

    executor.start(ctx)

    log = finished_log(executor.poll(ctx))
    assert calls == []
    assert (log.outcome, log.exit_code, log.output_tail) == (Outcome.OK, 0, "earlier output\n")


def test_a_failed_spawn_rolls_back_the_started_marker(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)

    def failing_spawn(argv: Sequence[str], env: Mapping[str, str]) -> int:
        return spawn_detached(("/nonexistent/sh", *argv[1:]), env=env)

    executor = CommandExecutor(
        source_control=FakeSourceControl(), environ=BASE_ENVIRON, spawn=failing_spawn
    )

    with pytest.raises(ProcessStartError):
        executor.start(ctx_of(run_dir, worktree))

    assert not (run_dir / STARTED_FILE).exists()


def test_poll_before_the_exit_reports_running_with_the_log_mtime(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = ctx_of(run_dir, worktree, run="echo begun; sleep 30")
    executor = CommandExecutor(source_control=FakeSourceControl(), environ=BASE_ENVIRON)
    executor.start(ctx)
    log_path = run_dir / LOG_FILE
    try:
        assert wait_until(lambda: log_path.is_file() and log_path.stat().st_size > 0)

        result = executor.poll(ctx)

        assert isinstance(result, Running)
        expected = datetime.fromtimestamp(log_path.stat().st_mtime, UTC)
        assert result.run.heartbeat_at == expected
        assert result.facts == RunFacts()
    finally:
        executor.cancel(ctx)


def test_poll_without_a_log_yet_uses_the_lease_send_time(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = ctx_of(run_dir, worktree)

    result = CommandExecutor(source_control=FakeSourceControl(), environ=BASE_ENVIRON).poll(ctx)

    assert isinstance(result, Running)
    assert result.run.heartbeat_at == ctx.run.sent_at


def test_cancel_kills_the_whole_process_group(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = ctx_of(run_dir, worktree, run="sleep 30 & echo $! > helper.pid; wait")
    executor = CommandExecutor(source_control=FakeSourceControl(), environ=BASE_ENVIRON)
    executor.start(ctx)
    helper_file = worktree / "helper.pid"
    assert wait_until(lambda: helper_file.is_file() and helper_file.stat().st_size > 0)
    helper = int(helper_file.read_text(encoding="utf-8"))
    wrapper = int((run_dir / PID_FILE).read_text(encoding="utf-8").split()[0])

    executor.cancel(ctx)

    assert wait_until(lambda: not is_alive(helper))
    assert wait_until(lambda: not is_alive(wrapper))


def test_cancel_without_a_pid_file_logs_and_does_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    run_dir, worktree = setup_dirs(tmp_path)

    killed: list[int] = []

    def recording_kill(pid: int) -> bool:
        killed.append(pid)
        return True

    executor = CommandExecutor(
        source_control=FakeSourceControl(), environ=BASE_ENVIRON, kill=recording_kill
    )

    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        executor.cancel(ctx_of(run_dir, worktree))

    assert [r.getMessage() for r in caplog.records if r.name == LOGGER_NAME] == ["no pid to signal"]
    assert killed == []


@pytest.mark.parametrize(
    ("pid_text", "has_exit_file", "live_ticks", "level", "message", "logged_pid"),
    [
        pytest.param(
            f"{RECORDED_PID} {RECORDED_TICKS}\n",
            True,
            RECORDED_TICKS,
            logging.INFO,
            "command already finished",
            None,
            id="finished",
        ),
        pytest.param(
            f"{RECORDED_PID}\n",
            False,
            RECORDED_TICKS,
            logging.WARNING,
            "no pid to signal",
            None,
            id="legacy",
        ),
        pytest.param(
            "abc def\n",
            False,
            RECORDED_TICKS,
            logging.WARNING,
            "no pid to signal",
            None,
            id="garbled",
        ),
        pytest.param(
            f"{RECORDED_PID} {RECORDED_TICKS}\n",
            False,
            RECORDED_TICKS + 1,
            logging.WARNING,
            "pid is no longer the command",
            RECORDED_PID,
            id="reused",
        ),
        pytest.param(
            f"{RECORDED_PID} {RECORDED_TICKS}\n",
            False,
            None,
            logging.WARNING,
            "pid is no longer the command",
            RECORDED_PID,
            id="gone",
        ),
    ],
)
def test_cancel_leaves_an_untrusted_pid_alone(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    pid_text: str,
    has_exit_file: bool,
    live_ticks: int | None,
    level: int,
    message: str,
    logged_pid: int | None,
) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    (run_dir / PID_FILE).write_text(pid_text, encoding="utf-8")
    if has_exit_file:
        (run_dir / EXIT_FILE).write_text("0\n", encoding="utf-8")
    killed: list[int] = []

    def recording_kill(pid: int) -> bool:
        killed.append(pid)
        return True

    def fake_start_ticks(_pid: int) -> int | None:
        return live_ticks

    executor = CommandExecutor(
        source_control=FakeSourceControl(),
        environ=BASE_ENVIRON,
        kill=recording_kill,
        start_ticks=fake_start_ticks,
    )

    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        executor.cancel(ctx_of(run_dir, worktree))

    records = [r for r in caplog.records if r.name == LOGGER_NAME]
    assert [(r.levelno, r.getMessage()) for r in records] == [(level, message)]
    assert records[0].__dict__.get("pid") == logged_pid
    assert killed == []


def test_cancel_signals_a_pid_whose_start_ticks_match(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    (run_dir / PID_FILE).write_text(f"{RECORDED_PID} {RECORDED_TICKS}\n", encoding="utf-8")
    killed: list[int] = []

    def recording_kill(pid: int) -> bool:
        killed.append(pid)
        return True

    def fake_start_ticks(_pid: int) -> int | None:
        return RECORDED_TICKS

    executor = CommandExecutor(
        source_control=FakeSourceControl(),
        environ=BASE_ENVIRON,
        kill=recording_kill,
        start_ticks=fake_start_ticks,
    )

    executor.cancel(ctx_of(run_dir, worktree))

    assert killed == [RECORDED_PID]


def test_a_crash_right_after_spawn_still_leaves_a_cancellable_pid_file(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = ctx_of(run_dir, worktree, run="sleep 30")
    pid_file = run_dir / PID_FILE

    def crashing_spawn(argv: Sequence[str], env: Mapping[str, str]) -> int:
        spawn_with_env(argv, env)
        raise SimulatedCrashError

    with pytest.raises(SimulatedCrashError):
        CommandExecutor(
            source_control=FakeSourceControl(), environ=BASE_ENVIRON, spawn=crashing_spawn
        ).start(ctx)

    assert wait_until(
        lambda: pid_file.is_file() and len(pid_file.read_text(encoding="utf-8").split()) == 2
    )
    wrapper = int(pid_file.read_text(encoding="utf-8").split()[0])

    CommandExecutor(source_control=FakeSourceControl(), environ=BASE_ENVIRON).cancel(ctx)

    assert wait_until(lambda: not is_alive(wrapper))


def test_start_without_a_worktree_is_a_setup_error(tmp_path: Path) -> None:
    run_dir, _ = setup_dirs(tmp_path)

    with pytest.raises(StageSetupError, match="no worktree yet"):
        CommandExecutor(source_control=FakeSourceControl(), environ=BASE_ENVIRON).start(
            ctx_of(run_dir, None)
        )


def test_prepare_without_a_worktree_is_a_setup_error(tmp_path: Path) -> None:
    run_dir, _ = setup_dirs(tmp_path)

    with pytest.raises(StageSetupError, match="no worktree yet"):
        CommandExecutor(source_control=FakeSourceControl(), environ=BASE_ENVIRON).prepare(
            ctx_of(run_dir, None)
        )


def test_workdir_is_the_task_worktree(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)

    assert (
        CommandExecutor(source_control=FakeSourceControl(), environ=BASE_ENVIRON).workdir(
            ctx_of(run_dir, worktree)
        )
        == worktree
    )


def test_garbage_in_the_exit_file_is_a_run_error(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    (run_dir / EXIT_FILE).write_text("not a number", encoding="utf-8")

    result = CommandExecutor(source_control=FakeSourceControl(), environ=BASE_ENVIRON).poll(
        ctx_of(run_dir, worktree)
    )

    assert result == RunError("unreadable exit code")


def test_an_unreachable_worktree_ends_with_exit_code_127(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = ctx_of(run_dir, tmp_path / "missing")
    executor = CommandExecutor(source_control=FakeSourceControl(), environ=BASE_ENVIRON)
    executor.start(ctx)

    log = finished_log(wait_for_result(executor, ctx))

    assert (log.outcome, log.exit_code) == (Outcome.FAIL, 127)
    assert worktree.is_dir()


def test_logs_carry_ids_and_never_the_command_or_output(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = ctx_of(run_dir, worktree, run="echo SECRET-OUT")
    executor = CommandExecutor(source_control=FakeSourceControl(), environ=BASE_ENVIRON)

    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        executor.start(ctx)
        executor.start(ctx)
        finished_log(wait_for_result(executor, ctx))

    records = [r for r in caplog.records if r.name == LOGGER_NAME]
    assert [r.getMessage() for r in records] == [
        "command started",
        "command re-attached",
        "command finished",
    ]
    assert records[2].__dict__["exit_code"] == 0
    for record in records:
        assert record.__dict__["task_id"] == "T-0001"
        assert record.__dict__["run_id"] == "check:1"
        assert "SECRET-OUT" not in str(vars(record))
        assert "echo" not in str(vars(record))


E2E_COMMAND = "make e2e"
E2E_TEST = "tests/e2e/test_cap.py"
BASE_SHA = "base-sha-1"


def e2e_ctx_of(
    run_dir: Path,
    worktree: Path,
    declaration: E2eDeclaration,
    *,
    e2e_command: str | None = E2E_COMMAND,
    base_sha: str | None = BASE_SHA,
    artifacts_dir: str | None = None,
) -> StageContext:
    ctx = ctx_of(run_dir, worktree, run=None)
    target = ctx.config.target.model_copy(
        update={"e2e_command": e2e_command, "e2e_artifacts_dir": artifacts_dir}
    )
    return replace(
        ctx,
        task=ctx.task.model_copy(update={"base_sha": base_sha}),
        stage=StageSpec(name="check", kind=StageKind.COMMAND, e2e=True),
        config=ctx.config.model_copy(update={"target": target}),
        e2e=declaration,
    )


def declared(*tests: str) -> E2eDeclaration:
    return E2eDeclaration(tests=list(tests), waiver=None)


def no_spawn(argv: Sequence[str], env: Mapping[str, str]) -> int:
    pytest.fail(f"spawned {argv} with {env}")


def test_e2e_stage_with_a_waiver_finishes_ok_without_spawning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = e2e_ctx_of(run_dir, worktree, E2eDeclaration(tests=[], waiver="rename only"))
    executor = CommandExecutor(
        source_control=FakeSourceControl(), environ=BASE_ENVIRON, spawn=no_spawn
    )

    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        executor.start(ctx)
    log = finished_log(executor.poll(ctx))

    assert (log.outcome, log.exit_code) == (Outcome.OK, 0)
    assert log.output_tail.startswith("waived: rename only")
    waived = next(r for r in caplog.records if r.getMessage() == "e2e waived")
    assert (waived.__dict__["task_id"], waived.__dict__["run_id"]) == ("T-0001", "check:1")


def test_e2e_stage_rejects_an_untouched_declared_test(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = e2e_ctx_of(run_dir, worktree, declared(E2E_TEST))
    executor = CommandExecutor(
        source_control=FakeSourceControl(changed={worktree: ["src/cap.py"]}),
        environ=BASE_ENVIRON,
        spawn=no_spawn,
    )

    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        executor.start(ctx)
    log = finished_log(executor.poll(ctx))

    assert (log.outcome, log.exit_code) == (Outcome.FAIL, 1)
    assert E2E_TEST in log.output_tail
    assert any(r.getMessage() == "e2e rejected" for r in caplog.records)


def test_e2e_stage_runs_the_configured_suite_with_a_free_port(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = e2e_ctx_of(run_dir, worktree, declared(E2E_TEST))
    calls: list[tuple[Sequence[str], Mapping[str, str]]] = []

    def recording_spawn(argv: Sequence[str], env: Mapping[str, str]) -> int:
        calls.append((argv, env))
        return RECORDED_PID

    executor = CommandExecutor(
        source_control=FakeSourceControl(changed={worktree: [E2E_TEST]}),
        environ=BASE_ENVIRON,
        spawn=recording_spawn,
    )

    executor.start(ctx)

    [(argv, env)] = calls
    assert E2E_COMMAND in argv
    assert 0 < int(env["CF_E2E_PORT"]) < 65536
    assert {name: env[name] for name in BASE_ENVIRON} == BASE_ENVIRON


def test_a_failing_e2e_suite_runs_exactly_once(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = e2e_ctx_of(
        run_dir, worktree, declared(E2E_TEST), e2e_command="echo run >> runs.txt; exit 3"
    )
    executor = CommandExecutor(
        source_control=FakeSourceControl(changed={worktree: [E2E_TEST]}), environ=BASE_ENVIRON
    )

    executor.start(ctx)
    log = finished_log(wait_for_result(executor, ctx))

    assert (log.outcome, log.exit_code) == (Outcome.FAIL, 3)
    assert RETRY_MARKER not in log.output_tail
    assert (worktree / "runs.txt").read_text(encoding="utf-8") == "run\n"


def test_the_e2e_suite_sees_its_port(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = e2e_ctx_of(run_dir, worktree, declared(E2E_TEST), e2e_command='echo "$CF_E2E_PORT"')
    executor = CommandExecutor(
        source_control=FakeSourceControl(changed={worktree: [E2E_TEST]}), environ=BASE_ENVIRON
    )

    executor.start(ctx)
    log = finished_log(wait_for_result(executor, ctx))

    assert log.outcome is Outcome.OK
    assert 0 < int(log.output_tail.strip()) < 65536


def test_e2e_stage_without_a_configured_suite_is_a_setup_error(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = e2e_ctx_of(run_dir, worktree, declared(E2E_TEST), e2e_command=None)
    executor = CommandExecutor(
        source_control=FakeSourceControl(changed={worktree: [E2E_TEST]}),
        environ=BASE_ENVIRON,
        spawn=no_spawn,
    )

    with pytest.raises(StageSetupError, match=r"target\.e2e_command"):
        executor.prepare(ctx)
    with pytest.raises(StageSetupError, match=r"target\.e2e_command"):
        executor.start(ctx)
    assert list(run_dir.iterdir()) == []


def test_e2e_stage_without_a_base_sha_is_a_setup_error(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = e2e_ctx_of(run_dir, worktree, declared(E2E_TEST), base_sha=None)
    executor = CommandExecutor(source_control=FakeSourceControl(), environ=BASE_ENVIRON)

    with pytest.raises(StageSetupError, match="no base sha"):
        executor.prepare(ctx)


def test_e2e_stage_without_a_declaration_is_a_setup_error(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = replace(e2e_ctx_of(run_dir, worktree, declared(E2E_TEST)), e2e=None)
    executor = CommandExecutor(source_control=FakeSourceControl(), environ=BASE_ENVIRON)

    with pytest.raises(StageSetupError, match="no e2e declaration"):
        executor.prepare(ctx)


def test_e2e_prepare_with_a_waiver_writes_nothing(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = e2e_ctx_of(run_dir, worktree, E2eDeclaration(tests=[], waiver="docs only"))
    executor = CommandExecutor(source_control=FakeSourceControl(), environ=BASE_ENVIRON)

    assert executor.prepare(ctx) == RunIntent()
    assert list(run_dir.iterdir()) == []


def test_e2e_start_replayed_after_exit_file_does_nothing(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    (run_dir / EXIT_FILE).write_text("0\n", encoding="utf-8")
    (run_dir / LOG_FILE).write_text("waived: docs only\n", encoding="utf-8")
    ctx = e2e_ctx_of(run_dir, worktree, declared(E2E_TEST))
    executor = CommandExecutor(
        source_control=FakeSourceControl(changed={worktree: []}),
        environ=BASE_ENVIRON,
        spawn=no_spawn,
    )

    executor.start(ctx)

    log = finished_log(executor.poll(ctx))
    assert (log.outcome, log.output_tail) == (Outcome.OK, "waived: docs only\n")


ARTIFACTS_DIR = "test-results"
EVIDENCE_DIR = "e2e_artifacts"


def artifact_executor(worktree: Path) -> CommandExecutor:
    return CommandExecutor(
        source_control=FakeSourceControl(changed={worktree: [E2E_TEST]}), environ=BASE_ENVIRON
    )


def run_suite_to_end(executor: CommandExecutor, ctx: StageContext) -> VerifyLog:
    executor.start(ctx)
    return finished_log(wait_for_result(executor, ctx))


def test_e2e_stage_copies_the_artifacts_dir_into_the_run_dir(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = e2e_ctx_of(
        run_dir,
        worktree,
        declared(E2E_TEST),
        e2e_command=(
            f"mkdir -p {ARTIFACTS_DIR}/case-1 && echo trace > {ARTIFACTS_DIR}/case-1/trace.zip"
        ),
        artifacts_dir=ARTIFACTS_DIR,
    )

    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        log = run_suite_to_end(artifact_executor(worktree), ctx)

    assert log.outcome is Outcome.OK
    copied = run_dir / EVIDENCE_DIR / "case-1" / "trace.zip"
    assert copied.read_text(encoding="utf-8") == "trace\n"
    kept = next(r for r in caplog.records if r.getMessage() == "e2e artifacts kept")
    assert (kept.__dict__["task_id"], kept.__dict__["run_id"]) == ("T-0001", "check:1")
    assert kept.__dict__["destination"] == str(run_dir / EVIDENCE_DIR)
    assert kept.__dict__["count"] == 1


def test_a_failing_e2e_suite_still_keeps_its_artifacts(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = e2e_ctx_of(
        run_dir,
        worktree,
        declared(E2E_TEST),
        e2e_command=f"mkdir {ARTIFACTS_DIR} && echo shot > {ARTIFACTS_DIR}/fail.png; exit 2",
        artifacts_dir=ARTIFACTS_DIR,
    )

    log = run_suite_to_end(artifact_executor(worktree), ctx)

    assert (log.outcome, log.exit_code) == (Outcome.FAIL, 2)
    assert (run_dir / EVIDENCE_DIR / "fail.png").is_file()


def test_a_missing_artifacts_dir_is_not_an_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = e2e_ctx_of(
        run_dir, worktree, declared(E2E_TEST), e2e_command="true", artifacts_dir=ARTIFACTS_DIR
    )

    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        log = run_suite_to_end(artifact_executor(worktree), ctx)

    assert log.outcome is Outcome.OK
    assert not (run_dir / EVIDENCE_DIR).exists()
    missing = next(r for r in caplog.records if r.getMessage() == "e2e artifacts dir missing")
    assert missing.levelno == logging.INFO
    assert (missing.__dict__["task_id"], missing.__dict__["run_id"]) == ("T-0001", "check:1")


def test_no_artifacts_dir_configured_copies_nothing(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    (worktree / ARTIFACTS_DIR).mkdir()
    (worktree / ARTIFACTS_DIR / "trace.zip").write_text("t", encoding="utf-8")
    ctx = e2e_ctx_of(run_dir, worktree, declared(E2E_TEST), e2e_command="true")

    run_suite_to_end(artifact_executor(worktree), ctx)

    assert not (run_dir / EVIDENCE_DIR).exists()


def test_polling_again_replaces_the_copied_artifacts(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = e2e_ctx_of(
        run_dir,
        worktree,
        declared(E2E_TEST),
        e2e_command=f"mkdir {ARTIFACTS_DIR} && echo new > {ARTIFACTS_DIR}/trace.zip",
        artifacts_dir=ARTIFACTS_DIR,
    )
    executor = artifact_executor(worktree)
    run_suite_to_end(executor, ctx)
    (run_dir / EVIDENCE_DIR / "stale.png").write_text("old", encoding="utf-8")

    log = finished_log(executor.poll(ctx))

    assert log.outcome is Outcome.OK
    assert sorted(path.name for path in (run_dir / EVIDENCE_DIR).iterdir()) == ["trace.zip"]


def test_symlinks_in_the_artifacts_dir_are_not_followed_out_of_the_worktree(
    tmp_path: Path,
) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("SECRET", encoding="utf-8")
    ctx = e2e_ctx_of(
        run_dir,
        worktree,
        declared(E2E_TEST),
        e2e_command=(
            f"mkdir {ARTIFACTS_DIR} && echo ok > {ARTIFACTS_DIR}/trace.zip"
            f" && ln -s {outside} {ARTIFACTS_DIR}/dir-link"
            f" && ln -s {outside / 'secret.txt'} {ARTIFACTS_DIR}/file-link"
        ),
        artifacts_dir=ARTIFACTS_DIR,
    )

    log = run_suite_to_end(artifact_executor(worktree), ctx)

    assert log.outcome is Outcome.OK
    copied = sorted(path.relative_to(run_dir) for path in (run_dir / EVIDENCE_DIR).rglob("*"))
    assert copied == [Path(EVIDENCE_DIR) / "trace.zip"]


def test_an_artifacts_dir_that_is_a_symlink_out_of_the_worktree_copies_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("SECRET", encoding="utf-8")
    ctx = e2e_ctx_of(
        run_dir,
        worktree,
        declared(E2E_TEST),
        e2e_command=f"ln -s {outside} {ARTIFACTS_DIR}",
        artifacts_dir=ARTIFACTS_DIR,
    )

    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        log = run_suite_to_end(artifact_executor(worktree), ctx)

    assert log.outcome is Outcome.OK
    assert not (run_dir / EVIDENCE_DIR).exists()
    assert any(r.getMessage() == "e2e artifacts dir outside worktree" for r in caplog.records)


def test_a_waived_e2e_stage_copies_no_artifacts(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    (worktree / ARTIFACTS_DIR).mkdir()
    (worktree / ARTIFACTS_DIR / "old-trace.zip").write_text("t", encoding="utf-8")
    ctx = e2e_ctx_of(
        run_dir,
        worktree,
        E2eDeclaration(tests=[], waiver="docs only"),
        artifacts_dir=ARTIFACTS_DIR,
    )
    executor = CommandExecutor(
        source_control=FakeSourceControl(), environ=BASE_ENVIRON, spawn=no_spawn
    )

    executor.start(ctx)
    log = finished_log(executor.poll(ctx))

    assert log.outcome is Outcome.OK
    assert not (run_dir / EVIDENCE_DIR).exists()


def test_a_rejected_e2e_stage_copies_no_artifacts(tmp_path: Path) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    (worktree / ARTIFACTS_DIR).mkdir()
    (worktree / ARTIFACTS_DIR / "old-trace.zip").write_text("t", encoding="utf-8")
    ctx = e2e_ctx_of(run_dir, worktree, declared(E2E_TEST), artifacts_dir=ARTIFACTS_DIR)
    executor = CommandExecutor(
        source_control=FakeSourceControl(changed={worktree: ["src/cap.py"]}),
        environ=BASE_ENVIRON,
        spawn=no_spawn,
    )

    executor.start(ctx)
    log = finished_log(executor.poll(ctx))

    assert log.outcome is Outcome.FAIL
    assert not (run_dir / EVIDENCE_DIR).exists()


class DiskFullError(OSError):
    pass


def test_a_copy_failure_keeps_the_finished_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    run_dir, worktree = setup_dirs(tmp_path)
    ctx = e2e_ctx_of(
        run_dir,
        worktree,
        declared(E2E_TEST),
        e2e_command=f"mkdir {ARTIFACTS_DIR} && echo t > {ARTIFACTS_DIR}/trace.zip",
        artifacts_dir=ARTIFACTS_DIR,
    )

    def failing_copy(*_args: object, **_options: object) -> Path:
        raise DiskFullError

    monkeypatch.setattr("code_factory.stages.command.shutil.copytree", failing_copy)

    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        log = run_suite_to_end(artifact_executor(worktree), ctx)

    assert (log.outcome, log.exit_code) == (Outcome.OK, 0)
    failed = next(r for r in caplog.records if r.getMessage() == "e2e artifacts copy failed")
    assert failed.levelno == logging.WARNING
    assert (failed.__dict__["task_id"], failed.__dict__["run_id"]) == ("T-0001", "check:1")
