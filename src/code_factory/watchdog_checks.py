import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from code_factory.alerts import Alert
from code_factory.health import (
    RunHealth,
    day_start,
    is_over_day_budget,
    is_over_task_budget,
    run_health,
    whole_minutes,
)
from code_factory.lifecycle import (
    NeedsHuman,
    has_run_in_flight,
    is_conveyor_work,
    is_finished,
    needs_human,
    tasks_at_review_gate,
    waiting_at_pr_gate,
)
from code_factory.models import (
    DaemonRestart,
    DaySpend,
    FactoryConfig,
    JournalEntry,
    MetadataFailure,
    Pipeline,
    Task,
    UsagePause,
    WatchdogAction,
)

LAST_TICK_SOURCE = "last_tick_at"
JOURNAL_SOURCE = "journal.jsonl"
T3_DETAIL_CHARS = 200
T3_TOKEN_SOURCE = "t3_mcp_token.json"
DAEMON_RESTARTS_SOURCE = "daemon_restarts.log"
DAEMON_RESTART_WINDOW = timedelta(hours=24)
USAGE_PAUSE_SOURCE = "usage_pause.json"


class CheckName(StrEnum):
    TICK_SILENT = "tick_silent"
    RUN_STALLED = "run_stalled"
    STUCK_IN_STATE = "stuck_in_state"
    RETRY_LOOP = "retry_loop"
    THREAD_MISSING = "thread_missing"
    WIP_OVER_CAP = "wip_over_cap"
    BUDGET_BREACH = "budget_breach"
    T3_UNREACHABLE = "t3_unreachable"
    T3_TOKEN = "t3_token"
    DISK_LOW = "disk_low"
    RUNNER_STALE = "runner_stale"
    DAEMON_RESTARTED = "daemon_restarted"
    USAGE_LIMIT_PAUSE = "usage_limit_pause"


@dataclass(frozen=True)
class Finding:
    check: CheckName
    task_id: str | None
    observed: str
    threshold: str
    source: str
    key: str


@dataclass(frozen=True)
class UnreadableTask:
    name: str
    message: str


@dataclass(frozen=True)
class T3Probe:
    is_reachable: bool
    detail: str


@dataclass(frozen=True)
class RunnerLag:
    running_sha: str
    oldest_sha: str
    oldest_landed_at: datetime
    missing: int


@dataclass(frozen=True)
class WatchdogSnapshot:
    now: datetime
    config: FactoryConfig
    last_tick_at: datetime | None
    is_tick_time_readable: bool = True
    tasks: Sequence[Task] = ()
    pipelines: Mapping[str, Pipeline] = field(default_factory=dict)
    unreadable: Sequence[UnreadableTask] = ()
    entered: Mapping[str, datetime | None] = field(default_factory=dict)
    questions: Mapping[str, str | None] = field(default_factory=dict)
    day_spend: DaySpend | None = None
    t3: T3Probe | None = None
    missing_threads: Mapping[str, str] = field(default_factory=dict)
    free_mb: Mapping[str, int] = field(default_factory=dict)
    metadata_failure: MetadataFailure | None = None
    runner_lag: RunnerLag | None = None
    daemon_restarts: Sequence[DaemonRestart] = ()
    usage_pause: UsagePause | None = None
    usage_pause_until: datetime | None = None
    manager_awaiting: frozenset[str] = frozenset()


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


def run_stalled(snapshot: WatchdogSnapshot) -> list[Finding]:
    findings: list[Finding] = []
    for task in sorted(snapshot.tasks, key=lambda candidate: candidate.id):
        if task.run is None or not has_run_in_flight(task) or task.stage is None:
            continue
        verdict = run_health(task.run, task.stage, snapshot.config, snapshot.now)
        if verdict.health is RunHealth.HEALTHY:
            continue
        findings.append(
            Finding(
                CheckName.RUN_STALLED,
                task.id,
                f"run {verdict.health.value} {verdict.observed_minutes} min",
                f"{verdict.threshold_minutes} min",
                "task.yaml run lease",
                f"{CheckName.RUN_STALLED}:{task.id}:{task.run.id}",
            )
        )
    return findings


