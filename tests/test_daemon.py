import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from factories import init_store, run_cli
from stubs import write_script

from code_factory.cli import daemon_jobs
from code_factory.daemon import Daemon, Job, JobOutcome, next_due, run_job, wait_seconds
from code_factory.models import FactoryConfig, ManagerConfig, TargetConfig

START = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
DEADLINE_SECONDS = 10.0
SECRET = "secret-token"


def default_config() -> FactoryConfig:
    return FactoryConfig(target=TargetConfig(repo_url="git@github.com:o/r.git"))


def wait_until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + DEADLINE_SECONDS
    while not condition():
        assert time.monotonic() < deadline, "condition not met in time"
        time.sleep(0.02)


def log_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def install_cli_stub(directory: Path, log: Path, body: str = "") -> dict[str, str]:
    directory.mkdir(parents=True, exist_ok=True)
    write_script(
        directory / "code-factory",
        f'printf \'%s <%s>\\n\' "$3" "${{TELEGRAM_BOT_TOKEN:-none}}" >> {log}\n{body}',
    )
    return {"PATH": f"{directory}:{os.environ['PATH']}", "TELEGRAM_BOT_TOKEN": SECRET}


def quick(job: Job, *, first_delay: float = 0.0, timeout: float = 2.0) -> Job:
    return replace(
        job,
        every=timedelta(seconds=0.2),
        timeout=timedelta(seconds=timeout),
        first_delay=timedelta(seconds=first_delay),
    )


def run_daemon(jobs: list[Job]) -> tuple[threading.Event, threading.Thread]:
    stop = threading.Event()
    daemon = Daemon(jobs, lambda: datetime.now(UTC), stop)
    thread = threading.Thread(target=daemon.run)
    thread.start()
    return stop, thread


def test_daemon_jobs_come_from_factory_config_with_the_token_split(tmp_path: Path) -> None:
    environ = {"PATH": "/bin", "TELEGRAM_BOT_TOKEN": SECRET}

    config = default_config()
    tick, watchdog = daemon_jobs(config.tick, config.watchdog, tmp_path, environ)

    assert tick.name == "tick"
    assert tick.argv == ("code-factory", "--tasks-dir", str(tmp_path.absolute()), "tick")
    assert tick.every == timedelta(minutes=2)
    assert tick.timeout == timedelta(minutes=30)
    assert tick.first_delay == timedelta()
    assert "TELEGRAM_BOT_TOKEN" not in tick.env
    assert watchdog.argv[-1] == "watchdog"
    assert watchdog.every == timedelta(minutes=5)
    assert watchdog.timeout == timedelta(minutes=40)
    assert watchdog.first_delay == timedelta(minutes=5)
    assert watchdog.env["TELEGRAM_BOT_TOKEN"] == SECRET


def test_daemon_jobs_adds_manager_job_only_when_configured(tmp_path: Path) -> None:
    environ = {"PATH": "/bin", "TELEGRAM_BOT_TOKEN": SECRET}
    config = default_config()

    without = daemon_jobs(config.tick, config.watchdog, tmp_path, environ)
    with_manager = daemon_jobs(
        config.tick,
        config.watchdog,
        tmp_path,
        environ,
        ManagerConfig(every_minutes=3, timeout_minutes=15),
    )

    assert [job.name for job in without] == ["tick", "watchdog"]
    assert [job.name for job in with_manager] == ["tick", "watchdog", "manager"]
    manager = with_manager[2]
    assert manager.argv == (
        "code-factory",
        "--tasks-dir",
        str(tmp_path.absolute()),
        "manager",
        "run",
    )
    assert manager.every == timedelta(minutes=3)
    assert manager.timeout == timedelta(minutes=15)
    assert manager.first_delay == timedelta(minutes=1)
    assert manager.first_delay != with_manager[0].first_delay
    assert without == with_manager[:2]
    assert "TELEGRAM_BOT_TOKEN" not in manager.env
    assert manager.env["PATH"] == "/bin"


