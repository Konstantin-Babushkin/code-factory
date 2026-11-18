import argparse
import json
import logging
import os
import shutil
import signal
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import ValidationError

from code_factory.alerts import (
    ALERTS_LEDGER_FILE,
    SAVED_ALERTS_FILE,
    AlertLedger,
    NoNotifier,
    SavedAlerts,
)
from code_factory.build_info import installed_runner_sha
from code_factory.clients.claude_usage import ClaudeUsageReader
from code_factory.clients.git import GitClient
from code_factory.clients.github import GitHubClient
from code_factory.clients.gsd import GsdInstall
from code_factory.clients.t3 import T3Client
from code_factory.clients.telegram import TOKEN_ENV as TELEGRAM_TOKEN_ENV
from code_factory.clients.telegram import TelegramClient
from code_factory.daemon import Daemon, Job
from code_factory.dashboard_server import DEFAULT_HOST, DEFAULT_PORT, serve
from code_factory.lifecycle import (
    UNREADABLE_TASK_STATUS,
    DispatchDecision,
    IllegalTransitionError,
    describe_position,
    waiting_gate_kind,
)
from code_factory.manager import ManagerVerdict, agreement_report
from code_factory.manager_desk import DeskCheckoutMissingError, ensure_desk_thread
from code_factory.manager_run import ManagerRunner
from code_factory.manager_store import GlobalSoulMissingError, ManagerStore
from code_factory.models import (
    AlertsConfig,
    FactoryConfig,
    GateMode,
    JournalEntry,
    ManagerConfig,
    StageSpec,
    Task,
    TickConfig,
    WatchdogConfig,
)
from code_factory.operations import (
    DEFAULT_PRIORITY,
    GateDecision,
    InvalidInputError,
    Operations,
    StateChange,
    StatusReport,
    TaskDetails,
)
from code_factory.pipeline import PipelineError, default_pipeline_text
from code_factory.ports import (
    AgentIDE,
    AgentIDEError,
    CodeHostError,
    Notifier,
    NotifierError,
    SourceControlError,
    UsageFormatError,
)
from code_factory.process import ProcessError, run_attached, secret_values
from code_factory.render import agreement_text
from code_factory.scoring import TaskOutcome
from code_factory.stats import StageStats, StatsReport
from code_factory.task_store import (
    DASHBOARD_FILE,
    ConfigError,
    LockHeldError,
    StoreError,
    TaskLoadError,
    TaskStore,
)
from code_factory.tick import Collaborators, Tick, TickRefusedError
from code_factory.usage import CompositeUsage
from code_factory.watchdog import TickRun, Watchdog, WatchdogCollaborators

TASKS_DIR_ENV = "CODE_FACTORY_TASKS_DIR"
CUSTOMIZATIONS_DIR_ENV = "CODE_FACTORY_CUSTOMIZATIONS_DIR"
CLI_PROGRAM = "code-factory"
T3_TOKEN_FILE = "t3_mcp_token.json"
WATCHDOG_EXTRA_MINUTES = 10
BYTES_PER_MIB = 2**20
CLAUDE_PROVIDER = "claudeAgent"
EXIT_OK = 0
STOPPED_LINE = "tick stopped: STOP present"
UNPRICED_INIT_WARNING = (
    "code-factory: warning: factory.yaml has no prices; "
    "tick refuses until prices are set for every model the agents use"
)
logger = logging.getLogger(__name__)

