import logging
import os
import signal
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from redaction import assert_secret_absent
from stubs import make_stub, stub_env, write_script

from code_factory.process import (
    MAX_DETAIL_CHARS,
    ProcessResult,
    ProcessStartError,
    ProcessTimeoutError,
    failure_detail,
    kill_group,
    process_start_ticks,
    redact,
    run,
    run_attached,
    secret_values,
    spawn_detached,
)

LOGGER_NAME = "code_factory.process"


def result_with(stdout: str = "", stderr: str = "") -> ProcessResult:
    return ProcessResult(returncode=1, stdout=stdout, stderr=stderr, duration_seconds=0.0)


def test_run_returns_output_and_nonzero_exit_without_raising(tmp_path: Path) -> None:
    stub = make_stub(tmp_path / "bin", "tool", stdout="out", stderr="err", exit_code=3)

    result = run([str(stub.script)], cwd=None, env=stub_env(), timeout=5)

    assert (result.returncode, result.stdout, result.stderr) == (3, "out", "err")
    assert result.duration_seconds >= 0


def test_run_passes_argv_cwd_and_stdin_text(tmp_path: Path) -> None:
    stub = make_stub(tmp_path / "bin", "tool")
    work = tmp_path / "work"
    work.mkdir()

    run(
        [str(stub.script), "a", "b c"],
        cwd=work,
        env=stub_env(),
        timeout=5,
        stdin_text="hello\nworld",
    )

    assert stub.argv() == ["a", "b c"]
    assert stub.cwd() == work.resolve()
    assert stub.stdin() == "hello\nworld"


def test_run_without_stdin_text_closes_stdin(tmp_path: Path) -> None:
    stub = make_stub(tmp_path / "bin", "tool")

    run([str(stub.script)], cwd=None, env=stub_env(), timeout=5)

    assert stub.stdin() == ""


def test_run_does_not_inherit_the_parent_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CF_LEAK", "x")
    script = write_script((tmp_path / "tool"), 'printf "[$CF_LEAK]"')

    result = run([str(script)], cwd=None, env=stub_env(), timeout=5)

    assert result.stdout == "[]"


def test_run_passes_the_given_env(tmp_path: Path) -> None:
    script = write_script(tmp_path / "tool", 'printf "[$CF_KEEP]"')

    result = run([str(script)], cwd=None, env={**stub_env(), "CF_KEEP": "1"}, timeout=5)

    assert result.stdout == "[1]"


def test_run_timeout_kills_child_and_raises(tmp_path: Path) -> None:
    script = write_script(tmp_path / "tool", "exec sleep 30")
    started = time.monotonic()

    with pytest.raises(ProcessTimeoutError) as raised:
        run([str(script), "--token=SECRET-ARG"], cwd=None, env=stub_env(), timeout=0.3)

    assert time.monotonic() - started < 5
    assert "tool" in str(raised.value)
    assert "0.3" in str(raised.value)
    assert "SECRET-ARG" not in str(raised.value)


def test_run_missing_binary_raises_start_error(tmp_path: Path) -> None:
    with pytest.raises(ProcessStartError) as raised:
        run([str(tmp_path / "nope"), "--token=SECRET-ARG"], cwd=None, env=stub_env(), timeout=5)

    assert "nope" in str(raised.value)
    assert "SECRET-ARG" not in str(raised.value)


def test_run_missing_cwd_names_the_directory(tmp_path: Path) -> None:
    missing = tmp_path / "gone"
    script = make_stub(tmp_path / "bin", "tool").script

    with pytest.raises(ProcessStartError) as raised:
        run([str(script)], cwd=missing, env=stub_env(), timeout=5)

    assert raised.value.reason == f"working directory not found: {missing}"
    assert str(raised.value) == f"cannot start tool: working directory not found: {missing}"