def stuck_in_state(snapshot: WatchdogSnapshot) -> list[Finding]:
    limit = timedelta(minutes=snapshot.config.watchdog.checks.stuck_in_state.threshold_minutes)
    findings: list[Finding] = []
    for task in sorted(snapshot.tasks, key=lambda candidate: candidate.id):
        entered = snapshot.entered.get(task.id)
        if not is_conveyor_work(task) or entered is None or snapshot.now - entered <= limit:
            continue
        findings.append(
            Finding(
                CheckName.STUCK_IN_STATE,
                task.id,
                f"{task.status.value} at {task.stage} for "
                f"{whole_minutes(snapshot.now - entered)} min",
                f"{whole_minutes(limit)} min",
                JOURNAL_SOURCE,
                f"{CheckName.STUCK_IN_STATE}:{task.id}:{task.stage}:{task.status.value}:"
                f"{entered.isoformat()}",
            )
        )
    return findings


def retry_loop(snapshot: WatchdogSnapshot) -> list[Finding]:
    limit = snapshot.config.max_attempts_per_stage
    findings: list[Finding] = []
    for task in sorted(snapshot.tasks, key=lambda candidate: candidate.id):
        if is_finished(task) or needs_human(task) is NeedsHuman.FAILED:
            continue
        findings.extend(
            Finding(
                CheckName.RETRY_LOOP,
                task.id,
                f"{count} failed runs of {stage}",
                f"max_attempts_per_stage {limit}",
                "task.yaml stage_attempts",
                f"{CheckName.RETRY_LOOP}:{task.id}:{stage}:{count}",
            )
            for stage, count in sorted(task.stage_attempts.items())
            if count >= limit
        )
    return findings


def wip_over_cap(snapshot: WatchdogSnapshot) -> list[Finding]:
    cap = snapshot.config.wip_review_cap
    ids = sorted(task.id for task in tasks_at_review_gate(snapshot.tasks, snapshot.pipelines))
    if len(ids) <= cap:
        return []
    return [
        Finding(
            CheckName.WIP_OVER_CAP,
            None,
            f"{len(ids)} tasks waiting at the final review gate",
            f"wip_review_cap {cap}",
            "task.yaml + pinned pipeline",
            f"{CheckName.WIP_OVER_CAP}:{','.join(ids)}",
        )
    ]


def _day_budget_finding(snapshot: WatchdogSnapshot) -> list[Finding]:
    spend = snapshot.day_spend
    today = day_start(snapshot.now).date()
    limit = snapshot.config.budget_usd.per_day
    if limit is None or spend is None or spend.day != today:
        return []
    if not is_over_day_budget(spend.usd, snapshot.config):
        return []
    return [
        Finding(
            CheckName.BUDGET_BREACH,
            None,
            f"{spend.usd:.2f} USD spent today",
            f"budget_usd.per_day {limit:.2f}",
            "day_spend.json",
            f"{CheckName.BUDGET_BREACH}:day:{today.isoformat()}",
        )
    ]


def _task_budget_findings(snapshot: WatchdogSnapshot) -> list[Finding]:
    per_task = snapshot.config.budget_usd.per_task
    if per_task is None:
        return []
    return [
        Finding(
            CheckName.BUDGET_BREACH,
            task.id,
            f"{task.cost_usd:.2f} USD",
            f"budget_usd.per_task {per_task:.2f}",
            "task.yaml cost_usd",
            f"{CheckName.BUDGET_BREACH}:task:{task.id}:{per_task}",
        )
        for task in sorted(snapshot.tasks, key=lambda candidate: candidate.id)
        if not is_finished(task)
        and needs_human(task) is not NeedsHuman.FAILED
        and is_over_task_budget(task.cost_usd, snapshot.config)
    ]


def budget_breach(snapshot: WatchdogSnapshot) -> list[Finding]:
    return _day_budget_finding(snapshot) + _task_budget_findings(snapshot)


def _utc_day(snapshot: WatchdogSnapshot) -> str:
    return day_start(snapshot.now).date().isoformat()


