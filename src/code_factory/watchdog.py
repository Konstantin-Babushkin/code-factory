import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from code_factory.alerts import AlertLedger, DeliveryReport, NoNotifier, deliver
from code_factory.models import DEFAULT_MAX_SEND_ATTEMPTS, FactoryConfig
from code_factory.ports import Notifier
from code_factory.task_store import StoreError
from code_factory.watchdog_checks import (
    LAST_TICK_SOURCE,
    Finding,
    WatchdogSnapshot,
    action_of,
    alerts_to_send,
    run_checks,
)

logger = logging.getLogger(__name__)


class StoreView(Protocol):
    def load_config(self) -> FactoryConfig: ...

    def read_last_tick_at(self) -> datetime | None: ...


@dataclass(frozen=True)
class WatchdogCollaborators:
    notifier_for: Callable[[FactoryConfig], Notifier | NoNotifier]


@dataclass(frozen=True)
class WatchdogReport:
    findings: list[Finding]
    delivery: DeliveryReport


class Watchdog:
    def __init__(
        self,
        store: StoreView,
        collaborators: WatchdogCollaborators,
        ledger: AlertLedger,
        now: Callable[[], datetime],
    ) -> None:
        self._store = store
        self._collaborators = collaborators
        self._ledger = ledger
        self._now = now

    def run(self) -> WatchdogReport:
        config = self._store.load_config()
        now = self._now()
        snapshot = self._snapshot(config, now)
        findings = run_checks(snapshot)
        for finding in findings:
            logger.warning(
                "watchdog finding",
                extra={
                    "check": finding.check.value,
                    "task_id": finding.task_id,
                    "observed": finding.observed,
                    "threshold": finding.threshold,
                    "source": finding.source,
                    "action": action_of(finding, config).value,
                },
            )
        max_attempts = (
            config.alerts.max_send_attempts if config.alerts else DEFAULT_MAX_SEND_ATTEMPTS
        )
        delivery = deliver(
            alerts_to_send(snapshot, findings),
            self._collaborators.notifier_for(config),
            self._ledger,
            now,
            max_attempts,
        )
        logger.info(
            "watchdog finished",
            extra={
                "findings": len(findings),
                "sent": delivery.sent,
                "already_sent": delivery.already_sent,
                "send_failures": delivery.failed,
                "abandoned": delivery.abandoned,
                "undeliverable": delivery.undeliverable,
            },
        )
        return WatchdogReport(findings, delivery)

    def _snapshot(self, config: FactoryConfig, now: datetime) -> WatchdogSnapshot:
        try:
            last_tick_at = self._store.read_last_tick_at()
        except StoreError as error:
            logger.exception(
                "watchdog input unreadable",
                extra={"source": LAST_TICK_SOURCE, "reason": str(error)},
            )
            return WatchdogSnapshot(now, config, None, is_tick_time_readable=False)
        return WatchdogSnapshot(now, config, last_tick_at)
