from datetime import timedelta

from factories import FIXED_NOW

from code_factory.models import DiffStat, FailureKind, JournalEntry
from code_factory.status import Status


def line(
    minutes: int,
    from_stage: str | None,
    from_status: Status | None,
    to_stage: str | None,
    to_status: Status,
    *,
    reason: str = "test",
    run_id: str | None = None,
    cost_usd: float | None = None,
    failure: FailureKind | None = None,
    models: list[str] | None = None,
    diff: DiffStat | None = None,
    runner_sha: str | None = None,
) -> JournalEntry:
    return JournalEntry(
        at=FIXED_NOW + timedelta(minutes=minutes),
        from_stage=from_stage,
        from_status=from_status,
        to_stage=to_stage,
        to_status=to_status,
        reason=reason,
        run_id=run_id,
        cost_usd=cost_usd,
        failure=failure,
        models=models or [],
        diff=diff,
        runner_sha=runner_sha,
    )


def created(minutes: int, stage: str) -> JournalEntry:
    return line(minutes, None, None, stage, Status.QUEUED, reason="created")


def dispatch(minutes: int, stage: str, run_id: str) -> JournalEntry:
    return line(
        minutes, stage, Status.QUEUED, stage, Status.RUNNING, reason="dispatch", run_id=run_id
    )


def end(
    minutes: int,
    stage: str,
    run_id: str,
    to_stage: str | None,
    to_status: Status,
    *,
    failure: FailureKind | None = None,
    cost_usd: float | None = None,
    models: list[str] | None = None,
    diff: DiffStat | None = None,
    runner_sha: str | None = None,
) -> JournalEntry:
    return line(
        minutes,
        stage,
        Status.RUNNING,
        to_stage,
        to_status,
        reason="run ended",
        run_id=run_id,
        failure=failure,
        cost_usd=cost_usd,
        models=models,
        diff=diff,
        runner_sha=runner_sha,
    )