EXIT_OPERATION_ERROR = 1
EXIT_USAGE_ERROR = 2
EXIT_LOCK_HELD = 3
MINUTES_PER_HOUR = 60
SHORT_HASH_LENGTH = 12
LOG_FIELDS = (
    "task_id",
    "from_stage",
    "from_status",
    "to_stage",
    "to_status",
    "reason",
    "decision",
    "stage",
    "attempt",
    "command",
    "exit_code",
    "duration_ms",
    "http_status",
    "thread_id",
    "run_id",
    "delivery",
    "branch",
    "pr_url",
    "result",
    "count",
    "scanned",
    "agent_run_id",
    "outcome",
    "run_dir",
    "destination",
    "health",
    "observed_minutes",
    "threshold_minutes",
    "not_before",
    "cost_usd",
    "runner_sha",
    "failure",
    "models",
    "model",
    "pr_state",
    "kind",
    "pid",
    "alert_key",
    "check",
    "observed",
    "threshold",
    "source",
    "action",
    "findings",
    "sent",
    "already_sent",
    "send_failures",
    "abandoned",
    "undeliverable",
    "destination_source",
    "original_chars",
    "kept_chars",
    "line",
    "path",
    "transcript",
    "line_number",
    "job",
    "interval_seconds",
    "worktree",
    "base_ref",
    "base_sha",
    "operation",
    "error",
    "matches",
    "session_id",
    "host",
    "port",
    "hit_at",
    "until",
    "decision_id",
    "mode",
    "verdict",
    "is_applied",
    "forced_reason",
)


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "at": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": record.getMessage(),
        }
        payload.update({f: getattr(record, f) for f in LOG_FIELDS if hasattr(record, f)})
        if record.exc_info:
            payload["traceback"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonLogFormatter())
    package_logger = logging.getLogger("code_factory")
    package_logger.setLevel(logging.INFO)
    package_logger.handlers = [handler]


def positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise ValueError(text)
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="code-factory")
    parser.add_argument("--tasks-dir", type=Path, help=f"task store path (env {TASKS_DIR_ENV})")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="create factory.yaml in the task store")
    init.add_argument("--target", required=True, help="target repo URL")
    init.add_argument(
        "--checkout",
        required=True,
        type=Path,
        help="target checkout inside the container; registered as a T3 project",
    )

    add = commands.add_parser("add", help="queue a new task")
    add.add_argument("title")
    add.add_argument("--brief", type=Path, help="file with the task brief")
    add.add_argument("--priority", type=positive_int, default=DEFAULT_PRIORITY, help="1 is highest")

    status = commands.add_parser("status", help="list tasks")
    status.add_argument("--json", action="store_true", dest="as_json")
    status.add_argument("task_id", nargs="?", help="show only this task")

    stats = commands.add_parser(
        "stats", help="read-only runs, failures, cycle time and cost per stage and task"
    )
    stats.add_argument("--json", action="store_true", dest="as_json")

    export = commands.add_parser(
        "export", help="write a finished task's replay fixture to <tasks_dir>/fixtures/<id>/"
    )
    export.add_argument("task_id")

    show = commands.add_parser(
        "show", help="print a task: record, brief, artifacts, questions, journal"
    )
    show.add_argument("task_id")

    tick = commands.add_parser("tick", help="decide what to dispatch")
    tick.add_argument(
        "--dry-run",
        action="store_true",
        help="print dispatch decisions without acting",
    )

    commands.add_parser("watchdog", help="run the watchdog checks and send alerts")
    commands.add_parser("daemon", help="schedule tick and watchdog from factory.yaml until stopped")
    dashboard = commands.add_parser(
        "dashboard", help="serve dashboard.html read-only until stopped"
    )
    dashboard.add_argument("--host", default=DEFAULT_HOST)
    dashboard.add_argument("--port", type=positive_int, default=DEFAULT_PORT)

    report = commands.add_parser("report", help="submit the artifact of the running stage")
    report.add_argument("task_id")
    report.add_argument("stage")
    report.add_argument("--file", required=True, type=Path, help="JSON file with the stage report")

    for name, help_text in (
        ("approve", "approve the artifact waiting at a human gate"),
        ("hold", "park a task so tick leaves it alone"),
        ("resume", "hand a held task back"),
        ("cancel", "cancel a non-terminal task"),
        ("retry", "send a failed task back to the stage that failed"),
    ):
        commands.add_parser(name, help=help_text).add_argument("task_id")

    answer = commands.add_parser("answer", help="answer a blocked task's questions")
    answer.add_argument("task_id")
    answer.add_argument("--file", required=True, type=Path, help="file with the answers")

    commands.add_parser("stop", help="halt the conveyor: tick does nothing until start")
    commands.add_parser("start", help="lift the stop set by code-factory stop")
    commands.add_parser(
        "drain", help="take no new work: tick finishes started tasks, skips the feed and new tasks"
    )
    commands.add_parser("undrain", help="lift the drain set by code-factory drain")
    commands.add_parser("unpause", help="lift the usage-limit pause now")

    gate = commands.add_parser(
        "gate", help="decide a gate the human answered with the Approve/Reject buttons in T3"
    )
    gate.add_argument("task_id")
    gate.add_argument("decision", choices=[decision.value for decision in GateDecision])
    gate.add_argument("--notes", help="what to change, in plain words (needed for reject)")

    reject = commands.add_parser("reject", help="send a task back with notes")
    reject.add_argument("task_id")
    reject.add_argument("--notes", required=True, help="appended to brief.md")
    reject.add_argument(
        "--respec",
        action="store_true",
        help="restart from the first pipeline stage (spec was wrong)",
    )

    manager = commands.add_parser("manager", help="the manager agent that stands in for the human")
    manager_commands = manager.add_subparsers(dest="manager_command", required=True)
    verdict = manager_commands.add_parser(
        "verdict", help="submit the manager's verdict for a decision"
    )
    verdict.add_argument("decision_id")
    verdict.add_argument("--file", required=True, type=Path, help="JSON file with the verdict")
    manager_commands.add_parser("run", help="start, settle and apply manager decisions")
    manager_commands.add_parser("report", help="how often the human agreed with the manager")
    manager_commands.add_parser("desk", help="create the desk thread once and print its id")

    lifecycle = commands.add_parser("lifecycle", help="inspect the stage pipeline")
    lifecycle_commands = lifecycle.add_subparsers(dest="lifecycle_command", required=True)
    lifecycle_commands.add_parser("dump", help="print the shipped default pipeline")
    lifecycle_commands.add_parser("check", help="validate the configured pipeline")
    return parser


