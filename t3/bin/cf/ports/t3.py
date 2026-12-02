import json
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

from cf.errors import (
    MISSING_BINARY_EXIT_CODE,
    TIMEOUT_EXIT_CODE,
    T3Error,
    first_line,
    timed_out_detail,
)
from cf.jsonvalue import (
    Json,
    ShapeError,
    as_list,
    as_object,
    optional_int,
    optional_str,
    parse_json,
    required_str,
)
from cf.model import Run, RunDetail, StartedRun, Step, StoreEntry

PROJECT_EXISTS_MARKER = "ProjectAlreadyExistsError"
T3_TIMEOUT_SECONDS = 60.0
# t3 caps every run list at its newest 500 rows, and cf-tg alone starts a run a minute.
# Live runs are few, so one query per live status sees them all; ended cf runs come by tag.
LIVE_STATUSES = ("running", "waiting", "paused")
CF_TAG = "cf"


def parse_repo(obj: dict[str, Json]) -> str | None:
    raw_tags = obj.get("tags")
    if raw_tags is None:
        return None
    tags: list[str] = []
    for tag in as_list(raw_tags, "tags"):
        if not isinstance(tag, str):
            raise ShapeError("tag is not a string")
        tags.append(tag)
    if tags[:1] != ["cf"] or len(tags) == 1:
        return None
    return tags[1]


def parse_run(raw: Json) -> Run:
    obj = as_object(raw, "run")
    return Run(
        run_id=required_str(obj, "runId"),
        workflow=optional_str(obj, "workflow") or "",
        version=optional_int(obj, "version"),
        title=optional_str(obj, "title") or "",
        status=optional_str(obj, "status") or "",
        detail=optional_str(obj, "detail"),
        repo=parse_repo(obj),
        started_at=optional_str(obj, "startedAt") or "",
    )


def parse_step(raw: Json) -> Step:
    obj = as_object(raw, "step")
    return Step(
        name=required_str(obj, "name"),
        kind=optional_str(obj, "kind") or "",
        status=optional_str(obj, "status") or "",
    )


def parse_runs(text: str) -> list[Run]:
    return [parse_run(row) for row in as_list(parse_json(text), "run list")]


def newest_first(batches: list[list[Run]]) -> list[Run]:
    unique = {run.run_id: run for batch in batches for run in batch}
    return sorted(unique.values(), key=lambda run: run.started_at, reverse=True)


def parse_run_detail(text: str) -> RunDetail:
    obj = as_object(parse_json(text), "run detail")
    run_obj = as_object(obj.get("run"), "run")
    steps = tuple(parse_step(s) for s in as_list(obj.get("steps"), "steps"))
    return RunDetail(run=parse_run(run_obj), steps=steps, result=run_obj.get("result"))


def parse_started(text: str) -> StartedRun:
    run_obj = as_object(as_object(parse_json(text), "start output").get("run"), "run")
    return StartedRun(
        run_id=required_str(run_obj, "runId"), status=optional_str(run_obj, "status") or ""
    )


def parse_store_entries(text: str) -> list[StoreEntry]:
    entries: list[StoreEntry] = []
    for row in as_list(parse_json(text), "store list"):
        obj = as_object(row, "store entry")
        entries.append(StoreEntry(key=required_str(obj, "key"), value=obj.get("value")))
    return entries


class T3Cli:
    def __init__(self, binary: str = "t3", timeout_seconds: float = T3_TIMEOUT_SECONDS) -> None:
        self._binary = binary
        self._timeout_seconds = timeout_seconds

    def list_runs(self, *, include_ended: bool) -> list[Run]:
        batches = [self._list_where("--status", status) for status in LIVE_STATUSES]
        if include_ended:
            batches.append(self._list_where("--tag", CF_TAG))
        return newest_first(batches)

    def _list_where(self, flag: str, value: str) -> list[Run]:
        return self._parsed("list", self._workflow("list", flag, value, "--json"), parse_runs)

    def show_run(self, run_id: str) -> RunDetail:
        return self._parsed("show", self._workflow("show", run_id, "--json"), parse_run_detail)

    def start_run(self, workflow: str, payload: Json, key: str) -> StartedRun:
        out = self._workflow(
            "start", workflow, "--input", json.dumps(payload), "--key", key, "--json"
        )
        return self._parsed("start", out, parse_started)

    def answer_wait(self, run_id: str, wait_name: str, value: Json) -> str:
        return self._workflow("signal", json.dumps(value), "--run", run_id, "--wait", wait_name)

    def wake_wait(self, run_id: str, wait_name: str) -> None:
        self._workflow("signal", "null", "--run", run_id, "--wait", wait_name)

    def wake_channel(self, workflow: str, channel: str) -> None:
        self._workflow("signal", "null", "--workflow", workflow, "--channel", channel)

    def store_set(self, key: str, value: Json) -> None:
        self._workflow("store", "set", key, json.dumps(value))

    def store_delete(self, key: str) -> None:
        self._workflow("store", "delete", key)

    def store_entries(self, prefix: str) -> list[StoreEntry]:
        return self._parsed(
            "store", self._workflow("store", "list", prefix, "--json"), parse_store_entries
        )

    def add_project(self, checkout: Path) -> bool:
        command = "t3 project add"
        out = self._execute(command, ["project", "add", str(checkout)])
        if out.returncode == 0:
            return True
        if PROJECT_EXISTS_MARKER in out.stdout + out.stderr:
            return False
        raise T3Error(command, out.returncode, first_line(out.stderr) or first_line(out.stdout))

    def _workflow(self, *args: str) -> str:
        command = f"t3 workflow {args[0]}"
        out = self._execute(command, ["workflow", *args])
        if out.returncode != 0:
            raise T3Error(command, out.returncode, first_line(out.stderr) or first_line(out.stdout))
        return out.stdout

    def _execute(self, command: str, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                [self._binary, *args],
                capture_output=True,
                text=True,
                check=False,
                timeout=self._timeout_seconds,
            )
        except subprocess.TimeoutExpired as error:
            raise T3Error(
                command, TIMEOUT_EXIT_CODE, timed_out_detail(self._timeout_seconds)
            ) from error
        except FileNotFoundError as error:
            raise T3Error(
                command,
                MISSING_BINARY_EXIT_CODE,
                f"{self._binary} not on PATH",
                is_missing_binary=True,
            ) from error

    def _parsed[T](self, subcommand: str, text: str, parse: Callable[[str], T]) -> T:
        try:
            return parse(text)
        except ShapeError as error:
            raise T3Error(f"t3 workflow {subcommand}", 0, f"unexpected output: {error}") from error
