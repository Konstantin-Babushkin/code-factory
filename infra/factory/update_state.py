"""Reads cf run state through the `t3` CLI for update.sh (L31, L52).

update.sh pipes this file into `python3 -` inside the factory container, so it is stdlib only and
needs no image change. Every failure exits non-zero: update.sh treats that as not quiet / pause
unreadable and does not restart.
"""

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

PAUSE_KEY = "cf/pause"
CF_WORKFLOW = "cf"


class MalformedT3Output(Exception):
    def __init__(self, field: str, problem: str) -> None:
        super().__init__(f"{field}: {problem}")


@dataclass(frozen=True)
class WorkflowRun:
    run_id: str
    workflow: str
    status: str
    detail: str


@dataclass(frozen=True)
class PauseRecord:
    until_text: str
    until: datetime
    reason: str | None


def is_busy(run: WorkflowRun) -> bool:
    if run.workflow != CF_WORKFLOW:
        return False
    # A cf run is busy while a code step runs or while it waits on an agent turn: a restart would
    # cut either short. Runs waiting on a person, a PR or a sleep replay after the restart (L51).
    # ASSUMPTION: T3 reports an agent wait as status "waiting" with detail "agent <step>".
    return run.status == "running" or (run.status == "waiting" and run.detail.startswith("agent "))


def busy_line(runs: Sequence[WorkflowRun]) -> str:
    busy_ids = [run.run_id for run in runs if is_busy(run)]
    return "busy: " + " ".join(busy_ids) if busy_ids else "quiet"


# The global pause makes every agent call sleep before its turn, so with it set the busy set only
# shrinks. none = no live pause; "ours <until>" = the reason is ours, with its expiry; other =
# anyone else's. With several live rows the last one decides.
def pause_line(records: Sequence[PauseRecord], own_reason: str, now: datetime) -> str:
    line = "none"
    for record in records:
        if record.until <= now:
            continue
        line = f"ours {record.until_text}" if record.reason == own_reason else "other"
    return line


def as_list(value: object, what: str) -> list[object]:
    if not isinstance(value, list):
        raise MalformedT3Output(what, "expected a list")
    return value


def as_object(value: object, what: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise MalformedT3Output(what, "expected an object")
    return {str(key): item for key, item in value.items()}


def as_text(value: object, what: str) -> str:
    if not isinstance(value, str):
        raise MalformedT3Output(what, "expected a string")
    return value


def parse_runs(raw: str) -> list[WorkflowRun]:
    runs: list[WorkflowRun] = []
    for item in as_list(json.loads(raw), "workflow list"):
        row = as_object(item, "workflow run")
        detail = row.get("detail")
        runs.append(
            WorkflowRun(
                run_id=as_text(row.get("runId"), "runId"),
                workflow=as_text(row.get("workflow"), "workflow"),
                status=as_text(row.get("status"), "status"),
                detail="" if detail is None else as_text(detail, "detail"),
            )
        )
    return runs


def parse_pause_records(raw: str) -> list[PauseRecord]:
    records: list[PauseRecord] = []
    for item in as_list(json.loads(raw), "store list"):
        row = as_object(item, "store row")
        if as_text(row.get("key"), "key") != PAUSE_KEY:
            continue
        value = as_object(row.get("value"), "pause value")
        until_text = as_text(value.get("until"), "until")
        until = datetime.fromisoformat(until_text.replace("Z", "+00:00"))
        if until.tzinfo is None:
            raise MalformedT3Output("until", "no timezone")
        reason = value.get("reason")
        records.append(
            PauseRecord(
                until_text=until_text,
                until=until,
                reason=None if reason is None else as_text(reason, "reason"),
            )
        )
    return records


def run_t3(args: Sequence[str]) -> str:
    result = subprocess.run(
        ["t3", *args],
        check=True,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    return result.stdout


def read_busy_line() -> str:
    return busy_line(parse_runs(run_t3(["workflow", "list", "--json"])))


def read_pause_line(own_reason: str) -> str:
    records = parse_pause_records(run_t3(["workflow", "store", "list", PAUSE_KEY, "--json"]))
    return pause_line(records, own_reason, datetime.now(UTC))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="update_state")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("busy-runs", help="print `quiet` or `busy: <run ids>`")
    pause = commands.add_parser("pause-state", help="print `none`, `ours <until>` or `other`")
    pause.add_argument("reason", help="the pause reason that counts as ours")
    return parser


def main(argv: Sequence[str]) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "busy-runs":
            print(read_busy_line())
        else:
            print(read_pause_line(args.reason))
    except (
        subprocess.CalledProcessError,
        OSError,
        json.JSONDecodeError,
        ValueError,
        MalformedT3Output,
    ) as error:
        print(f"update_state {args.command}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