def resolve_tasks_dir(option: Path | None) -> Path | None:
    if option is not None:
        return option
    from_env = os.environ.get(TASKS_DIR_ENV)
    return Path(from_env) if from_env else None


def customizations_dir(environ: Mapping[str, str]) -> Path | None:
    value = environ.get(CUSTOMIZATIONS_DIR_ENV)
    return Path(value) if value else None


def handle_init(operations: Operations, args: argparse.Namespace) -> int:
    result = operations.init(args.target, args.checkout.absolute())
    print(f"created {result.path}")
    if result.is_unpriced:
        print(UNPRICED_INIT_WARNING, file=sys.stderr)
    return EXIT_OK


def handle_add(operations: Operations, args: argparse.Namespace) -> int:
    brief: str | None = None
    if args.brief is not None:
        try:
            brief = args.brief.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            print(f"code-factory: cannot read brief {args.brief}: {error}", file=sys.stderr)
            return EXIT_OPERATION_ERROR
    task = operations.add(args.title, brief=brief, priority=args.priority)
    print(f"{task.id} {describe_position(task.stage, task.status)} {task.title}")
    return EXIT_OK


def gate_kind_value(task: Task, report: StatusReport) -> str | None:
    kind = waiting_gate_kind(task, report.pipelines[task.id])
    return kind.value if kind else None


def status_as_json(report: StatusReport, runner_sha: str | None) -> str:
    payload = {
        "runner_sha": runner_sha,
        "last_tick_at": report.last_tick_at.isoformat() if report.last_tick_at else None,
        "usage_pause_until": (
            report.usage_pause_until.isoformat() if report.usage_pause_until else None
        ),
        "tasks": [
            {
                "id": task.id,
                "title": task.title,
                "slug": task.slug,
                "kind": task.kind.value,
                "priority": task.priority,
                "stage": task.stage,
                "status": task.status.value,
                "resume_status": task.resume_status.value if task.resume_status else None,
                "waiting_gate_kind": gate_kind_value(task, report),
                "attempt": task.attempt,
                "created_at": task.created_at.isoformat(),
                "pr_url": task.pr_url,
                "last_error": task.last_error,
                "cost_usd": task.cost_usd,
            }
            for task in report.tasks
        ],
        "errors": [
            {
                "path": str(error.path),
                "message": error.message,
                "status": UNREADABLE_TASK_STATUS.value,
            }
            for error in report.errors
        ],
    }
    return json.dumps(payload, indent=2)