def test_run_cwd_that_is_a_file_names_the_directory(tmp_path: Path) -> None:
    cwd = tmp_path / "file"
    cwd.write_text("x", encoding="utf-8")
    script = make_stub(tmp_path / "bin", "tool").script

    with pytest.raises(ProcessStartError) as raised:
        run([str(script)], cwd=cwd, env=stub_env(), timeout=5)

    assert raised.value.reason == f"working directory not found: {cwd}"
    assert str(raised.value) == f"cannot start tool: working directory not found: {cwd}"


def test_run_missing_cwd_logs_start_failure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    script = make_stub(tmp_path / "bin", "tool").script

    with caplog.at_level(logging.INFO, logger=LOGGER_NAME), pytest.raises(ProcessStartError):
        run([str(script)], cwd=tmp_path / "gone", env=stub_env(), timeout=5)

    records = [r for r in caplog.records if r.name == LOGGER_NAME]
    assert [r.getMessage() for r in records] == ["process failed to start"]
    assert records[0].levelno == logging.WARNING
    assert records[0].__dict__["command"] == "tool"


def test_run_tolerates_non_utf8_output(tmp_path: Path) -> None:
    script = write_script(tmp_path / "tool", "printf '\\377'")

    result = run([str(script)], cwd=None, env=stub_env(), timeout=5)

    assert isinstance(result.stdout, str)


