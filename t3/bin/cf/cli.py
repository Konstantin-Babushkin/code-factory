import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from cf import add, batch, holds, pause, repos, runs, spending
from cf.errors import CliError, ToolError, UsageError
from cf.interfaces import GitPort, SpendPort, T3Port
from cf.jsonvalue import Json, ShapeError, as_object, parse_json
from cf.model import RunDetail
from cf.usage import USAGE

DRY_RUN_POLLS = 90
DRY_RUN_POLL_SECONDS = 2.0


@dataclass(frozen=True, slots=True)
class Context:
    t3: T3Port
    git: GitPort
    spend: SpendPort
    workflows_root: Path
    repos_dir: Path
    now: Callable[[], datetime]
    read_stdin: Callable[[], str]
    sleep: Callable[[float], None]


def need_args(argv: list[str], count: int) -> None:
    if len(argv) < count:
        raise UsageError


def repo_arg(argv: list[str], count: int) -> str:
    if len(argv) < count or not repos.is_valid_repo_name(argv[0]):
        raise UsageError
    return argv[0]


def read_text_file(path: Path, what: str) -> str:
    try:
        return path.read_text()
    except (OSError, UnicodeDecodeError) as error:
        raise CliError(f"cannot read {what} {path}: {error}") from error


def read_brief_file(path: str) -> str:
    return read_text_file(Path(path), "brief")


