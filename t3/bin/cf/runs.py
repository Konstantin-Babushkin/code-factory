import re
from collections.abc import Callable

from cf.errors import CliError
from cf.jsonvalue import Json
from cf.model import Run, RunDetail, Step

ENDED_STATUSES = ("completed", "stopped", "cancelled", "skipped")
PAUSE_WAIT = re.compile(r"/pause-wait-\d+$")
TASK_ID = re.compile(r"[A-Z]-\d+")
REPO_COLUMN_WIDTH = 16


def find_run_id(ref: str, list_runs: Callable[[], list[Run]]) -> str:
    if not ref.startswith("T-"):
        return ref
    for run in list_runs():
        if run.workflow == "cf" and run.title.startswith(ref + " "):
            return run.run_id
    raise CliError(f"no cf run for {ref}")


def find_cf_run(ref: str, runs: list[Run]) -> Run:
    for run in runs:
        if run.workflow == "cf" and run.title.startswith(ref + " "):
            return run
    raise CliError(f"no cf run for {ref}")


def cf_runs(runs: list[Run], *, include_ended: bool) -> list[Run]:
    cf = [run for run in runs if run.workflow == "cf"]
    return cf if include_ended else [run for run in cf if run.status not in ENDED_STATUSES]


def empty_ls_message(*, is_all_requested: bool) -> str:
    if is_all_requested:
        return "no cf runs"
    return "no live cf runs (use --all to include ended runs)"


def format_run_line(run: Run) -> str:
    version = "?" if run.version is None else run.version
    repo = run.repo or "-"
    return (
        f"{run.run_id}  v{version}  {repo:{REPO_COLUMN_WIDTH}}  {run.status:9}  "
        f"{(run.detail or '')[:28]:28}  {run.title}"
    )


def format_show_header(detail: RunDetail) -> str:
    run = detail.run
    return f"{run.title}  [{run.status}]  {run.detail or ''}"


def format_step_line(step: Step) -> str:
    return f"  {step.status:10} {step.kind:6} {step.name}"


def open_ask_names(steps: tuple[Step, ...]) -> list[str]:
    return [s.name for s in steps if s.kind == "ask" and s.status == "running"]


def open_pause_wait_names(steps: tuple[Step, ...]) -> list[str]:
    return [
        s.name
        for s in steps
        if s.kind == "wait" and s.status == "running" and PAUSE_WAIT.search(s.name)
    ]


def waiting_cf_runs(runs: list[Run]) -> list[Run]:
    return [run for run in runs if run.workflow == "cf" and run.status == "waiting"]


def answer_value(choice: str, reason: str | None) -> Json:
    return {"choice": choice, **({"reason": reason} if reason else {})}


def is_task_id(text: str) -> bool:
    return TASK_ID.fullmatch(text) is not None


def live_task_ids(runs: list[Run]) -> list[str]:
    ids = [
        run.title.split(" ")[0]
        for run in runs
        if run.workflow == "cf" and run.status not in ENDED_STATUSES
    ]
    return sorted(i for i in ids if is_task_id(i))