def status_as_text(report: StatusReport) -> str:
    lines = [
        f"{task.id} {describe_position(task.stage, task.status)} {task.kind} p{task.priority} "
        f"attempt {task.attempt} {task.title}"
        for task in report.tasks
    ]
    lines.extend(
        f"{error.path.name} load error ({UNREADABLE_TASK_STATUS.value}): {error.message}"
        for error in report.errors
    )
    if report.usage_pause_until:
        lines.append(f"usage pause until {report.usage_pause_until.isoformat()}")
    return "\n".join(lines)


def handle_status(operations: Operations, args: argparse.Namespace) -> int:
    report = operations.status(args.task_id)
    print(
        status_as_json(report, installed_runner_sha()) if args.as_json else status_as_text(report)
    )
    return EXIT_OK


def minutes_text(minutes: float | None) -> str:
    if minutes is None:
        return "-"
    hours, rest = divmod(round(minutes), MINUTES_PER_HOUR)
    return f"{hours}h{rest:02d}m"


def table_text(rows: list[list[str]]) -> list[str]:
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]))]
    return [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in rows
    ]


def stage_row_cells(stage: StageStats) -> list[str]:
    failures = ",".join(f"{kind.value}={count}" for kind, count in stage.failures.items())
    prompts = ",".join(digest[:SHORT_HASH_LENGTH] for digest in stage.prompt_hashes)
    return [
        stage.stage,
        str(stage.runs),
        str(stage.failed),
        f"{stage.fail_rate:.0%}",
        str(stage.tasks),
        f"{stage.runs_per_task:.1f}",
        failures or "-",
        prompts or "-",
    ]


def task_row_cells(outcome: TaskOutcome) -> list[str]:
    return [
        outcome.task_id,
        outcome.status.value,
        outcome.pr_state.value if outcome.pr_state else "-",
        minutes_text(outcome.cycle_minutes),
        minutes_text(outcome.minutes_to_pr),
        f"{outcome.cost_usd:.2f} USD",
        str(outcome.runs),
        str(outcome.human_rejects),
    ]


def stats_as_json(report: StatsReport) -> str:
    return report.model_dump_json(indent=2)


def stats_as_text(report: StatsReport) -> str:
    stage_header = [
        "stage",
        "runs",
        "fails",
        "fail rate",
        "tasks",
        "runs/task",
        "failures",
        "prompts",
    ]
    task_header = ["task", "status", "pr", "cycle", "to pr", "cost", "runs", "rejects"]
    stages = [stage_header, *(stage_row_cells(stage) for stage in report.stages)]
    tasks = [task_header, *(task_row_cells(outcome) for outcome in report.tasks)]
    lines = ["stages", *table_text(stages), "", "tasks", *table_text(tasks), "", "unreadable tasks"]
    lines.extend(report.unreadable)
    lines.extend(["", f"recurring failures (same stage and kind in >= {report.flag_after} tasks)"])
    lines.extend(
        f"{flag.stage} {flag.failure.value}: {', '.join(flag.task_ids)}"
        for flag in report.recurring
    )
    return "\n".join(lines)


def handle_stats(operations: Operations, args: argparse.Namespace) -> int:
    report = operations.stats()
    print(stats_as_json(report) if args.as_json else stats_as_text(report))
    return EXIT_OK


def handle_export(operations: Operations, args: argparse.Namespace) -> int:
    print(f"fixture written: {operations.export(args.task_id)}")
    return EXIT_OK


def format_field(value: object) -> str:
    if value is None:
        return "none"
    return json.dumps(value) if isinstance(value, dict) else str(value)


def section(name: str, text: str | None) -> str:
    return f"{name}: none" if text is None else f"{name}:\n{text.rstrip()}"


def journal_origin(entry: JournalEntry) -> str:
    if entry.from_status is None:
        return "-"
    return describe_position(entry.from_stage, entry.from_status)


