import hashlib
from dataclasses import dataclass, field

from cf.errors import CliError, UsageError
from cf.jsonvalue import Json, parse_json


@dataclass(frozen=True, slots=True)
class AddArgs:
    repo: str
    title: str
    brief_source: str | None = None
    task_id: str | None = None
    overrides: tuple[tuple[str, Json], ...] = field(default_factory=tuple)


def parse_override(value: str) -> tuple[str, Json]:
    key, has_equals, raw = value.partition("=")
    if not key or not has_equals:
        raise CliError("--set needs key=json")
    if key == "debt":
        raise CliError("--set cannot override debt")
    return key, parse_json(raw)


def parse_add_args(argv: list[str]) -> AddArgs:
    match argv:
        case [repo, title, *rest]:
            pass
        case _:
            raise UsageError
    brief_source: str | None = None
    task_id: str | None = None
    overrides: list[tuple[str, Json]] = []
    while rest:
        flag = rest.pop(0)
        if flag not in ("--brief", "--id", "--set"):
            raise CliError(f"unknown flag {flag}")
        if not rest:
            raise UsageError
        value = rest.pop(0)
        if flag == "--brief":
            brief_source = value
        elif flag == "--id":
            task_id = value
        else:
            overrides.append(parse_override(value))
    return AddArgs(repo, title, brief_source, task_id, tuple(overrides))


def start_payload(args: AddArgs, brief: str, config: dict[str, Json]) -> Json:
    config = {k: v for k, v in config.items() if k != "debt"}
    config.update(args.overrides)
    payload: dict[str, Json] = {
        "repo": args.repo,
        "title": args.title,
        "brief": brief,
        "config": config,
    }
    if args.task_id:
        payload["id"] = args.task_id
    return payload


def start_key(repo: str, title: str, brief: str) -> str:
    digest = hashlib.sha256(f"{repo}\n{title}\n{brief}".encode()).hexdigest()[:12]
    return f"cf/{repo}/{digest}/"
