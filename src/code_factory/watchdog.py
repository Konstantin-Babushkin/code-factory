import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Protocol

from code_factory.alerts import AlertLedger, DeliveryReport, NoNotifier, SavedAlerts, deliver
from code_factory.lifecycle import NeedsHuman, has_run_in_flight, is_finished, needs_human
from code_factory.manager import ManagerRecord, find_candidate, is_awaiting_manager
from code_factory.models import (
    DEFAULT_MAX_SEND_ATTEMPTS,
    AlertsConfig,
    DaemonRestart,
    DaySpend,
    FactoryConfig,
    JournalEntry,
    ManagerMode,
    MetadataFailure,
    Task,
    UsagePause,
    WatchdogAction,
)
from code_factory.ports import (
    AgentIDE,
    AgentIDEError,
    AgentIDEUnavailable,
    Notifier,
    RunnerHistory,
    SourceControlError,
    ThreadNotFound,
    UnknownCommit,
)
from code_factory.task_store import (
    DAEMON_RESTARTS_FILE,
    DAY_SPEND_FILE,
    USAGE_PAUSE_FILE,
    ConfigError,
    LoadedTasks,
    StoreError,
    UsagePauseUnreadableError,
)
from code_factory.usage_pause import active_pause_until
from code_factory.watchdog_checks import (
    LAST_TICK_SOURCE,
    Finding,
    RunnerLag,
    T3Probe,
    UnreadableTask,
    WatchdogSnapshot,
    action_of,
    alerts_to_send,
    config_invalid_alert,
    entered_at,
    needs_tick,
    run_checks,
)

logger = logging.getLogger(__name__)

MANAGER_DECISIONS_SOURCE = "manager decisions"


class StoreView(Protocol):
    @property
    def tasks_dir(self) -> Path: ...

    def load_config(self) -> FactoryConfig: ...

    def read_last_tick_at(self) -> datetime | None: ...

    def load_tasks(self) -> LoadedTasks: ...

    def read_journal(self, task_id: str) -> list[JournalEntry]: ...

    def read_questions(self, task_id: str) -> str | None: ...

    def read_day_spend(self) -> DaySpend | None: ...

    def read_daemon_restarts(self) -> list[DaemonRestart]: ...
    def read_usage_pause(self) -> UsagePause | None: ...


@dataclass(frozen=True)
class TickRun:
    exit_code: int | None
    error: str | None

    @property
    def is_clean(self) -> bool:
        return self.exit_code == 0 and self.error is None


@dataclass(frozen=True)
class WatchdogCollaborators:
    notifier_for: Callable[[AlertsConfig | None], Notifier | NoNotifier]
    run_tick: Callable[[FactoryConfig], TickRun]
    ide: AgentIDE
    free_disk_mb: Callable[[Path], int]
    runner_history: RunnerHistory
    runner_sha: Callable[[], str | None]
    secrets: tuple[str, ...]


@dataclass(frozen=True)
class WatchdogReport:
    findings: list[Finding]
    delivery: DeliveryReport
    is_config_invalid: bool = False