def show_as_text(details: TaskDetails) -> str:
    record = details.task.model_dump(mode="json")
    journal = [
        f"{entry.at.isoformat()}  {journal_origin(entry)} -> "
        f"{describe_position(entry.to_stage, entry.to_status)}  {entry.reason}"
        for entry in details.journal
    ]
    parts = [
        "\n".join(f"{key}: {format_field(value)}" for key, value in record.items()),
        section("brief", details.artifacts.brief),
        *(
            section(f"artifact {artifact.name} ({artifact.stage})", artifact.text)
            for artifact in details.artifacts.stages
        ),
        section("questions", details.artifacts.questions),
        section("answers", details.artifacts.answers),
        "journal:\n" + "\n".join(journal),
    ]
    return "\n\n".join(parts)


def handle_show(operations: Operations, args: argparse.Namespace) -> int:
    print(show_as_text(operations.show(args.task_id)))
    return EXIT_OK


def tick_as_lines(decisions: list[DispatchDecision], errors: list[TaskLoadError]) -> list[str]:
    lines = [
        f"{d.task_id}  dispatch  {d.stage}  {d.reason}"
        if d.stage
        else f"{d.task_id}  skip  -  {d.reason}"
        for d in decisions
    ]
    lines.extend(f"{error.path.name}  skip  -  load_error: {error.message}" for error in errors)
    return lines


def handle_tick(operations: Operations, _args: argparse.Namespace) -> int:
    try:
        plan = operations.plan_tick()
    except LockHeldError:
        print("tick skipped: lock held")
        return EXIT_OK
    if plan.is_stopped:
        print(STOPPED_LINE)
        return EXIT_OK
    print("\n".join(tick_as_lines(plan.decisions, plan.errors)))
    return EXIT_OK


def handle_tick_run(tick: Tick) -> int:
    try:
        report = tick.run()
    except LockHeldError:
        print("tick skipped: lock held")
        return EXIT_OK
    if report.is_stopped:
        print(STOPPED_LINE)
        return EXIT_OK
    lines = [f"{a.task_id}  {a.event}  {a.position}" for a in report.applied]
    lines.extend(tick_as_lines(report.decisions, report.errors))
    print("\n".join(lines))
    return EXIT_OK


def handle_watchdog(watchdog: Watchdog) -> int:
    report = watchdog.run()
    delivery = report.delivery
    subject = (
        "factory.yaml invalid" if report.is_config_invalid else f"{len(report.findings)} findings"
    )
    print(
        f"watchdog: {subject}, {delivery.sent} sent, "
        f"{delivery.already_sent} already sent, {delivery.failed} failed, "
        f"{delivery.abandoned} abandoned, {delivery.undeliverable} undeliverable"
    )
    return EXIT_OPERATION_ERROR if report.is_config_invalid else EXIT_OK


def daemon_jobs(
    tick: TickConfig,
    watchdog: WatchdogConfig,
    tasks_dir: Path,
    environ: Mapping[str, str],
    manager: ManagerConfig | None = None,
) -> list[Job]:
    base_argv = (CLI_PROGRAM, "--tasks-dir", str(tasks_dir.absolute()))
    tick_every = timedelta(minutes=tick.every_minutes)
    watchdog_every = timedelta(minutes=watchdog.check_every_minutes)
    jobs = [
        Job(
            name="tick",
            argv=(*base_argv, "tick"),
            env=without_alert_token(environ),
            every=tick_every,
            timeout=timedelta(minutes=tick.timeout_minutes),
            first_delay=timedelta(),
        ),
        Job(
            name="watchdog",
            argv=(*base_argv, "watchdog"),
            env=dict(environ),
            every=watchdog_every,
            timeout=timedelta(minutes=tick.timeout_minutes + WATCHDOG_EXTRA_MINUTES),
            first_delay=watchdog_every,
        ),
    ]
    if manager is not None:
        jobs.append(
            Job(
                name="manager",
                argv=(*base_argv, "manager", "run"),
                env=without_alert_token(environ),
                every=timedelta(minutes=manager.every_minutes),
                timeout=timedelta(minutes=manager.timeout_minutes),
                first_delay=timedelta(),
            )
        )
    return jobs