def t3_unreachable(snapshot: WatchdogSnapshot) -> list[Finding]:
    probe = snapshot.t3
    if probe is None or probe.is_reachable:
        return []
    return [
        Finding(
            CheckName.T3_UNREACHABLE,
            None,
            f"t3 unreachable: {probe.detail[:T3_DETAIL_CHARS]}",
            "reachable",
            "t3 thread list",
            f"{CheckName.T3_UNREACHABLE}:{_utc_day(snapshot)}",
        )
    ]


def t3_token(snapshot: WatchdogSnapshot) -> list[Finding]:
    failure = snapshot.metadata_failure
    if failure is None:
        return []
    return [
        Finding(
            CheckName.T3_TOKEN,
            None,
            failure.last_error[:T3_DETAIL_CHARS],
            "token mint ok",
            T3_TOKEN_SOURCE,
            f"{CheckName.T3_TOKEN}:{failure.failed_at.isoformat()}",
        )
    ]


def thread_missing(snapshot: WatchdogSnapshot) -> list[Finding]:
    return [
        Finding(
            CheckName.THREAD_MISSING,
            task_id,
            f"thread {thread_id} not found",
            "thread exists while a run is in flight",
            "t3 thread show",
            f"{CheckName.THREAD_MISSING}:{task_id}:{thread_id}",
        )
        for task_id, thread_id in sorted(snapshot.missing_threads.items())
    ]


def disk_low(snapshot: WatchdogSnapshot) -> list[Finding]:
    minimum = snapshot.config.watchdog.checks.disk_low.min_free_mb
    return [
        Finding(
            CheckName.DISK_LOW,
            None,
            f"{free} MiB free on {path}",
            f"min_free_mb {minimum}",
            "disk usage",
            f"{CheckName.DISK_LOW}:{path}:{_utc_day(snapshot)}",
        )
        for path, free in sorted(snapshot.free_mb.items())
        if free < minimum
    ]


def runner_stale(snapshot: WatchdogSnapshot) -> list[Finding]:
    lag = snapshot.runner_lag
    limit = timedelta(minutes=snapshot.config.watchdog.checks.runner_stale.threshold_minutes)
    if lag is None or snapshot.now - lag.oldest_landed_at <= limit:
        return []
    return [
        Finding(
            CheckName.RUNNER_STALE,
            None,
            f"running {lag.running_sha[:7]} lacks {lag.missing} runner commits on origin, "
            f"oldest landed {whole_minutes(snapshot.now - lag.oldest_landed_at)} min ago",
            f"{whole_minutes(limit)} min",
            f"git log origin/{snapshot.config.target.base_ref}",
            f"{CheckName.RUNNER_STALE}:{lag.running_sha}:{lag.oldest_sha}",
        )
    ]


def daemon_restarted(snapshot: WatchdogSnapshot) -> list[Finding]:
    return [
        Finding(
            CheckName.DAEMON_RESTARTED,
            None,
            f"daemon restarted after exit code {restart.exit_code} at {restart.raw_at}",
            "any restart",
            DAEMON_RESTARTS_SOURCE,
            f"{CheckName.DAEMON_RESTARTED}:{restart.raw_at}",
        )
        for restart in snapshot.daemon_restarts
        if snapshot.now - restart.at <= DAEMON_RESTART_WINDOW
    ]


def usage_limit_pause(snapshot: WatchdogSnapshot) -> list[Finding]:
    if snapshot.usage_pause_until is None:
        return []
    until = snapshot.usage_pause_until.astimezone(UTC)
    task = snapshot.usage_pause.task_id if snapshot.usage_pause else "?"
    return [
        Finding(
            CheckName.USAGE_LIMIT_PAUSE,
            None,
            f"paused until {until.strftime('%H:%M')} UTC (task {task})",
            f"usage_limit.pause_minutes {snapshot.config.usage_limit.pause_minutes}",
            USAGE_PAUSE_SOURCE,
            f"{CheckName.USAGE_LIMIT_PAUSE}:{until.isoformat()}",
        )
    ]


