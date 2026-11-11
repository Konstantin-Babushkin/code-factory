import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from code_factory.process import ProcessStartError, ProcessTimeoutError, run_attached

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Job:
    name: str
    argv: tuple[str, ...]
    env: Mapping[str, str]
    every: timedelta
    timeout: timedelta
    first_delay: timedelta


@dataclass(frozen=True)
class JobOutcome:
    job: str
    exit_code: int | None
    error: str | None


def next_due(job: Job, last_started: datetime | None, daemon_started: datetime) -> datetime:
    if last_started is None:
        return daemon_started + job.first_delay
    return last_started + job.every


def wait_seconds(due: datetime, now: datetime) -> float:
    return max(0.0, (due - now).total_seconds())


def run_job(job: Job) -> JobOutcome:
    started = datetime.now(UTC)
    try:
        exit_code = run_attached(job.argv, env=job.env, timeout=job.timeout.total_seconds())
    except ProcessTimeoutError as error:
        logger.warning("daemon job failed", extra={"job": job.name, "reason": str(error)})
        return JobOutcome(job.name, None, str(error))
    except ProcessStartError as error:
        logger.exception("daemon job failed", extra={"job": job.name, "reason": str(error)})
        return JobOutcome(job.name, None, str(error))
    duration_ms = int((datetime.now(UTC) - started).total_seconds() * 1000)
    log = logger.info if exit_code == 0 else logger.warning
    log(
        "daemon job finished",
        extra={"job": job.name, "exit_code": exit_code, "duration_ms": duration_ms},
    )
    return JobOutcome(job.name, exit_code, None)


class Daemon:
    def __init__(
        self,
        jobs: list[Job],
        now: Callable[[], datetime],
        stop: threading.Event,
        run: Callable[[Job], JobOutcome] = run_job,
    ) -> None:
        self._jobs = jobs
        self._now = now
        self._stop = stop
        self._run = run

    def run(self) -> None:
        for job in self._jobs:
            logger.info(
                "daemon started",
                extra={"job": job.name, "interval_seconds": int(job.every.total_seconds())},
            )
        daemon_started = self._now()
        threads = [
            threading.Thread(target=self._loop, args=(job, daemon_started), name=job.name)
            for job in self._jobs
        ]
        for thread in threads:
            thread.start()
        self._stop.wait()
        for thread in threads:
            thread.join()
        logger.info("daemon stopped")

    def _loop(self, job: Job, daemon_started: datetime) -> None:
        last_started: datetime | None = None
        while not self._stop.is_set():
            due = next_due(job, last_started, daemon_started)
            if self._stop.wait(wait_seconds(due, self._now())):
                return
            last_started = self._now()
            try:
                self._run(job)
            except Exception:
                logger.exception("daemon job crashed", extra={"job": job.name})