def handle_dashboard(tasks_dir: Path, args: argparse.Namespace) -> int:
    try:
        serve(tasks_dir / DASHBOARD_FILE, args.host, args.port)
    except OSError as error:
        print(f"code-factory: cannot serve the dashboard: {error}", file=sys.stderr)
        return EXIT_OPERATION_ERROR
    return EXIT_OK


def handle_daemon(store: TaskStore, environ: Mapping[str, str]) -> int:
    try:
        config = store.load_config()
        tick, watchdog, manager = config.tick, config.watchdog, config.manager
    except ConfigError as error:
        logger.exception("daemon config unreadable", extra={"reason": str(error)})
        tick, watchdog, manager = TickConfig(), WatchdogConfig(), None
    jobs = daemon_jobs(tick, watchdog, store.tasks_dir, environ, manager)
    stop = threading.Event()
    try:
        with store.daemon_lock():
            previous = {
                number: signal.signal(number, lambda _signum, _frame: stop.set())
                for number in (signal.SIGTERM, signal.SIGINT)
            }
            try:
                Daemon(jobs, lambda: datetime.now(UTC), stop).run()
            finally:
                for number, handler in previous.items():
                    signal.signal(number, handler)
    except LockHeldError as error:
        print(f"daemon skipped: another daemon holds {error.lock_path}", file=sys.stderr)
        return EXIT_LOCK_HELD
    return EXIT_OK


def print_state_change(change: StateChange) -> int:
    origin = describe_position(change.from_stage, change.from_status)
    print(
        f"{change.task.id}: {origin} -> {describe_position(change.task.stage, change.task.status)}"
    )
    return EXIT_OK


def handle_approve(operations: Operations, args: argparse.Namespace) -> int:
    return print_state_change(operations.approve(args.task_id))


def handle_gate(operations: Operations, args: argparse.Namespace) -> int:
    decision = GateDecision(args.decision)
    return print_state_change(operations.gate(args.task_id, decision, args.notes or ""))


def handle_reject(operations: Operations, args: argparse.Namespace) -> int:
    return print_state_change(operations.reject(args.task_id, args.notes, args.respec))


def handle_hold(operations: Operations, args: argparse.Namespace) -> int:
    return print_state_change(operations.hold(args.task_id))


def handle_resume(operations: Operations, args: argparse.Namespace) -> int:
    return print_state_change(operations.resume(args.task_id))


def handle_cancel(operations: Operations, args: argparse.Namespace) -> int:
    return print_state_change(operations.cancel(args.task_id))


def handle_answer(operations: Operations, args: argparse.Namespace) -> int:
    try:
        text = args.file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        print(f"code-factory: cannot read answers {args.file}: {error}", file=sys.stderr)
        return EXIT_OPERATION_ERROR
    return print_state_change(operations.answer(args.task_id, text))


def handle_retry(operations: Operations, args: argparse.Namespace) -> int:
    return print_state_change(operations.retry(args.task_id))


def handle_stop(operations: Operations, _args: argparse.Namespace) -> int:
    is_new = operations.stop()
    print("stopped: tick does nothing until code-factory start" if is_new else "already stopped")
    return EXIT_OK


def handle_drain(operations: Operations, _args: argparse.Namespace) -> int:
    is_new = operations.drain()
    print(
        "draining: started tasks continue, nothing new starts until code-factory undrain"
        if is_new
        else "already draining"
    )
    return EXIT_OK


def handle_undrain(operations: Operations, _args: argparse.Namespace) -> int:
    print("undrained" if operations.undrain() else "not draining")
    return EXIT_OK


def handle_unpause(operations: Operations, _args: argparse.Namespace) -> int:
    print("usage pause cleared" if operations.unpause() else "not paused")
    return EXIT_OK


def handle_start(operations: Operations, _args: argparse.Namespace) -> int:
    print("started" if operations.start() else "not stopped")
    return EXIT_OK


def handle_report(operations: Operations, args: argparse.Namespace) -> int:
    path = operations.report(args.task_id, args.stage, args.file)
    print(f"report saved {path}")
    return EXIT_OK


