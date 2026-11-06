import argparse
import json
import logging
import os
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from code_factory.lifecycle import IllegalTransitionError
from code_factory.models import Gate
from code_factory.operations import (
    DEFAULT_PRIORITY,
    InvalidInputError,
    Operations,
    StateChange,
    StatusReport,
    TaskDetails,
    TickPlan,
)
from code_factory.task_store import LockHeldError, StoreError, TaskStore

TASKS_DIR_ENV = "CODE_FACTORY_TASKS_DIR"
EXIT_OK = 0
EXIT_OPERATION_ERROR = 1
EXIT_USAGE_ERROR = 2
LOG_FIELDS = ("task_id", "from_state", "to_state", "reason", "decision", "stage", "attempt")


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "at": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": record.getMessage(),
        }
        payload.update({f: getattr(record, f) for f in LOG_FIELDS if hasattr(record, f)})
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

    add = commands.add_parser("add", help="queue a new task")
    add.add_argument("title")
    add.add_argument("--brief", type=Path, help="file with the task brief")
    add.add_argument("--priority", type=positive_int, default=DEFAULT_PRIORITY, help="1 is highest")
    add.add_argument("--gate", type=Gate, choices=list(Gate), help="default: gate_default")

    status = commands.add_parser("status", help="list tasks")
    status.add_argument("--json", action="store_true", dest="as_json")
    status.add_argument("task_id", nargs="?", help="show only this task")

    show = commands.add_parser("show", help="print a task: record, brief, spec, verdict, journal")
    show.add_argument("task_id")

    tick = commands.add_parser("tick", help="decide what to dispatch")
    tick.add_argument(
        "--dry-run",
        action="store_true",
        required=True,
        help="print dispatch decisions without acting; the only mode in M1",
    )

    for name, help_text in (
        ("approve", "approve a spec awaiting approval"),
        ("hold", "park a task so tick leaves it alone"),
        ("resume", "hand a held task back"),
        ("cancel", "cancel a non-terminal task"),
    ):
        commands.add_parser(name, help=help_text).add_argument("task_id")

    reject = commands.add_parser("reject", help="send a task back with notes")
    reject.add_argument("task_id")
    reject.add_argument("--notes", required=True, help="appended to brief.md")
    reject.add_argument(
        "--respec", action="store_true", help="from awaiting_review: back to queued, spec was wrong"
    )
    return parser


def resolve_tasks_dir(option: Path | None) -> Path | None:
    if option is not None:
        return option
    from_env = os.environ.get(TASKS_DIR_ENV)
    return Path(from_env) if from_env else None


def handle_init(operations: Operations, args: argparse.Namespace) -> int:
    path = operations.init(args.target)
    print(f"created {path}")
    return EXIT_OK


def handle_add(operations: Operations, args: argparse.Namespace) -> int:
    brief: str | None = None
    if args.brief is not None:
        try:
            brief = args.brief.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            print(f"code-factory: cannot read brief {args.brief}: {error}", file=sys.stderr)
            return EXIT_OPERATION_ERROR
    task = operations.add(args.title, brief=brief, priority=args.priority, gate=args.gate)
    print(f"{task.id} {task.state} {task.title}")
    return EXIT_OK


def status_as_json(report: StatusReport) -> str:
    payload = {
        "tasks": [
            {
                "id": task.id,
                "title": task.title,
                "slug": task.slug,
                "kind": task.kind.value,
                "priority": task.priority,
                "gate": task.gate.value,
                "state": task.state.value,
                "resume_state": task.resume_state.value if task.resume_state else None,
                "attempt": task.attempt,
                "created_at": task.created_at.isoformat(),
                "pr_url": task.pr_url,
                "last_error": task.last_error,
                "cost_usd": task.cost_usd,
            }
            for task in report.tasks
        ],
        "errors": [{"path": str(error.path), "message": error.message} for error in report.errors],
    }
    return json.dumps(payload, indent=2)