def write_config_file(path: Path, text: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    except OSError as error:
        raise CliError(f"cannot write config {path}: {error}") from error


def cmd_add(ctx: Context, argv: list[str]) -> None:
    repo = repo_arg(argv, 2)
    config = load_repo_config(ctx, repo)
    args = add.parse_add_args(argv)
    if args.brief_source is None:
        raise CliError("--brief is required")
    brief = ctx.read_stdin() if args.brief_source == "-" else read_brief_file(args.brief_source)
    if not brief:
        raise CliError("--brief is required")
    started = ctx.t3.start_run(
        "cf", add.start_payload(args, brief, config), add.start_key(args.repo, args.title, brief)
    )
    print(f"{started.run_id}  {started.status}  {args.title}")


def load_repo_config(ctx: Context, repo: str) -> dict[str, Json]:
    cfg_path = ctx.workflows_root / "config" / "repos" / f"{repo}.json"
    if not cfg_path.exists():
        raise CliError(f"no repo config {cfg_path}")
    return as_object(parse_json(read_text_file(cfg_path, "repo config")), f"config {cfg_path}")


def wait_for_dry_run(ctx: Context, run_id: str) -> RunDetail:
    for _ in range(DRY_RUN_POLLS):
        detail = ctx.t3.show_run(run_id)
        if batch.is_ended(detail):
            return detail
        ctx.sleep(DRY_RUN_POLL_SECONDS)
    raise CliError(f"the dry run {run_id} did not end in time: cf show {run_id}")


def cmd_merge_batch(ctx: Context, argv: list[str]) -> None:
    args = batch.parse_batch_args(argv)
    all_runs = ctx.t3.list_runs(include_ended=True)
    found = [runs.find_cf_run(task_id, all_runs) for task_id in args.task_ids]
    repo = batch.single_repo(found)
    config = load_repo_config(ctx, repo)
    if any(h.repo == repo for h in holds.parse_holds(ctx.t3.store_entries(holds.HOLD_PREFIX))):
        raise CliError(f"{repo} is on hold: cf unhold {repo} first (cf status lists the holds)")
    size = batch.resolve_size(args.size, config)
    started = ctx.t3.start_run(
        batch.WORKFLOW,
        batch.batch_payload(repo, found, size, config, is_dry_run=args.is_dry_run),
        batch.batch_key(repo, args, size, ctx.now()),
    )
    if not args.is_dry_run:
        print(
            f"{started.run_id}  merge-batch {repo}: {len(found)} PRs, size {size}\n"
            f"follow it with: cf show {started.run_id}   (run `--dry-run` first to see the plan)"
        )
        return
    text, is_planned = batch.dry_run_text(wait_for_dry_run(ctx, started.run_id))
    print(text)
    if not is_planned:
        raise CliError("dry run: refused, nothing would be merged")


def cmd_ls(ctx: Context, argv: list[str]) -> None:
    is_all_requested = "--all" in argv
    listed = runs.cf_runs(
        ctx.t3.list_runs(include_ended=is_all_requested), include_ended=is_all_requested
    )
    if not listed:
        print(runs.empty_ls_message(is_all_requested=is_all_requested))
    for run in listed:
        print(runs.format_run_line(run))


def cmd_show(ctx: Context, argv: list[str]) -> None:
    need_args(argv, 1)
    detail = ctx.t3.show_run(
        runs.find_run_id(argv[0], lambda: ctx.t3.list_runs(include_ended=True))
    )
    print(runs.format_show_header(detail))
    for step in detail.steps:
        print(runs.format_step_line(step))
    if detail.result is not None:
        print(json.dumps(detail.result, indent=2))


def cmd_answer(ctx: Context, argv: list[str]) -> None:
    need_args(argv, 2)
    run_id, choice = (
        runs.find_run_id(argv[0], lambda: ctx.t3.list_runs(include_ended=True)),
        argv[1],
    )
    reason = " ".join(argv[2:]) or None
    open_asks = runs.open_ask_names(ctx.t3.show_run(run_id).steps)
    if not open_asks:
        raise CliError("no open question on that run")
    value = runs.answer_value(choice, reason)
    print(ctx.t3.answer_wait(run_id, open_asks[-1], value).strip())


def cmd_pause(ctx: Context, argv: list[str]) -> None:
    need_args(argv, 1)
    until = pause.pause_until(ctx.now(), pause.parse_pause_minutes(argv[0]))
    ctx.t3.store_set(pause.PAUSE_KEY, pause.pause_value(until, argv[1:]))
    print(f"paused until {until}")


def pause_waits(ctx: Context) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for run in runs.waiting_cf_runs(ctx.t3.list_runs(include_ended=False)):
        names = runs.open_pause_wait_names(ctx.t3.show_run(run.run_id).steps)
        found += [(run.run_id, name) for name in names]
    return found


def cmd_unpause(ctx: Context, _: list[str]) -> None:
    ctx.t3.store_delete(pause.PAUSE_KEY)
    # Runs since cf@4 wait on the pause (L57), woken one by one: a channel signal wakes only one.
    # A failure here is not an error: a waiting run re-reads the pause within 10 minutes anyway.
    try:
        waits = pause_waits(ctx)
    except ToolError as error:
        print(f"could not list runs waiting on the pause: {error}", file=sys.stderr)
        waits = []
    for run_id, name in waits:
        try:
            ctx.t3.wake_wait(run_id, name)
        except ToolError as error:
            print(f"could not wake {run_id} on {name}: {error}", file=sys.stderr)
    print(f"unpaused ({len(waits)} waiting runs woken)")


def cmd_hold(ctx: Context, argv: list[str]) -> None:
    repo = repo_arg(argv, 2)
    reason = " ".join(argv[1:])
    ctx.t3.store_set(holds.hold_key(repo), holds.hold_value(ctx.now(), reason))
    print(holds.hold_banner(repo, reason))


def cmd_unhold(ctx: Context, argv: list[str]) -> None:
    repo = repo_arg(argv, 1)
    ctx.t3.store_delete(holds.hold_key(repo))
    # Wakes the runs waiting on the hold now; without it they re-check within 10 minutes.
    try:
        ctx.t3.wake_channel("cf", "cf-hold")
    except ToolError as error:
        print(f"could not wake the runs waiting on the hold: {error}", file=sys.stderr)
    print(f"{repo} released")


def cmd_status(ctx: Context, _: list[str]) -> None:
    print(pause.format_pause_line(ctx.t3.store_entries(pause.PAUSE_KEY), ctx.now()))
    current = holds.parse_holds(ctx.t3.store_entries(holds.HOLD_PREFIX))
    print("\nholds:" if current else "\nholds: none")
    for hold in current:
        print(holds.format_hold_line(hold))


def cmd_spend(ctx: Context, argv: list[str]) -> None:
    task_ids = argv or runs.live_task_ids(ctx.t3.list_runs(include_ended=False))
    if not all(runs.is_task_id(i) for i in task_ids):
        raise UsageError
    try:
        report = ctx.spend.report(task_ids)
    except ToolError as error:
        if error.is_missing_binary:
            raise CliError("cf spend needs node on PATH") from error
        raise
    for line in spending.format_spend_lines(report, task_ids):
        print(line)


def cmd_init(ctx: Context, argv: list[str]) -> None:
    match argv:
        case [url]:
            name = repos.repo_name_from_url(url)
        case [url, name]:
            pass
        case _:
            raise UsageError
    if not repos.is_valid_repo_name(name):
        raise UsageError
    checkout = ctx.repos_dir / name
    example = ctx.workflows_root / "config.example" / "repos" / "example.json"
    cfg_path = ctx.workflows_root / "config" / "repos" / f"{name}.json"
    if not example.exists():
        raise CliError(f"cf init: no example config {example}; run make t3.deploy")
    try:
        if checkout.exists():
            print(f"checkout {checkout} exists, not cloning")
        else:
            checkout.parent.mkdir(parents=True, exist_ok=True)
            ctx.git.clone(url, checkout)
            print(f"cloned {url} to {checkout}")
        ctx.t3.add_project(checkout)
    except ToolError as error:
        raise CliError(f"cf init: {error}") from error
    print(f"t3 project {checkout} ready")
    if cfg_path.exists():
        print(f"{cfg_path} exists, kept")
        return
    config = as_object(parse_json(read_text_file(example, "example config")), f"config {example}")
    config["project"] = str(checkout)
    write_config_file(cfg_path, json.dumps(config, indent=2) + "\n")
    print(f"wrote {cfg_path}")


COMMANDS: dict[str, Callable[[Context, list[str]], None]] = {
    "init": cmd_init,
    "add": cmd_add,
    "ls": cmd_ls,
    "show": cmd_show,
    "answer": cmd_answer,
    "pause": cmd_pause,
    "unpause": cmd_unpause,
    "status": cmd_status,
    "spend": cmd_spend,
    "merge-batch": cmd_merge_batch,
    "hold": cmd_hold,
    "unhold": cmd_unhold,
}


def main(ctx: Context, argv: list[str]) -> int:
    if not argv or argv[0] not in COMMANDS:
        print(USAGE, file=sys.stderr)
        return 1
    try:
        COMMANDS[argv[0]](ctx, argv[1:])
    except UsageError:
        print(USAGE, file=sys.stderr)
        return 1
    except (CliError, ToolError, ShapeError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0