class Watchdog:
    def __init__(
        self,
        store: StoreView,
        collaborators: WatchdogCollaborators,
        ledger: AlertLedger,
        saved_alerts: SavedAlerts,
        now: Callable[[], datetime],
        manager_records: Callable[[], list[ManagerRecord]] = list,
    ) -> None:
        self._store = store
        self._manager_records = manager_records
        self._collaborators = collaborators
        self._ledger = ledger
        self._saved_alerts = saved_alerts
        self._now = now

    def run(self) -> WatchdogReport:
        try:
            config = self._store.load_config()
        except ConfigError as error:
            return self._report_invalid_config(error)
        self._remember_alerts(config.alerts)
        snapshot, findings = self._check(config)
        has_ticked = needs_tick(findings, config)
        if has_ticked:
            self._run_tick(config, findings)
            snapshot, findings = self._check(config)
        max_attempts = (
            config.alerts.max_send_attempts if config.alerts else DEFAULT_MAX_SEND_ATTEMPTS
        )
        delivery = deliver(
            alerts_to_send(snapshot, findings, has_ticked),
            self._collaborators.notifier_for(config.alerts),
            self._ledger,
            snapshot.now,
            max_attempts,
            secrets=self._collaborators.secrets,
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

    def _remember_alerts(self, alerts: AlertsConfig | None) -> None:
        try:
            if alerts is not None:
                if self._saved_alerts.save(alerts):
                    logger.info("alerts destination saved")
            elif self._saved_alerts.clear():
                logger.info("alerts destination cleared")
        except OSError as error:
            logger.exception("alerts destination not saved", extra={"reason": str(error)})

    def _report_invalid_config(self, error: ConfigError) -> WatchdogReport:
        saved = self._saved_alerts.load()
        channel = (
            NoNotifier("no saved alerts destination")
            if saved is None
            else self._collaborators.notifier_for(saved)
        )
        logger.error(
            "watchdog config unreadable",
            extra={
                "reason": str(error),
                "destination_source": "none" if saved is None else "saved",
            },
        )
        delivery = deliver(
            [config_invalid_alert(str(error))],
            channel,
            self._ledger,
            self._now(),
            DEFAULT_MAX_SEND_ATTEMPTS if saved is None else saved.max_send_attempts,
            secrets=self._collaborators.secrets,
        )
        return WatchdogReport(findings=[], delivery=delivery, is_config_invalid=True)

    def _check(self, config: FactoryConfig) -> tuple[WatchdogSnapshot, list[Finding]]:
        snapshot = self._snapshot(config, self._now())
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
        return snapshot, findings

    def _run_tick(self, config: FactoryConfig, findings: list[Finding]) -> None:
        asking = sorted(
            {
                finding.check.value
                for finding in findings
                if action_of(finding, config) is WatchdogAction.RUN_TICK
            }
        )
        logger.warning(
            "watchdog action",
            extra={"action": WatchdogAction.RUN_TICK.value, "check": ",".join(asking)},
        )
        result = self._collaborators.run_tick(config)
        log = logger.info if result.is_clean else logger.error
        log(
            "watchdog tick finished",
            extra={
                "action": WatchdogAction.RUN_TICK.value,
                "exit_code": result.exit_code,
                "reason": result.error,
            },
        )

    def _snapshot(self, config: FactoryConfig, now: datetime) -> WatchdogSnapshot:
        loaded = self._load_tasks()
        unfinished = [task for task in loaded.tasks if not is_finished(task)]
        journals = {task.id: self._journal(task) for task in unfinished}
        base = WatchdogSnapshot(
            now,
            config,
            None,
            tasks=loaded.tasks,
            pipelines=loaded.pipelines,
            unreadable=[UnreadableTask(error.path.name, error.message) for error in loaded.errors],
            entered={task.id: _entered(task, journals[task.id]) for task in unfinished},
            questions={
                task.id: self._questions(task)
                for task in unfinished
                if needs_human(task) is NeedsHuman.BLOCKED
            },
            day_spend=self._day_spend(),
            free_mb=self._free_mb(config),
            metadata_failure=self._metadata_failure(),
            runner_lag=self._runner_lag(config),
            daemon_restarts=self._daemon_restarts(),
            usage_pause=self._usage_pause(),
            usage_pause_until=active_pause_until(
                self._store, config.usage_limit.pause_minutes, now
            ),
        )
        base = self._with_t3_probes(base, config)
        base = replace(base, manager_awaiting=self._manager_awaiting(base, unfinished, journals))
        try:
            return replace(base, last_tick_at=self._store.read_last_tick_at())
        except StoreError as error:
            logger.exception(
                "watchdog input unreadable",
                extra={"source": LAST_TICK_SOURCE, "reason": str(error)},
            )
            return replace(base, is_tick_time_readable=False)

    def _runner_lag(self, config: FactoryConfig) -> RunnerLag | None:
        checkout = config.target.checkout
        sha = self._collaborators.runner_sha()
        if checkout is None or sha is None:
            reason = "target.checkout is not set" if checkout is None else "no pinned runner sha"
            logger.info("runner freshness probe skipped", extra={"reason": reason})
            return None
        try:
            commits = self._collaborators.runner_history.commits_missing_from(
                checkout, sha, config.target.base_ref
            )
        except UnknownCommit as error:
            logger.info("runner freshness probe skipped", extra={"reason": str(error)})
            return None
        except (SourceControlError, OSError) as error:
            logger.warning("runner freshness probe failed", extra={"reason": str(error)})
            return None
        if not commits:
            return None
        return RunnerLag(sha, commits[0].sha, commits[0].landed_at, len(commits))

    def _metadata_failure(self) -> MetadataFailure | None:
        try:
            return self._collaborators.ide.metadata_failure()
        except (AgentIDEError, OSError) as error:
            logger.warning("t3 token state unreadable", extra={"reason": str(error)})
            return None

    def _with_t3_probes(self, base: WatchdogSnapshot, config: FactoryConfig) -> WatchdogSnapshot:
        checkout = config.target.checkout
        if checkout is None:
            logger.info("t3 probe skipped", extra={"reason": "target.checkout is not set"})
            return base
        try:
            self._collaborators.ide.ping(checkout)
        except AgentIDEUnavailable as error:
            return replace(base, t3=T3Probe(is_reachable=False, detail=str(error)))
        except AgentIDEError as error:
            logger.warning("t3 probe failed", extra={"reason": str(error)})
        missing, outage = self._missing_threads(base.tasks)
        probe = T3Probe(is_reachable=outage is None, detail=outage or "")
        return replace(base, t3=probe, missing_threads=missing)

    def _missing_threads(self, tasks: Sequence[Task]) -> tuple[dict[str, str], str | None]:
        missing: dict[str, str] = {}
        for task in tasks:
            thread_id = _thread_in_flight(task)
            if thread_id is None:
                continue
            try:
                self._collaborators.ide.show(thread_id)
            except ThreadNotFound:
                missing[task.id] = thread_id
            except AgentIDEUnavailable as error:
                logger.warning(
                    "t3 probe failed",
                    extra={"task_id": task.id, "thread_id": thread_id, "reason": str(error)},
                )
                return missing, str(error)
            except AgentIDEError as error:
                logger.warning(
                    "t3 probe failed",
                    extra={"task_id": task.id, "thread_id": thread_id, "reason": str(error)},
                )
        return missing, None

    def _free_mb(self, config: FactoryConfig) -> dict[str, int]:
        paths = [self._store.tasks_dir]
        if config.target.checkout is not None:
            paths.append(config.target.checkout)
        free: dict[str, int] = {}
        for path in paths:
            try:
                free[str(path)] = self._collaborators.free_disk_mb(path)
            except OSError as error:
                logger.exception(
                    "disk probe failed", extra={"path": str(path), "reason": str(error)}
                )
        return free

    def _day_spend(self) -> DaySpend | None:
        try:
            return self._store.read_day_spend()
        except StoreError as error:
            logger.exception(
                "watchdog input unreadable",
                extra={"source": DAY_SPEND_FILE, "reason": str(error)},
            )
            return None

    def _daemon_restarts(self) -> list[DaemonRestart]:
        try:
            return self._store.read_daemon_restarts()
        except StoreError as error:
            logger.exception(
                "watchdog input unreadable",
                extra={"source": DAEMON_RESTARTS_FILE, "reason": str(error)},
            )
            return []

    def _usage_pause(self) -> UsagePause | None:
        try:
            return self._store.read_usage_pause()
        except UsagePauseUnreadableError as error:
            logger.exception(
                "watchdog input unreadable",
                extra={"source": USAGE_PAUSE_FILE, "reason": str(error)},
            )
            return None

    def _load_tasks(self) -> LoadedTasks:
        try:
            return self._store.load_tasks()
        except StoreError as error:
            logger.exception(
                "watchdog input unreadable", extra={"source": "tasks", "reason": str(error)}
            )
            return LoadedTasks(tasks=[], pipelines={}, errors=[])

    def _journal(self, task: Task) -> list[JournalEntry] | None:
        try:
            return self._store.read_journal(task.id)
        except StoreError as error:
            self._log_unreadable_input(task, "journal", error)
            return None

    def _manager_awaiting(
        self,
        snapshot: WatchdogSnapshot,
        tasks: Sequence[Task],
        journals: Mapping[str, list[JournalEntry] | None],
    ) -> frozenset[str]:
        mode = None if snapshot.config.manager is None else snapshot.config.manager.mode
        if mode is not ManagerMode.AUTONOMOUS:
            return frozenset()
        records = self._read_manager_records()
        if records is None:
            return frozenset()
        awaiting: set[str] = set()
        for task in tasks:
            journal = journals[task.id]
            if journal is None:
                continue
            candidate = find_candidate(task, snapshot.pipelines[task.id], journal)
            entered = snapshot.entered.get(task.id)
            if is_awaiting_manager(candidate, records, mode, entered, snapshot.now):
                awaiting.add(task.id)
        return frozenset(awaiting)

    def _read_manager_records(self) -> list[ManagerRecord] | None:
        try:
            return self._manager_records()
        except StoreError as error:
            logger.exception(
                "watchdog input unreadable",
                extra={"source": MANAGER_DECISIONS_SOURCE, "reason": str(error)},
            )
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


def _entered(task: Task, journal: Sequence[JournalEntry] | None) -> datetime | None:
    return None if journal is None else entered_at(task, journal)


def _thread_in_flight(task: Task) -> str | None:
    if not has_run_in_flight(task) or task.run is None or task.run.sent_at is None:
        return None
    return task.run.session.thread_id if task.run.session else task.thread_id
