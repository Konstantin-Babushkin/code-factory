import hashlib
from dataclasses import dataclass
from datetime import datetime

from cf import runs
from cf.errors import CliError, UsageError
from cf.jsonvalue import Json, as_object, optional_int, required_str
from cf.model import Run, RunDetail

DEFAULT_BATCH_SIZE = 10
WORKFLOW = "cf-merge-batch"
ENDED_STATUSES = runs.ENDED_STATUSES


@dataclass(frozen=True, slots=True)
class BatchArgs:
    task_ids: tuple[str, ...]
    size: int | None
    is_dry_run: bool


def parse_size(text: str) -> int:
    try:
        size = int(text)
    except ValueError as error:
        raise CliError(f"--size needs a whole number, got {text!r}") from error
    if size < 1:
        raise CliError("--size must be at least 1")
    return size


def parse_batch_args(argv: list[str]) -> BatchArgs:
    rest = list(argv)
    size: int | None = None
    is_dry_run = False
    task_ids: list[str] = []
    while rest:
        word = rest.pop(0)
        if word == "--dry-run":
            is_dry_run = True
        elif word == "--size":
            if not rest:
                raise UsageError
            size = parse_size(rest.pop(0))
        elif word.startswith("--"):
            raise CliError(f"unknown flag {word}")
        elif runs.is_task_id(word):
            task_ids.append(word)
        else:
            raise CliError(f"{word} is not a task id (T-NNNN)")
    if not task_ids:
        raise UsageError
    repeated = sorted({i for i in task_ids if task_ids.count(i) > 1})
    if repeated:
        raise CliError(f"task listed twice: {', '.join(repeated)}")
    return BatchArgs(tuple(task_ids), size, is_dry_run)


def resolve_size(flag: int | None, config: dict[str, Json]) -> int:
    if flag is not None:
        return flag
    block = config.get("mergeBatch")
    if block is None:
        return DEFAULT_BATCH_SIZE
    configured = optional_int(as_object(block, "mergeBatch"), "size")
    if configured is None:
        return DEFAULT_BATCH_SIZE
    if configured < 1:
        raise CliError("mergeBatch.size in the repo config must be at least 1")
    return configured


def task_of(run: Run) -> dict[str, Json]:
    task_id, _, title = run.title.partition(" ")
    return {"id": task_id, "title": title}


def single_repo(found: list[Run]) -> str:
    repos = {run.repo for run in found}
    if None in repos:
        raise CliError("a task has no repo tag: cannot tell which repo to merge in")
    if len(repos) > 1:
        names = ", ".join(sorted(str(r) for r in repos))
        raise CliError(f"tasks of different repos ({names}): one batch is one repo")
    return str(repos.pop())


REQUIRED_CONFIG = ("project", "baseRef", "mergeMethod")
NESTED_CONFIG = {
    "runtime": ("enabled",),
    "postMerge": ("command", "timeoutMinutes"),
    "mergeBatch": ("size", "ignoreWorkflows", "deployTimeoutMinutes"),
}


def pick(obj: dict[str, Json], keys: tuple[str, ...]) -> dict[str, Json]:
    return {key: obj[key] for key in keys if key in obj}


# Only what the run reads: the workflow decodes its payload, and a key it does not name is noise.
def batch_config(config: dict[str, Json]) -> dict[str, Json]:
    picked = pick(config, REQUIRED_CONFIG)
    for key in REQUIRED_CONFIG:
        required_str(picked, key)
    for key, fields in NESTED_CONFIG.items():
        if key in config:
            picked[key] = pick(as_object(config[key], key), fields)
    return picked


def batch_payload(
    repo: str, found: list[Run], size: int, config: dict[str, Json], *, is_dry_run: bool
) -> Json:
    return {
        "repo": repo,
        "tasks": [task_of(run) for run in found],
        "size": size,
        "config": batch_config(config),
        "isDryRun": is_dry_run,
    }


def batch_key(repo: str, args: BatchArgs, size: int, now: datetime) -> str:
    ids = ",".join(args.task_ids)
    digest = hashlib.sha256(f"{repo}\n{ids}\n{size}\n{args.is_dry_run}".encode()).hexdigest()[:12]
    return f"cf-merge-batch/{repo}/{digest}/{now.strftime('%Y%m%dT%H%M')}"


def is_ended(detail: RunDetail) -> bool:
    return detail.run.status in ENDED_STATUSES


def dry_run_text(detail: RunDetail) -> tuple[str, bool]:
    if detail.run.status == "completed" and isinstance(detail.result, str):
        return detail.result, True
    return detail.run.detail or f"the dry run ended {detail.run.status}", False