def test_run_logs_program_exit_code_and_duration_only(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    stub = make_stub(
        tmp_path / "bin", "tool", stdout="SECRET-OUT", stderr="SECRET-ERR", exit_code=3
    )

    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        run(
            [str(stub.script), "--token=SECRET-ARG"],
            cwd=None,
            env=stub_env(),
            timeout=5,
            stdin_text="SECRET-STDIN",
        )

    records = [r for r in caplog.records if r.name == LOGGER_NAME]
    assert [r.getMessage() for r in records] == ["process finished"]
    assert records[0].__dict__["command"] == "tool"
    assert records[0].__dict__["exit_code"] == 3
    assert isinstance(records[0].__dict__["duration_ms"], int)
    for record in records:
        assert "SECRET" not in str(vars(record))


def test_timeout_and_start_failure_log_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    script = write_script(tmp_path / "tool", "exec sleep 30")

    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        with pytest.raises(ProcessTimeoutError):
            run([str(script)], cwd=None, env=stub_env(), timeout=0.2)
        with pytest.raises(ProcessStartError):
            run([str(tmp_path / "nope")], cwd=None, env=stub_env(), timeout=5)

    by_message = {r.getMessage(): r for r in caplog.records if r.name == LOGGER_NAME}
    assert by_message["process timed out"].levelno == logging.WARNING
    assert by_message["process timed out"].__dict__["command"] == "tool"
    assert by_message["process failed to start"].levelno == logging.WARNING
    assert by_message["process failed to start"].__dict__["command"] == "nope"


def test_redact_replaces_every_occurrence_of_every_secret() -> None:
    assert redact("a SECRET1 b SECRET2 SECRET1", ["SECRET1", "SECRET2"]) == "a *** b *** ***"


def test_redact_ignores_empty_secrets() -> None:
    assert redact("text", [""]) == "text"


def test_redact_handles_a_secret_that_contains_another() -> None:
    assert redact("abcdef", ["abc", "abcdef"]) == "***"


def test_failure_detail_prefers_stderr_then_stdout_then_a_placeholder() -> None:
    assert failure_detail(result_with(stdout="note", stderr="boom"), []) == "boom"
    assert failure_detail(result_with(stdout="note"), []) == "note"
    assert failure_detail(result_with(), []) == "no output"


def test_failure_detail_redacts_before_clipping() -> None:
    stderr = "a" * (MAX_DETAIL_CHARS - 3) + "SECRETVALUE"

    detail = failure_detail(result_with(stderr=stderr), ["SECRETVALUE"])

    assert "SECR" not in detail
    assert "SEC" not in detail


def test_failure_detail_clips_long_output() -> None:
    detail = failure_detail(result_with(stderr="x" * 5000), [])

    assert len(detail) <= MAX_DETAIL_CHARS


def test_secret_values_picks_suffixed_variables_ordered_by_name() -> None:
    environ = {
        "GH_TOKEN": "a",
        "TELEGRAM_BOT_TOKEN": "b",
        "OPENAI_API_KEY": "c",
        "DB_PASSWORD": "d",
        "X_SECRET": "e",
        "PATH": "/bin",
        "EMPTY_TOKEN": "",
        "TOKENIZER": "f",
    }

    assert secret_values(environ) == ("d", "a", "c", "b", "e")


def test_assert_secret_absent_passes_for_clean_inputs_and_a_missing_root(tmp_path: Path) -> None:
    record = logging.makeLogRecord({"msg": "m", "command": "t3"})

    assert_secret_absent(
        "S3CR3T", texts=["fine"], records=[record], root=tmp_path / "does-not-exist"
    )


def test_assert_secret_absent_catches_a_secret_in_text() -> None:
    with pytest.raises(AssertionError):
        assert_secret_absent("S3CR3T", texts=["has S3CR3T inside"])


def test_assert_secret_absent_catches_a_secret_in_a_log_record_extra() -> None:
    record = logging.makeLogRecord({"msg": "m", "detail": "has S3CR3T inside"})

    with pytest.raises(AssertionError):
        assert_secret_absent("S3CR3T", records=[record])


def test_assert_secret_absent_catches_a_secret_in_a_file_under_root(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "task.yaml").write_text("token: S3CR3T\n", encoding="utf-8")

    with pytest.raises(AssertionError):
        assert_secret_absent("S3CR3T", root=tmp_path)


WAIT_SECONDS = 5.0


def wait_until(condition: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return condition()


def is_alive(pid: int) -> bool:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except FileNotFoundError, ProcessLookupError:
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


def read_pid(path: Path) -> int | None:
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8").strip()
    return int(text) if text else None


def test_spawn_returns_the_pid_of_a_running_child(tmp_path: Path) -> None:
    out = tmp_path / "out"

    pid = spawn_detached(("sh", "-c", f"echo $$ > {out}; sleep 0.1"), env=stub_env())

    assert wait_until(lambda: read_pid(out) is not None)
    assert read_pid(out) == pid


def test_spawn_puts_the_child_in_its_own_process_group() -> None:
    pid = spawn_detached(("sleep", "5"), env=stub_env())
    try:
        assert os.getpgid(pid) == pid
        assert os.getpgid(pid) != os.getpgid(0)
    finally:
        kill_group(pid)


def test_spawn_gives_the_child_a_closed_stdin(tmp_path: Path) -> None:
    done = tmp_path / "done"

    pid = spawn_detached(("sh", "-c", f"cat; touch {done}"), env=stub_env())

    assert wait_until(done.exists)
    assert pid > 0


def test_spawn_passes_exactly_the_given_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CF_TEST_TOKEN", "s")
    out = tmp_path / "env.txt"

    spawn_detached(("sh", "-c", f"env > {out}"), env=stub_env())

    assert wait_until(lambda: out.is_file() and "PATH=" in out.read_text(encoding="utf-8"))
    assert "CF_TEST_TOKEN" not in out.read_text(encoding="utf-8")


def test_spawn_of_a_missing_program_raises_with_the_basename_only(tmp_path: Path) -> None:
    with pytest.raises(ProcessStartError) as raised:
        spawn_detached((str(tmp_path / "secret-dir" / "nope"), "--token=SECRET-ARG"), env={})

    assert "nope" in str(raised.value)
    assert "secret-dir" not in str(raised.value)
    assert "SECRET-ARG" not in str(raised.value)


def test_kill_group_stops_the_child_and_its_forked_helper(tmp_path: Path) -> None:
    helper = tmp_path / "helper.pid"
    script = f"sleep 30 & echo $! > {helper}; wait"
    pid = spawn_detached(("sh", "-c", script), env=stub_env())
    assert wait_until(lambda: read_pid(helper) is not None)
    helper_pid = read_pid(helper)
    assert helper_pid is not None

    assert kill_group(pid) is True

    assert wait_until(lambda: not is_alive(helper_pid))
    assert wait_until(lambda: not is_alive(pid))


def test_kill_group_of_a_gone_group_returns_false() -> None:
    pid = spawn_detached(("true",), env=stub_env())
    os.waitpid(pid, 0)

    assert kill_group(pid) is False


def test_process_start_ticks_matches_proc_for_a_live_child() -> None:
    pid = spawn_detached(("sleep", "5"), env=stub_env())
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")

        assert process_start_ticks(pid) == int(stat.split()[21])
    finally:
        kill_group(pid)


def test_process_start_ticks_is_none_for_a_missing_pid() -> None:
    pid = spawn_detached(("true",), env=stub_env())
    os.waitpid(pid, 0)

    assert process_start_ticks(pid) is None


def test_spawn_and_kill_log_the_program_and_never_the_script(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        pid = spawn_detached(("sh", "-c", "sleep 5 # SECRET-SCRIPT"), env=stub_env())
        kill_group(pid)

    records = [r for r in caplog.records if r.name == LOGGER_NAME]
    messages = [r.getMessage() for r in records]
    assert messages[0] == "process spawned"
    assert records[0].__dict__["command"] == "sh"
    assert "process group signalled" in messages
    for record in records:
        assert "SECRET" not in str(vars(record))


def test_run_attached_returns_the_exit_code_and_leaves_output_to_the_parent(
    capfd: pytest.CaptureFixture[str],
) -> None:
    code = run_attached(
        ("sh", "-c", "echo to-out; echo to-err >&2; exit 3"), env=stub_env(), timeout=5
    )

    captured = capfd.readouterr()
    assert code == 3
    assert "to-out" in captured.out
    assert "to-err" in captured.err


def test_run_attached_closes_stdin() -> None:
    assert run_attached(("sh", "-c", "cat >/dev/null"), env=stub_env(), timeout=5) == 0


def test_run_attached_passes_exactly_the_given_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CF_LEAK", "x")
    out = tmp_path / "seen"

    run_attached(
        ("sh", "-c", f'printf "[$CF_LEAK][$CF_KEEP]" > {out}'),
        env={**stub_env(), "CF_KEEP": "1"},
        timeout=5,
    )

    assert out.read_text(encoding="utf-8") == "[][1]"


def test_run_attached_timeout_kills_the_child_and_raises(tmp_path: Path) -> None:
    pid_file = tmp_path / "pid"
    script = write_script(tmp_path / "tool", f"echo $$ > {pid_file}; exec sleep 30")
    started = time.monotonic()

    with pytest.raises(ProcessTimeoutError) as raised:
        run_attached((str(script), "--token=SECRET-ARG"), env=stub_env(), timeout=0.5)

    assert time.monotonic() - started < 5
    assert "SECRET-ARG" not in str(raised.value)
    pid = read_pid(pid_file)
    assert pid is not None
    assert wait_until(lambda: not is_alive(pid))


def test_run_attached_timeout_stops_a_forked_helper_before_returning(tmp_path: Path) -> None:
    pid_file = tmp_path / "helper.pid"
    script = f"sleep 30 >/dev/null 2>&1 & echo $! > {pid_file}; wait"
    started = time.monotonic()

    with pytest.raises(ProcessTimeoutError):
        run_attached(("sh", "-c", script), env=stub_env(), timeout=0.5)

    assert time.monotonic() - started < 5
    helper_pid = read_pid(pid_file)
    assert helper_pid is not None
    assert wait_until(lambda: not is_alive(helper_pid))


def test_run_attached_timeout_stops_a_helper_that_left_the_process_group(
    tmp_path: Path,
) -> None:
    pid_file = tmp_path / "helper.pid"
    script = f"setsid sleep 30 >/dev/null 2>&1 & echo $! > {pid_file}; wait"

    with pytest.raises(ProcessTimeoutError):
        run_attached(("sh", "-c", script), env=stub_env(), timeout=0.5)

    helper_pid = read_pid(pid_file)
    assert helper_pid is not None
    assert not is_alive(helper_pid)


def test_run_attached_leaves_a_detached_helper_running_when_the_job_exits_cleanly(
    tmp_path: Path,
) -> None:
    pid_file = tmp_path / "helper.pid"
    script = f"(setsid sleep 30 >/dev/null 2>&1 & echo $! > {pid_file})"

    code = run_attached(("sh", "-c", script), env=stub_env(), timeout=5)

    helper_pid = read_pid(pid_file)
    assert code == 0
    assert helper_pid is not None
    try:
        assert is_alive(helper_pid)
    finally:
        os.kill(helper_pid, signal.SIGKILL)


def test_run_attached_timeout_leaves_a_concurrent_job_running(tmp_path: Path) -> None:
    done = tmp_path / "done"
    outcome: list[int] = []
    other = threading.Thread(
        target=lambda: outcome.append(
            run_attached(("sh", "-c", f"sleep 2; touch {done}"), env=stub_env(), timeout=10)
        )
    )
    other.start()
    time.sleep(0.3)

    with pytest.raises(ProcessTimeoutError):
        run_attached(("sleep", "30"), env=stub_env(), timeout=0.3)
    other.join(timeout=10)

    assert outcome == [0]
    assert done.exists()


def test_run_attached_interrupt_stops_the_job_and_its_helpers(tmp_path: Path) -> None:
    pid_file = tmp_path / "helper.pid"
    script = f"setsid sleep 30 >/dev/null 2>&1 & echo $! > {pid_file}; wait"
    interrupt = threading.Timer(0.5, lambda: os.kill(os.getpid(), signal.SIGINT))
    interrupt.start()

    try:
        with pytest.raises(KeyboardInterrupt):
            run_attached(("sh", "-c", script), env=stub_env(), timeout=10)
    finally:
        interrupt.cancel()

    helper_pid = read_pid(pid_file)
    assert helper_pid is not None
    assert not is_alive(helper_pid)


def test_run_attached_missing_program_raises_start_error(tmp_path: Path) -> None:
    with pytest.raises(ProcessStartError) as raised:
        run_attached((str(tmp_path / "nope"), "--token=SECRET-ARG"), env=stub_env(), timeout=5)

    assert "nope" in str(raised.value)
    assert "SECRET-ARG" not in str(raised.value)


def test_run_attached_logs_program_exit_code_and_duration_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        run_attached(("sh", "-c", "exit 4 # SECRET-SCRIPT"), env=stub_env(), timeout=5)

    [record] = [r for r in caplog.records if r.name == LOGGER_NAME]
    assert record.getMessage() == "process finished"
    assert (record.__dict__["command"], record.__dict__["exit_code"]) == ("sh", 4)
    assert "SECRET" not in str(vars(record))


def test_run_timeout_kills_a_forked_helper_too(tmp_path: Path) -> None:
    pid_file = tmp_path / "helper.pid"
    script = f"sleep 30 >/dev/null 2>&1 & echo $! > {pid_file}; wait"
    started = time.monotonic()

    with pytest.raises(ProcessTimeoutError):
        run(["sh", "-c", script], cwd=None, env=stub_env(), timeout=0.5)

    assert time.monotonic() - started < 5
    helper_pid = read_pid(pid_file)
    assert helper_pid is not None
    assert wait_until(lambda: not is_alive(helper_pid))


def test_run_puts_the_child_in_its_own_session() -> None:
    result = run(["sh", "-c", "cat /proc/$$/stat"], cwd=None, env=stub_env(), timeout=5)

    pid = result.stdout.split()[0]
    session = result.stdout.rsplit(")", 1)[1].split()[3]
    assert session == pid