def handle_manager_verdict(manager_store: ManagerStore, args: argparse.Namespace) -> int:
    if args.decision_id not in manager_store.list_run_ids():
        print(f"code-factory: no manager run for decision {args.decision_id}", file=sys.stderr)
        return EXIT_OPERATION_ERROR
    try:
        text = args.file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        print(f"code-factory: cannot read verdict {args.file}: {error}", file=sys.stderr)
        return EXIT_OPERATION_ERROR
    try:
        verdict = ManagerVerdict.model_validate_json(text)
    except ValidationError as error:
        for problem in error.errors():
            where = ".".join(str(part) for part in problem["loc"]) or "verdict"
            print(f"code-factory: invalid verdict: {where}: {problem['msg']}", file=sys.stderr)
        return EXIT_OPERATION_ERROR
    manager_store.write_verdict(args.decision_id, verdict)
    print(f"verdict saved for {args.decision_id}")
    return EXIT_OK


def handle_manager_run(runner: ManagerRunner, store: TaskStore) -> int:
    try:
        report = runner.advance(store.load_config())
    except GlobalSoulMissingError as error:
        print(f"code-factory: {error}", file=sys.stderr)
        return EXIT_OPERATION_ERROR
    print(
        f"manager: {len(report.started)} started, {len(report.settled)} settled, "
        f"{len(report.skipped)} skipped"
    )
    return EXIT_OK


def handle_manager_desk(
    operations: Operations, manager_store: ManagerStore, tasks_dir: Path
) -> int:
    try:
        thread_id = ensure_desk_thread(
            operations.store.load_config(), manager_store, operations.ide, tasks_dir
        )
    except DeskCheckoutMissingError as error:
        print(f"code-factory: {error}", file=sys.stderr)
        return EXIT_OPERATION_ERROR
    print(thread_id)
    return EXIT_OK


def handle_manager(
    operations: Operations, args: argparse.Namespace, collaborators: Collaborators | None
) -> int:
    tasks_dir = operations.store.tasks_dir
    manager_store = ManagerStore(tasks_dir, customizations_dir(os.environ))
    match args.manager_command:
        case "verdict":
            return handle_manager_verdict(manager_store, args)
        case "report":
            print(agreement_text(agreement_report(manager_store.read_records())))
            return EXIT_OK
        case "desk":
            return handle_manager_desk(operations, manager_store, tasks_dir)
        case _:
            wired = collaborators or default_collaborators(os.environ, tasks_dir)
            runner = ManagerRunner(
                operations.store,
                manager_store,
                operations,
                operations.ide,
                wired.source_control,
                operations.now,
            )
            return handle_manager_run(runner, operations.store)


def stage_label(stage: StageSpec) -> str:
    return stage.name if stage.gate is GateMode.NONE else f"{stage.name}({stage.gate.value})"


def handle_lifecycle_check(operations: Operations, _args: argparse.Namespace) -> int:
    check = operations.check_pipeline()
    source = "override" if check.is_override else "default"
    names = ", ".join(stage_label(stage) for stage in check.pipeline.stages)
    print(f"pipeline ok ({source}): {names}")
    for warning in check.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    return EXIT_OK


HANDLERS: dict[str, Callable[[Operations, argparse.Namespace], int]] = {
    "init": handle_init,
    "add": handle_add,
    "status": handle_status,
    "stats": handle_stats,
    "export": handle_export,
    "approve": handle_approve,
    "gate": handle_gate,
    "reject": handle_reject,
    "hold": handle_hold,
    "resume": handle_resume,
    "cancel": handle_cancel,
    "answer": handle_answer,
    "retry": handle_retry,
    "stop": handle_stop,
    "start": handle_start,
    "drain": handle_drain,
    "undrain": handle_undrain,
    "unpause": handle_unpause,
    "show": handle_show,
    "tick": handle_tick,
    "report": handle_report,
    "lifecycle": handle_lifecycle_check,
}


