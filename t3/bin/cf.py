#!/usr/bin/env python3
"""cf — code-factory on T3 workflows. A thin CLI over `t3 workflow`.
Reads repo configs from $CF_WORKFLOWS/config/repos (default ~/.t3/workflows).

  cf add <repo> "<title>" (--brief FILE | --brief -) [--id T-NNNN] [--set key=json ...]
  cf ls [--all]                    tasks (cf runs), newest first
  cf show <run|T-NNNN>             one task: steps and result
  cf answer <run|T-NNNN> <choice> [reason]   answer the open question:
      merge / changes / close, approve / revise, retry / stop
  cf pause <minutes> [reason] | cf unpause | cf status   (unpause wakes cf@4 runs waiting on the
      pause at once; cf@2/cf@3 runs sleep out their timer)
  cf spend [T-NNNN ...]            USD spent today and by each task (default: live tasks), from the
      Claude transcripts, the numbers the `budgetUsd` limits use (other providers are not priced)
  cf init <repo-url> [<name>]      new repo: clone to /factory/repos/<name> ($CF_REPOS),
      `t3 project add`, write config/repos/<name>.json from config.example; safe to re-run
  cf hold <repo> "<reason>" | cf unhold <repo>   new cf@3 runs of <repo> wait while it is held
      (a failed post-merge live test sets the hold itself); status lists holds
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

ROOT = Path(os.environ.get("CF_WORKFLOWS", Path.home() / ".t3" / "workflows"))


def t3(*args: str) -> str:
    out = subprocess.run(["t3", "workflow", *args], capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"t3 workflow {args[0]} failed: {out.stderr.strip() or out.stdout.strip()}")
    return out.stdout


def runs() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = json.loads(t3("list", "--json"))
    return rows


def find_run(ref: str) -> str:
    if not ref.startswith("T-"):
        return ref
    for r in runs():
        if r.get("workflow") == "cf" and str(r.get("title") or "").startswith(ref + " "):
            return str(r["runId"])
    sys.exit(f"no cf run for {ref}")


def cmd_add(argv: list[str]) -> None:
    if len(argv) < 2:
        sys.exit(__doc__)
    repo, title, rest = argv[0], argv[1], argv[2:]
    cfg_path = ROOT / "config" / "repos" / f"{repo}.json"
    if not cfg_path.exists():
        sys.exit(f"no repo config {cfg_path}")
    config = json.loads(cfg_path.read_text())
    config.pop("debt", None)
    brief, task_id = None, None
    while rest:
        flag = rest.pop(0)
        if flag == "--brief":
            src = rest.pop(0)
            brief = sys.stdin.read() if src == "-" else Path(src).read_text()
        elif flag == "--id":
            task_id = rest.pop(0)
        elif flag == "--set":
            key, _, value = rest.pop(0).partition("=")
            config[key] = json.loads(value)
        else:
            sys.exit(f"unknown flag {flag}")
    if not brief:
        sys.exit("--brief is required")
    payload = {"repo": repo, "title": title, "brief": brief, "config": config}
    if task_id:
        payload["id"] = task_id
    digest = hashlib.sha256(f"{repo}\n{title}\n{brief}".encode()).hexdigest()[:12]
    out = json.loads(
        t3("start", "cf", "--input", json.dumps(payload), "--key", f"cf/{repo}/{digest}/", "--json")
    )
    run = out["run"]
    print(f"{run['runId']}  {run['status']}  {title}")


def cmd_ls(argv: list[str]) -> None:
    rows = [r for r in runs() if r.get("workflow") == "cf"]
    if "--all" not in argv:
        rows = [
            r
            for r in rows
            if r.get("status") not in ("completed", "stopped", "cancelled", "skipped")
        ]
    for r in rows:
        rid = r.get("runId")
        print(
            f"{rid}  v{r.get('version', '?')}  {r.get('status', '')!s:9}  "
            f"{str(r.get('detail') or '')[:28]:28}  {r.get('title', '')}"
        )


def cmd_show(argv: list[str]) -> None:
    d = json.loads(t3("show", find_run(argv[0]), "--json"))
    r = d["run"]
    print(f"{r['title']}  [{r['status']}]  {r.get('detail') or ''}")
    for s in d["steps"]:
        print(f"  {s.get('status', ''):10} {s.get('kind', ''):6} {s.get('name')}")
    if r.get("result") is not None:
        print(json.dumps(r["result"], indent=2))


def cmd_answer(argv: list[str]) -> None:
    run_id, choice = find_run(argv[0]), argv[1]
    reason = " ".join(argv[2:]) or None
    d = json.loads(t3("show", run_id, "--json"))
    open_asks = [
        s["name"] for s in d["steps"] if s.get("kind") == "ask" and s.get("status") == "running"
    ]
    if not open_asks:
        sys.exit("no open question on that run")
    value = {"choice": choice, **({"reason": reason} if reason else {})}
    print(t3("signal", json.dumps(value), "--run", run_id, "--wait", open_asks[-1]).strip())


def cmd_pause(argv: list[str]) -> None:
    minutes = int(argv[0])
    until = (datetime.now(UTC) + timedelta(minutes=minutes)).isoformat()
    value = {"until": until, "reason": " ".join(argv[1:]) or "manual"}
    t3("store", "set", "cf/pause", json.dumps(value))
    print(f"paused until {until}")


PAUSE_WAIT = re.compile(r"/pause-wait-\d+$")


def pause_waits() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for r in runs():
        if r.get("workflow") != "cf" or r.get("status") != "waiting":
            continue
        run_id = str(r["runId"])
        for s in json.loads(t3("show", run_id, "--json"))["steps"]:
            is_open_wait = s.get("kind") == "wait" and s.get("status") == "running"
            if is_open_wait and PAUSE_WAIT.search(s["name"]):
                found.append((run_id, str(s["name"])))
    return found


def cmd_unpause(_: list[str]) -> None:
    t3("store", "delete", "cf/pause")
    # cf@4 runs wait on the pause (L57) and are woken one by one: a channel signal wakes only one.
    # A failure here is not an error: a waiting run re-reads the pause within 10 minutes anyway.
    try:
        waits = pause_waits()
    except SystemExit as e:
        print(f"could not list runs waiting on the pause: {e}", file=sys.stderr)
        waits = []
    for run_id, name in waits:
        subprocess.run(
            ["t3", "workflow", "signal", "null", "--run", run_id, "--wait", name],
            capture_output=True,
            text=True,
        )
    print(f"unpaused ({len(waits)} waiting runs woken)")


REPO_NAME = re.compile(r"^[A-Za-z0-9._-]+$")
HOLD_PREFIX = "cf/hold/"


def repo_arg(argv: list[str], count: int) -> str:
    if len(argv) < count or not REPO_NAME.match(argv[0]):
        sys.exit(__doc__)
    return argv[0]


def cmd_hold(argv: list[str]) -> None:
    repo = repo_arg(argv, 2)
    reason = " ".join(argv[1:])
    value = {
        "since": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "reason": reason,
        "pr": None,
        "revertPr": None,
        "runId": None,
    }
    t3("store", "set", f"{HOLD_PREFIX}{repo}", json.dumps(value))
    print(f"{repo} on hold: {reason}")


def cmd_unhold(argv: list[str]) -> None:
    repo = repo_arg(argv, 1)
    t3("store", "delete", f"{HOLD_PREFIX}{repo}")
    # Wakes the runs waiting on the hold now; without it they re-check within 10 minutes.
    subprocess.run(
        ["t3", "workflow", "signal", "null", "--workflow", "cf", "--channel", "cf-hold"],
        capture_output=True,
        text=True,
    )
    print(f"{repo} released")


def holds() -> list[tuple[str, dict[str, object]]]:
    rows = json.loads(t3("store", "list", HOLD_PREFIX, "--json"))
    return [(row["key"].removeprefix(HOLD_PREFIX), row["value"]) for row in rows]


def cmd_status(_: list[str]) -> None:
    print(t3("store", "list", "cf/").strip() or "(store empty)")
    rows = holds()
    print("\nholds:" if rows else "\nholds: none")
    for repo, h in rows:
        print(
            f"  {repo}  since {h.get('since')}  {h.get('reason')}  "
            f"pr={h.get('pr')}  revert={h.get('revertPr')}"
        )


TASK_ID = re.compile(r"^[A-Z]-\d+$")
ENDED = ("completed", "stopped", "cancelled", "skipped")


def live_task_ids() -> list[str]:
    ids = [
        str(r.get("title") or "").split(" ")[0]
        for r in runs()
        if r.get("workflow") == "cf" and r.get("status") not in ENDED
    ]
    return sorted(i for i in ids if TASK_ID.match(i))


def cmd_spend(argv: list[str]) -> None:
    ids = argv or live_task_ids()
    if not all(TASK_ID.match(i) for i in ids):
        sys.exit(__doc__)
    script = ROOT / "lib" / "spend-cli.ts"
    try:
        out = subprocess.run(
            ["node", str(script), str(ROOT / "config"), *ids], capture_output=True, text=True
        )
    except FileNotFoundError:
        sys.exit("cf spend needs node on PATH")
    if out.returncode != 0:
        sys.exit(f"spend failed: {out.stderr.strip() or out.stdout.strip()}")
    data = json.loads(out.stdout)
    tasks = cast(dict[str, float], data["tasks"])
    print(f"today ({data['timeZone']}): ${cast(float, data['dayUsd']):.2f}")
    for task_id in ids:
        print(f"  {task_id}  ${tasks[task_id]:.2f}")
    unknown = cast(list[str], data["unknownModels"])
    if unknown:
        print(f"unpriced models counted at the dearest known price: {', '.join(unknown)}")


def repo_name_from_url(url: str) -> str:
    return re.split(r"[/:]", url.rstrip("/").removesuffix(".git"))[-1]


def run_step(step: str, argv: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(argv, capture_output=True, text=True)
    except FileNotFoundError:
        sys.exit(f"cf init: {step} failed: {argv[0]} not on PATH")


def cmd_init(argv: list[str]) -> None:
    if not 1 <= len(argv) <= 2:
        sys.exit(__doc__)
    url = argv[0]
    name = argv[1] if len(argv) == 2 else repo_name_from_url(url)
    if not REPO_NAME.match(name):
        sys.exit(__doc__)
    checkout = Path(os.environ.get("CF_REPOS", "/factory/repos")) / name
    example = ROOT / "config.example" / "repos" / "example.json"
    cfg_path = ROOT / "config" / "repos" / f"{name}.json"
    if not example.exists():
        sys.exit(f"cf init: no example config {example}; run make t3.deploy")
    if checkout.exists():
        print(f"checkout {checkout} exists, not cloning")
    else:
        checkout.parent.mkdir(parents=True, exist_ok=True)
        clone = run_step("git clone", ["git", "clone", url, str(checkout)])
        if clone.returncode != 0:
            sys.exit(f"cf init: git clone failed: {clone.stderr.strip() or clone.stdout.strip()}")
        print(f"cloned {url} to {checkout}")
    added = run_step("t3 project add", ["t3", "project", "add", str(checkout)])
    if added.returncode != 0 and "ProjectAlreadyExistsError" not in added.stdout + added.stderr:
        sys.exit(f"cf init: t3 project add failed: {added.stderr.strip() or added.stdout.strip()}")
    print(f"t3 project {checkout} ready")
    if cfg_path.exists():
        print(f"{cfg_path} exists, kept")
        return
    config = json.loads(example.read_text())
    config["project"] = str(checkout)
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(config, indent=2) + "\n")
    print(f"wrote {cfg_path}")


COMMANDS = {
    "init": cmd_init,
    "add": cmd_add,
    "ls": cmd_ls,
    "show": cmd_show,
    "answer": cmd_answer,
    "pause": cmd_pause,
    "unpause": cmd_unpause,
    "status": cmd_status,
    "spend": cmd_spend,
    "hold": cmd_hold,
    "unhold": cmd_unhold,
}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]](sys.argv[2:])