def run_checks(snapshot: WatchdogSnapshot) -> list[Finding]:
    tick = tick_silent(snapshot)
    return (
        ([] if tick is None else [tick])
        + run_stalled(snapshot)
        + stuck_in_state(snapshot)
        + retry_loop(snapshot)
        + wip_over_cap(snapshot)
        + budget_breach(snapshot)
        + t3_unreachable(snapshot)
        + t3_token(snapshot)
        + thread_missing(snapshot)
        + disk_low(snapshot)
        + runner_stale(snapshot)
        + daemon_restarted(snapshot)
        + usage_limit_pause(snapshot)
    )


def needs_tick(findings: Sequence[Finding], config: FactoryConfig) -> bool:
    return any(action_of(finding, config) is WatchdogAction.RUN_TICK for finding in findings)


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
        CheckName.T3_TOKEN: checks.t3_token.action,
        CheckName.DISK_LOW: checks.disk_low.action,
        CheckName.RUNNER_STALE: checks.runner_stale.action,
        CheckName.DAEMON_RESTARTED: checks.daemon_restarted.action,
        CheckName.USAGE_LIMIT_PAUSE: checks.usage_limit_pause.action,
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


def entered_at(task: Task, journal: Sequence[JournalEntry]) -> datetime | None:
    matching = [
        entry.at
        for entry in journal
        if entry.to_stage == task.stage and entry.to_status is task.status
    ]
    return matching[-1] if matching else None


def _evidence(task: Task, kind: NeedsHuman, snapshot: WatchdogSnapshot) -> str:
    match kind:
        case NeedsHuman.AT_GATE:
            pipeline = snapshot.pipelines[task.id]
            if waiting_at_pr_gate(task, pipeline) and task.pr_url is not None:
                return task.pr_url
            return "approve or reject"
        case NeedsHuman.BLOCKED:
            return snapshot.questions.get(task.id) or "needs a human answer"
        case NeedsHuman.FAILED:
            return task.last_error or "failed without last_error"


def _task_alert(task: Task, kind: NeedsHuman, snapshot: WatchdogSnapshot) -> Alert:
    entered = snapshot.entered.get(task.id)
    entered_text = "unknown" if entered is None else entered.isoformat()
    return Alert(
        key=f"task:{task.id}:{task.stage}:{task.status.value}:{entered_text}",
        subject=f"{task.id} {task.title}",
        evidence=_evidence(task, kind, snapshot),
        task_id=task.id,
        stage=task.stage,
        status=task.status.value,
    )


CONFIG_INVALID_KEY_CHARS = 12


def config_invalid_alert(message: str) -> Alert:
    digest = hashlib.sha256(message.encode("utf-8")).hexdigest()[:CONFIG_INVALID_KEY_CHARS]
    return Alert(key=f"config_invalid:{digest}", subject="factory.yaml invalid", evidence=message)


def _unreadable_alert(unreadable: UnreadableTask) -> Alert:
    digest = hashlib.sha256(unreadable.message.encode("utf-8")).hexdigest()[:16]
    return Alert(
        key=f"unreadable:{unreadable.name}:{digest}",
        subject=f"{unreadable.name} unreadable",
        evidence=unreadable.message,
    )


def task_event_alerts(snapshot: WatchdogSnapshot) -> list[Alert]:
    alerts: list[Alert] = []
    for task in sorted(snapshot.tasks, key=lambda candidate: candidate.id):
        kind = needs_human(task)
        if kind is not None and task.id not in snapshot.manager_awaiting:
            alerts.append(_task_alert(task, kind, snapshot))
    alerts.extend(
        _unreadable_alert(unreadable)
        for unreadable in sorted(snapshot.unreadable, key=lambda item: item.name)
    )
    return alerts


def alerts_to_send(
    snapshot: WatchdogSnapshot, findings: Sequence[Finding], has_ticked: bool
) -> list[Alert]:
    titles = {task.id: task.title for task in snapshot.tasks}
    return task_event_alerts(snapshot) + [
        alert_for_finding(finding, titles)
        for finding in findings
        if has_ticked or action_of(finding, snapshot.config) is WatchdogAction.ALERT
    ]