def default_collaborators(environ: Mapping[str, str], tasks_dir: Path) -> Collaborators:
    return Collaborators(
        ide=T3Client.from_environ(environ, token_file=tasks_dir / T3_TOKEN_FILE),
        code_host_for=lambda checkout: GitHubClient.from_environ(environ, checkout=checkout),
        source_control=GitClient.from_environ(environ),
        environ=environ,
        usage=CompositeUsage(
            {CLAUDE_PROVIDER: ClaudeUsageReader.from_environ(environ)},
            default_provider=CLAUDE_PROVIDER,
        ),
        gsd_version=GsdInstall.from_environ(environ).installed_version,
        runner_sha=installed_runner_sha(),
    )


def without_alert_token(environ: Mapping[str, str]) -> dict[str, str]:
    return {name: value for name, value in environ.items() if name != TELEGRAM_TOKEN_ENV}


def default_watchdog_collaborators(
    environ: Mapping[str, str], tasks_dir: Path
) -> WatchdogCollaborators:
    def notifier_for(alerts: AlertsConfig | None) -> Notifier | NoNotifier:
        if alerts is None:
            return NoNotifier("alerts not configured")
        try:
            return TelegramClient.from_environ(environ, destination=alerts.destination)
        except NotifierError as error:
            return NoNotifier(f"telegram unavailable: {error.detail}")

    def run_tick(config: FactoryConfig) -> TickRun:
        try:
            exit_code = run_attached(
                (CLI_PROGRAM, "--tasks-dir", str(tasks_dir), "tick"),
                env=without_alert_token(environ),
                timeout=config.tick.timeout_minutes * 60,
            )
        except ProcessError as error:
            return TickRun(None, str(error))
        return TickRun(exit_code, None)

    return WatchdogCollaborators(
        notifier_for=notifier_for,
        run_tick=run_tick,
        ide=T3Client.from_environ(environ, token_file=tasks_dir / T3_TOKEN_FILE),
        free_disk_mb=lambda path: shutil.disk_usage(path).free // BYTES_PER_MIB,
        runner_history=GitClient.from_environ(environ),
        runner_sha=installed_runner_sha,
        secrets=secret_values(environ),
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    ide: AgentIDE | None = None,
    collaborators: Collaborators | None = None,
    watchdog: WatchdogCollaborators | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    configure_logging()
    if args.command == "lifecycle" and args.lifecycle_command == "dump":
        print(default_pipeline_text(), end="")
        return EXIT_OK
    tasks_dir = resolve_tasks_dir(args.tasks_dir)
    if tasks_dir is None:
        print(
            f"code-factory: no task store: pass --tasks-dir or set {TASKS_DIR_ENV}",
            file=sys.stderr,
        )
        return EXIT_USAGE_ERROR
    if args.command == "dashboard":
        return handle_dashboard(tasks_dir, args)
    operations = Operations(
        TaskStore(tasks_dir, customizations_dir(os.environ)),
        now=lambda: datetime.now(UTC),
        ide=T3Client.from_environ(os.environ) if ide is None else ide,
    )
    try:
        if args.command == "tick" and not args.dry_run:
            collaborators = collaborators or default_collaborators(os.environ, tasks_dir)
            return handle_tick_run(Tick(operations.store, collaborators, operations.now))
        if args.command == "daemon":
            return handle_daemon(operations.store, os.environ)
        if args.command == "manager":
            return handle_manager(operations, args, collaborators)
        if args.command == "watchdog":
            return handle_watchdog(
                Watchdog(
                    operations.store,
                    watchdog or default_watchdog_collaborators(os.environ, tasks_dir),
                    AlertLedger(tasks_dir / ALERTS_LEDGER_FILE),
                    SavedAlerts(tasks_dir / SAVED_ALERTS_FILE),
                    operations.now,
                    ManagerStore(tasks_dir, customizations_dir(os.environ)).read_records,
                )
            )
        return HANDLERS[args.command](operations, args)
    except PipelineError as error:
        for problem in error.problems:
            print(f"code-factory: {problem}", file=sys.stderr)
        return EXIT_OPERATION_ERROR
    except (
        StoreError,
        InvalidInputError,
        IllegalTransitionError,
        AgentIDEError,
        CodeHostError,
        SourceControlError,
        UsageFormatError,
        TickRefusedError,
    ) as error:
        print(f"code-factory: {error}", file=sys.stderr)
        return EXIT_OPERATION_ERROR
