import argparse
import json
import os
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from code_factory.operations import InvalidInputError, Operations, StatusReport
from code_factory.task_store import StoreError, TaskStore

TASKS_DIR_ENV = "CODE_FACTORY_TASKS_DIR"
EXIT_OK = 0
EXIT_OPERATION_ERROR = 1
EXIT_USAGE_ERROR = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="code-factory")
    parser.add_argument("--tasks-dir", type=Path, help=f"task store path (env {TASKS_DIR_ENV})")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="create factory.yaml in the task store")
    init.add_argument("--target", required=True, help="target repo URL")

    add = commands.add_parser("add", help="queue a new task")
    add.add_argument("title")

    status = commands.add_parser("status", help="list tasks")
    status.add_argument("--json", action="store_true", dest="as_json")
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
    task = operations.add(args.title)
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
    report = operations.status()
    print(status_as_json(report) if args.as_json else status_as_text(report))
    return EXIT_OK


HANDLERS: dict[str, Callable[[Operations, argparse.Namespace], int]] = {
    "init": handle_init,
    "add": handle_add,
    "status": handle_status,
}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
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
    except (StoreError, InvalidInputError) as error:
        print(f"code-factory: {error}", file=sys.stderr)
        return EXIT_OPERATION_ERROR