def status_as_text(report: StatusReport) -> str:
    lines = [
        f"{task.id} {task.state} {task.kind} p{task.priority} attempt {task.attempt} {task.title}"
        for task in report.tasks
    ]
    lines.extend(f"{error.path.name} load error: {error.message}" for error in report.errors)
    return "\n".join(lines)


def handle_status(operations: Operations, args: argparse.Namespace) -> int:
    report = operations.status(args.task_id)
    print(status_as_json(report) if args.as_json else status_as_text(report))
    return EXIT_OK


def format_field(value: object) -> str:
    if value is None:
        return "none"
    return json.dumps(value) if isinstance(value, dict) else str(value)


def section(name: str, text: str | None) -> str:
    return f"{name}: none" if text is None else f"{name}:\n{text.rstrip()}"


def show_as_text(details: TaskDetails) -> str:
    record = details.task.model_dump(mode="json")
    journal = [
        f"{entry.at.isoformat()}  {entry.from_state or '-'} -> {entry.to_state}  {entry.reason}"
        for entry in details.journal
    ]
    parts = [
        "\n".join(f"{key}: {format_field(value)}" for key, value in record.items()),
        section("brief", details.artifacts.brief),
        section("spec", details.artifacts.spec),
        section("verdict", details.artifacts.verdict),
        "journal:\n" + "\n".join(journal),
    ]
    return "\n\n".join(parts)


def handle_show(operations: Operations, args: argparse.Namespace) -> int:
    print(show_as_text(operations.show(args.task_id)))
    return EXIT_OK


def tick_as_lines(plan: TickPlan) -> list[str]:
    lines = [
        f"{d.task_id}  dispatch  {d.stage}  {d.reason}"
        if d.stage
        else f"{d.task_id}  skip  -  {d.reason}"
        for d in plan.decisions
    ]
    lines.extend(
        f"{error.path.name}  skip  -  load_error: {error.message}" for error in plan.errors
    )
    return lines


def handle_tick(operations: Operations, _args: argparse.Namespace) -> int:
    try:
        plan = operations.plan_tick()
    except LockHeldError:
        print("tick skipped: lock held")
        return EXIT_OK
    print("\n".join(tick_as_lines(plan)))
    return EXIT_OK


def print_state_change(change: StateChange) -> int:
    print(f"{change.task.id}: {change.from_state} -> {change.task.state}")
    return EXIT_OK


def handle_approve(operations: Operations, args: argparse.Namespace) -> int:
    return print_state_change(operations.approve(args.task_id))


def handle_reject(operations: Operations, args: argparse.Namespace) -> int:
    return print_state_change(operations.reject(args.task_id, args.notes, args.respec))


def handle_hold(operations: Operations, args: argparse.Namespace) -> int:
    return print_state_change(operations.hold(args.task_id))


def handle_resume(operations: Operations, args: argparse.Namespace) -> int:
    return print_state_change(operations.resume(args.task_id))


def handle_cancel(operations: Operations, args: argparse.Namespace) -> int:
    return print_state_change(operations.cancel(args.task_id))


HANDLERS: dict[str, Callable[[Operations, argparse.Namespace], int]] = {
    "init": handle_init,
    "add": handle_add,
    "status": handle_status,
    "approve": handle_approve,
    "reject": handle_reject,
    "hold": handle_hold,
    "resume": handle_resume,
    "cancel": handle_cancel,
    "show": handle_show,
    "tick": handle_tick,
}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging()
    tasks_dir = resolve_tasks_dir(args.tasks_dir)
    if tasks_dir is None:
        print(
            f"code-factory: no task store: pass --tasks-dir or set {TASKS_DIR_ENV}",
            file=sys.stderr,
        )
        return EXIT_USAGE_ERROR
    operations = Operations(TaskStore(tasks_dir), now=lambda: datetime.now(UTC))
    try:
        return HANDLERS[args.command](operations, args)
    except (StoreError, InvalidInputError, IllegalTransitionError) as error:
        print(f"code-factory: {error}", file=sys.stderr)
        return EXIT_OPERATION_ERROR
