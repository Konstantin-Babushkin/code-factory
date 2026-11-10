from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from code_factory.alerts import Alert
from code_factory.health import whole_minutes
from code_factory.models import FactoryConfig, WatchdogAction

LAST_TICK_SOURCE = "last_tick_at"


class CheckName(StrEnum):
    TICK_SILENT = "tick_silent"
    RUN_STALLED = "run_stalled"
    STUCK_IN_STATE = "stuck_in_state"
    RETRY_LOOP = "retry_loop"
    THREAD_MISSING = "thread_missing"
    WIP_OVER_CAP = "wip_over_cap"
    BUDGET_BREACH = "budget_breach"
    T3_UNREACHABLE = "t3_unreachable"
    DISK_LOW = "disk_low"


@dataclass(frozen=True)
class Finding:
    check: CheckName
    task_id: str | None
    observed: str
    threshold: str
    source: str
    key: str


@dataclass(frozen=True)
class WatchdogSnapshot:
    now: datetime
    config: FactoryConfig
    last_tick_at: datetime | None
    is_tick_time_readable: bool = True


def tick_silent(snapshot: WatchdogSnapshot) -> Finding | None:
    if not snapshot.is_tick_time_readable:
        return None
    check = snapshot.config.watchdog.checks.tick_silent
    threshold = f"{check.threshold_minutes} min"
    if snapshot.last_tick_at is None:
        return Finding(
            CheckName.TICK_SILENT,
            None,
            "no tick has completed",
            threshold,
            LAST_TICK_SOURCE,
            f"{CheckName.TICK_SILENT}:never",
        )
    silence = snapshot.now - snapshot.last_tick_at
    if silence <= timedelta(minutes=check.threshold_minutes):
        return None
    return Finding(
        CheckName.TICK_SILENT,
        None,
        f"{whole_minutes(silence)} min since the last tick",
        threshold,
        LAST_TICK_SOURCE,
        f"{CheckName.TICK_SILENT}:{snapshot.last_tick_at.isoformat()}",
    )


def run_checks(snapshot: WatchdogSnapshot) -> list[Finding]:
    found = [tick_silent(snapshot)]
    return [finding for finding in found if finding is not None]


def action_of(finding: Finding, config: FactoryConfig) -> WatchdogAction:
    checks = config.watchdog.checks
    actions = {
        CheckName.TICK_SILENT: checks.tick_silent.action,
        CheckName.RUN_STALLED: checks.run_stalled.action,
        CheckName.STUCK_IN_STATE: checks.stuck_in_state.action,
        CheckName.RETRY_LOOP: checks.retry_loop.action,
        CheckName.THREAD_MISSING: checks.thread_missing.action,
        CheckName.WIP_OVER_CAP: checks.wip_over_cap.action,
        CheckName.BUDGET_BREACH: checks.budget_breach.action,
        CheckName.T3_UNREACHABLE: checks.t3_unreachable.action,
        CheckName.DISK_LOW: checks.disk_low.action,
    }
    return actions[finding.check]


def alert_for_finding(finding: Finding, titles: Mapping[str, str]) -> Alert:
    subject = (
        f"{finding.task_id} {titles.get(finding.task_id, '')}".strip()
        if finding.task_id
        else f"watchdog: {finding.check}"
    )
    evidence = (
        f"{finding.check}: {finding.observed} "
        f"(threshold {finding.threshold}, source {finding.source})"
    )
    return Alert(key=finding.key, subject=subject, evidence=evidence, task_id=finding.task_id)


def alerts_to_send(snapshot: WatchdogSnapshot, findings: Sequence[Finding]) -> list[Alert]:
    titles: dict[str, str] = {}
    return [
        alert_for_finding(finding, titles)
        for finding in findings
        if action_of(finding, snapshot.config) is WatchdogAction.ALERT
    ]
