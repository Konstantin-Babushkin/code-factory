import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Protocol

from code_factory.alerts import AlertLedger, DeliveryReport, NoNotifier, deliver
from code_factory.lifecycle import NeedsHuman, needs_human
from code_factory.models import DEFAULT_MAX_SEND_ATTEMPTS, FactoryConfig, JournalEntry, Task
from code_factory.ports import Notifier
from code_factory.task_store import LoadedTasks, StoreError
from code_factory.watchdog_checks import (
    LAST_TICK_SOURCE,
    Finding,
    UnreadableTask,
    WatchdogSnapshot,
    action_of,
    alerts_to_send,
    entered_at,
    run_checks,
)

logger = logging.getLogger(__name__)


class StoreView(Protocol):
    def load_config(self) -> FactoryConfig: ...

    def read_last_tick_at(self) -> datetime | None: ...

    def load_tasks(self) -> LoadedTasks: ...

    def read_journal(self, task_id: str) -> list[JournalEntry]: ...

    def read_questions(self, task_id: str) -> str | None: ...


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
        loaded = self._load_tasks()
        needing_human = [task for task in loaded.tasks if needs_human(task) is not None]
        base = WatchdogSnapshot(
            now,
            config,
            None,
            tasks=loaded.tasks,
            pipelines=loaded.pipelines,
            unreadable=[UnreadableTask(error.path.name, error.message) for error in loaded.errors],
            entered={task.id: self._entered(task) for task in needing_human},
            questions={
                task.id: self._questions(task)
                for task in needing_human
                if needs_human(task) is NeedsHuman.BLOCKED
            },
        )
        try:
            return replace(base, last_tick_at=self._store.read_last_tick_at())
        except StoreError as error:
            logger.exception(
                "watchdog input unreadable",
                extra={"source": LAST_TICK_SOURCE, "reason": str(error)},
            )
            return replace(base, is_tick_time_readable=False)

    def _load_tasks(self) -> LoadedTasks:
        try:
            return self._store.load_tasks()
        except StoreError as error:
            logger.exception(
                "watchdog input unreadable", extra={"source": "tasks", "reason": str(error)}
            )
            return LoadedTasks(tasks=[], pipelines={}, errors=[])

    def _entered(self, task: Task) -> datetime | None:
        try:
            return entered_at(task, self._store.read_journal(task.id))
        except StoreError as error:
            self._log_unreadable_input(task, "journal", error)
            return None

    def _questions(self, task: Task) -> str | None:
        try:
            return self._store.read_questions(task.id)
        except StoreError as error:
            self._log_unreadable_input(task, "questions", error)
            return None

    def _log_unreadable_input(self, task: Task, source: str, error: StoreError) -> None:
        logger.error(
            "watchdog input unreadable",
            extra={"task_id": task.id, "source": source, "reason": str(error)},
        )