def test_tracer_daemon_runs_both_commands_as_subprocesses_with_scoped_tokens(
    tmp_path: Path,
) -> None:
    log = tmp_path / "calls.log"
    environ = install_cli_stub(tmp_path / "bin", log)
    config = default_config()
    tick, watchdog = daemon_jobs(config.tick, config.watchdog, tmp_path, environ)

    stop, thread = run_daemon([quick(tick), quick(watchdog, first_delay=0.3)])
    try:
        wait_until(
            lambda: (
                sum(line.startswith("tick") for line in log_lines(log)) >= 2
                and any(line.startswith("watchdog") for line in log_lines(log))
            )
        )
    finally:
        stop.set()
        thread.join(timeout=DEADLINE_SECONDS)

    lines = log_lines(log)
    assert not thread.is_alive()
    assert {line for line in lines if line.startswith("tick")} == {"tick <none>"}
    assert {line for line in lines if line.startswith("watchdog")} == {f"watchdog <{SECRET}>"}


def test_a_timed_out_job_is_logged_and_runs_again_while_the_other_job_keeps_going(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    log = tmp_path / "calls.log"
    environ = install_cli_stub(tmp_path / "bin", log, body='[ "$3" = tick ] && exec sleep 30')
    config = default_config()
    tick, watchdog = daemon_jobs(config.tick, config.watchdog, tmp_path, environ)
    caplog.set_level(logging.INFO, logger="code_factory")

    stop, thread = run_daemon([quick(tick, timeout=0.5), quick(watchdog)])
    try:
        wait_until(
            lambda: (
                sum(line.startswith("tick") for line in log_lines(log)) >= 2
                and sum(line.startswith("watchdog") for line in log_lines(log)) >= 4
            )
        )
    finally:
        stop.set()
        thread.join(timeout=DEADLINE_SECONDS)

    failed = [r for r in caplog.records if r.getMessage() == "daemon job failed"]
    assert failed
    assert all(getattr(r, "job", "") == "tick" and "timed out" in r.reason for r in failed)  # type: ignore[attr-defined]


def test_a_missing_program_is_logged_and_the_loop_continues(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    job = Job(
        name="tick",
        argv=(str(tmp_path / "no-such-program"),),
        env={},
        every=timedelta(seconds=0.1),
        timeout=timedelta(seconds=1),
        first_delay=timedelta(),
    )
    caplog.set_level(logging.INFO, logger="code_factory")

    stop, thread = run_daemon([job])
    try:
        wait_until(lambda: sum(r.getMessage() == "daemon job failed" for r in caplog.records) >= 2)
    finally:
        stop.set()
        thread.join(timeout=DEADLINE_SECONDS)

    failed = [r for r in caplog.records if r.getMessage() == "daemon job failed"]
    assert "cannot start" in failed[0].reason  # type: ignore[attr-defined]


def test_run_job_reports_exit_code_and_logs_finished(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    script = write_script(tmp_path / "prog", "exit 3")
    job = Job("tick", (str(script),), {}, timedelta(minutes=1), timedelta(seconds=5), timedelta())
    caplog.set_level(logging.INFO, logger="code_factory")

    outcome = run_job(job)

    assert outcome == JobOutcome("tick", 3, None)
    finished = [r for r in caplog.records if r.getMessage() == "daemon job finished"]
    assert finished[0].exit_code == 3  # type: ignore[attr-defined]
    assert finished[0].job == "tick"  # type: ignore[attr-defined]
    assert finished[0].duration_ms >= 0  # type: ignore[attr-defined]


def test_a_crash_inside_one_run_does_not_end_the_loop(caplog: pytest.LogCaptureFixture) -> None:
    calls: list[str] = []

    def crashing(job: Job) -> JobOutcome:
        calls.append(job.name)
        raise RuntimeError("boom")

    job = Job("tick", ("x",), {}, timedelta(seconds=0.05), timedelta(seconds=1), timedelta())
    stop = threading.Event()
    thread = threading.Thread(target=Daemon([job], lambda: datetime.now(UTC), stop, crashing).run)
    thread.start()
    try:
        wait_until(lambda: len(calls) >= 2)
    finally:
        stop.set()
        thread.join(timeout=DEADLINE_SECONDS)

    assert any(r.getMessage() == "daemon job crashed" for r in caplog.records)


def make_job(every: int = 120, first_delay: int = 0) -> Job:
    return Job(
        "tick",
        ("x",),
        {},
        timedelta(seconds=every),
        timedelta(seconds=30),
        timedelta(seconds=first_delay),
    )


def test_first_run_is_due_at_start_plus_first_delay() -> None:
    assert next_due(make_job(first_delay=0), None, START) == START
    assert next_due(make_job(first_delay=300), None, START) == START + timedelta(minutes=5)


def test_a_later_run_is_due_one_interval_after_the_previous_start() -> None:
    job = make_job(every=120)

    due = next_due(job, START, START)

    assert due == START + timedelta(seconds=120)
    assert wait_seconds(due, due) == 0.0
    assert wait_seconds(due, due - timedelta(seconds=30)) == 30.0


def test_a_run_longer_than_its_interval_is_followed_by_one_immediate_run_then_the_interval() -> (
    None
):
    job = make_job(every=120)
    first_end = START + timedelta(seconds=400)

    due = next_due(job, START, START)
    immediate_start = first_end
    next_after = next_due(job, immediate_start, START)

    assert wait_seconds(due, first_end) == 0.0
    assert next_after == immediate_start + timedelta(seconds=120)
    assert wait_seconds(next_after, immediate_start) == 120.0


def test_tick_and_manager_with_the_same_interval_start_half_an_interval_apart_on_every_pass(
    tmp_path: Path,
) -> None:
    config = default_config()
    tick, _, manager = daemon_jobs(
        config.tick, config.watchdog, tmp_path, {}, ManagerConfig(every_minutes=2)
    )
    tick_starts: list[datetime] = []
    manager_starts: list[datetime] = []
    for job, starts in ((tick, tick_starts), (manager, manager_starts)):
        last: datetime | None = None
        for _ in range(5):
            last = next_due(job, last, START)
            starts.append(last)

    gaps = [m - t for t, m in zip(tick_starts, manager_starts, strict=True)]
    assert gaps == [timedelta(minutes=1)] * 5


def test_daemon_command_refuses_a_second_daemon_on_the_same_store_with_exit_3(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path / "store")

    with store.daemon_lock():
        code, _, err = run_cli(capsys, "--tasks-dir", str(store.tasks_dir), "daemon")

    assert code == 3
    assert "daemon skipped: another daemon holds" in err
    assert str(store.tasks_dir / ".daemon.lock") in err


@pytest.mark.parametrize("breakage", ["missing", "bad_yaml"])
def test_daemon_with_invalid_config_uses_default_intervals(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    breakage: str,
) -> None:
    store_dir = tmp_path / "store"
    if breakage == "missing":
        store_dir.mkdir()
    else:
        init_store(store_dir).config_path.write_text("target: [\n", encoding="utf-8")
    scheduled: list[Job] = []

    class Recorder:
        def __init__(
            self, jobs: list[Job], now: Callable[[], datetime], stop: threading.Event
        ) -> None:
            scheduled.extend(jobs)
            self.now = now
            self.stop = stop

        def run(self) -> None:
            return None

    monkeypatch.setattr("code_factory.cli.Daemon", Recorder)

    with caplog.at_level(logging.ERROR):
        code, _, _ = run_cli(capsys, "--tasks-dir", str(store_dir), "daemon")

    assert code == 0
    [record] = [r for r in caplog.records if r.getMessage() == "daemon config unreadable"]
    assert "factory.yaml" in vars(record)["reason"]
    tick, watchdog = scheduled
    assert (tick.every, tick.timeout) == (timedelta(minutes=2), timedelta(minutes=30))
    assert (watchdog.every, watchdog.timeout) == (timedelta(minutes=5), timedelta(minutes=40))
