#!/usr/bin/env python3
"""Render a PR walkthrough JSON into one self-contained offline HTML page.

Page: context (why / what / how), before / after (bullets + flow), proofs with a
readiness verdict, changed-file tree with optional notes, animated step views.

Usage:
  render.py --data <out>/<n>.json [--lang ru] [--out PATH] [--diff PATH]

<out> is `.pr-walkthroughs/` in the main checkout of the current repo (shared by
every worktree). Language: --lang > $PR_WALKTHROUGH_LANG > <out>/config.json
{"lang": ".."} > "en"; strings live in ../ui/<lang>.json. Diff: --diff >
<out>/<n>.diff > `gh pr diff <n>` (saved there). Exits 1 listing the problems
when the data is invalid.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import TypedDict, cast

HERE = Path(__file__).resolve().parent
UI_DIR = HERE.parent / "ui"
COL_W, ROW_H = 250, 120
NODE_W, NODE_H = 200, 64
BAR_PX = 60
FLOW_W, FLOW_H, FLOW_GAP = 300, 34, 22
MIN_FLOW = 2
STATUSES = ("pass", "claimed", "missing", "fail")
TONES = (None, "bad", "good")
LIMITS = {
    "bullets": 3,
    "bullet": 70,
    "note": 100,
    "flow": 5,
    "step": 40,
    "claim": 70,
    "by": 110,
    "views": 4,
    "nodes": 6,
    "sub": 90,
    "tour": 160,
    "summary": 200,
}

E = html.escape


class Meta(TypedDict, total=False):
    number: int
    title: str
    url: str
    base: str
    head: str
    stats: str
    summary: str


class Context(TypedDict, total=False):
    why: list[str]
    what: list[str]
    how: list[str]


class FlowStep(TypedDict, total=False):
    text: str
    tone: str


class Side(TypedDict, total=False):
    bullets: list[str]
    flow: list[FlowStep]


class BeforeAfter(TypedDict, total=False):
    before: Side
    after: Side


class Proof(TypedDict, total=False):
    claim: str
    by: str
    status: str
    url: str


class FileRef(TypedDict, total=False):
    path: str
    line: int


class Node(TypedDict, total=False):
    id: str
    title: str
    sub: str
    col: int
    row: int
    files: list[FileRef]


Edge = TypedDict("Edge", {"from": str, "to": str, "label": str}, total=False)


class TourStep(TypedDict, total=False):
    node: str
    text: str


class View(TypedDict, total=False):
    id: str
    label: str
    color: str
    nodes: list[Node]
    edges: list[Edge]
    tour: list[TourStep]


class Walkthrough(TypedDict, total=False):
    meta: Meta
    context: Context
    before_after: BeforeAfter
    proofs: list[Proof]
    notes: dict[str, str]
    views: list[View]


class PageFile(TypedDict):
    url: str
    label: str


class PageNode(TypedDict):
    id: str
    title: str
    sub: str
    x: int
    y: int
    files: list[PageFile]


class PageView(TypedDict):
    id: str
    label: str
    color: str
    nodes: list[PageNode]
    edges: list[Edge]
    tour: list[TourStep]


type Tree = dict[str, Tree | str]


@dataclass(frozen=True)
class TreeContext:
    stats: dict[str, tuple[int, int]]
    top: int
    notes: dict[str, str]
    url: str


def out_dir() -> Path:
    """`.pr-walkthroughs/` of the main checkout, so every worktree shares pages and config."""
    try:
        common = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except OSError, subprocess.CalledProcessError:
        return Path(".pr-walkthroughs")
    return Path(common).parent / ".pr-walkthroughs"


def resolve_lang(cli: str | None, base: Path) -> str:
    if cli:
        return cli
    if os.environ.get("PR_WALKTHROUGH_LANG"):
        return os.environ["PR_WALKTHROUGH_LANG"]
    cfg = base / "config.json"
    if cfg.is_file():
        return str(json.loads(cfg.read_text()).get("lang", "en"))
    return "en"


def load_ui(lang: str) -> dict[str, str]:
    path = UI_DIR / f"{lang}.json"
    if not path.is_file():
        path = UI_DIR / "en.json"
    strings: dict[str, str] = json.loads(path.read_text())
    return strings


def diff_url(pr_url: str, path: str, line: int | None = None) -> str:
    anchor = hashlib.sha256(path.encode()).hexdigest()
    return f"{pr_url}/files#diff-{anchor}" + (f"R{line}" if line else "")


def verdict(proofs: list[Proof]) -> str:
    """no proofs or any missing/fail -> no; any claimed -> check; all pass -> ok."""
    seen = {p.get("status") for p in proofs}
    if not proofs or seen & {"missing", "fail"}:
        return "no"
    return "check" if "claimed" in seen else "ok"


# ---------- diff ----------


def load_diff(arg: Path | None, base: Path, number: object) -> str:
    path = arg or base / f"{number}.diff"
    if not path.is_file():
        text = subprocess.run(
            ["gh", "pr", "diff", str(number)], check=True, capture_output=True, text=True
        ).stdout
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return path.read_text()


def diff_stats(text: str) -> dict[str, tuple[int, int]]:
    """path -> (added lines, deleted lines)."""
    stats: dict[str, list[int]] = {}
    cur: list[int] | None = None
    for line in text.splitlines():
        if line.startswith("diff --git "):
            cur = stats.setdefault(line.split(" b/", 1)[1], [0, 0])
        elif cur is None or line.startswith(("--- ", "+++ ")):
            continue
        elif line.startswith("+"):
            cur[0] += 1
        elif line.startswith("-"):
            cur[1] += 1
    return {p: (a, d) for p, (a, d) in stats.items()}


# ---------- validation ----------


def _bullets(where: str, items: list[str]) -> list[str]:
    errs = []
    if not 1 <= len(items) <= LIMITS["bullets"]:
        errs.append(f"{where}: need 1-{LIMITS['bullets']} bullets")
    errs += [
        f"{where}: bullet > {LIMITS['bullet']} chars" for b in items if len(b) > LIMITS["bullet"]
    ]
    return errs


def _check_meta(data: Walkthrough) -> list[str]:
    meta = data.get("meta", {})
    errs = [f"meta.{k} missing" for k in ("title", "url", "number") if not meta.get(k)]
    if len(meta.get("summary", "")) > LIMITS["summary"]:
        errs.append(f"meta.summary > {LIMITS['summary']} chars")
    ctx = data.get("context", {})
    errs += _bullets("context.why", ctx.get("why", []))
    errs += _bullets("context.what", ctx.get("what", []))
    errs += _bullets("context.how", ctx.get("how", []))
    return errs


def _check_before_after(data: Walkthrough) -> list[str]:
    errs = []
    ba = data.get("before_after", {})
    for side, part in (("before", ba.get("before", {})), ("after", ba.get("after", {}))):
        errs += _bullets(f"before_after.{side}", part.get("bullets", []))
        flow = part.get("flow", [])
        if not MIN_FLOW <= len(flow) <= LIMITS["flow"]:
            errs.append(f"before_after.{side}: need {MIN_FLOW}-{LIMITS['flow']} flow steps")
        errs += [
            f"before_after.{side}: flow step > {LIMITS['step']} chars"
            for st in flow
            if len(st.get("text", "")) > LIMITS["step"]
        ]
        errs += [
            f"before_after.{side}: tone must be bad|good"
            for st in flow
            if st.get("tone") not in TONES
        ]
    return errs


def _check_proofs(data: Walkthrough) -> list[str]:
    if not isinstance(data.get("proofs"), list):
        return ["proofs missing (use [] if there are none: the page then says not ready)"]
    errs = []
    for i, proof in enumerate(data["proofs"]):
        if proof.get("status") not in STATUSES:
            errs.append(f"proofs[{i}]: status must be one of {STATUSES}")
        for key in ("claim", "by"):
            if not proof.get(key):
                errs.append(f"proofs[{i}]: {key} missing")
            elif len(proof[key]) > LIMITS[key]:
                errs.append(f"proofs[{i}]: {key} > {LIMITS[key]} chars")
    return errs


def _check_notes(data: Walkthrough, paths: set[str]) -> list[str]:
    errs = []
    for path, note in data.get("notes", {}).items():
        if path not in paths:
            errs.append(f"notes: '{path}' not in PR diff")
        elif len(note) > LIMITS["note"]:
            errs.append(f"notes: '{path}' > {LIMITS['note']} chars")
    return errs


def _check_view(view: View) -> list[str]:
    vid = view.get("id", "?")
    nodes = view.get("nodes", [])
    errs = [f"{vid}: node {i} has no id" for i, n in enumerate(nodes) if not n.get("id")]
    ids = [n.get("id") for n in nodes]
    if len(ids) != len(set(ids)):
        errs.append(f"{vid}: duplicate node ids")
    if not 1 <= len(ids) <= LIMITS["nodes"]:
        errs.append(f"{vid}: need 1-{LIMITS['nodes']} nodes")
    cells = [(n.get("col"), n.get("row")) for n in nodes]
    if len(cells) != len(set(cells)):
        errs.append(f"{vid}: two nodes share a col/row cell")
    errs += [
        f"{vid}.{n.get('id')}: sub > {LIMITS['sub']} chars"
        for n in nodes
        if len(n.get("sub", "")) > LIMITS["sub"]
    ]
    errs += [
        f"{vid}: edge {end} '{e.get(end)}' not a node"
        for e in view.get("edges", [])
        for end in ("from", "to")
        if e.get(end) not in ids
    ]
    tour = view.get("tour", [])
    if not tour:
        errs.append(f"{vid}: empty tour")
    errs += [
        f"{vid}: tour node '{t.get('node')}' not a node" for t in tour if t.get("node") not in ids
    ]
    errs += [
        f"{vid}: tour text > {LIMITS['tour']} chars"
        for t in tour
        if len(t.get("text", "")) > LIMITS["tour"]
    ]
    return errs


def validate(data: Walkthrough, paths: set[str]) -> list[str]:
    try:
        return _validate(data, paths)
    except (AttributeError, KeyError, TypeError) as exc:
        return [f"malformed JSON shape: {type(exc).__name__}: {exc}"]


def _validate(data: Walkthrough, paths: set[str]) -> list[str]:
    errs = _check_meta(data) + _check_before_after(data) + _check_proofs(data)
    errs += _check_notes(data, paths)
    views = data.get("views", [])
    if not 1 <= len(views) <= LIMITS["views"]:
        errs.append(f"need 1-{LIMITS['views']} views")
    for view in views:
        errs += _check_view(view)
    return errs


# ---------- html pieces ----------


def _section(title: str, body: str) -> str:
    return f"<section><h2>{title}</h2>{body}</section>"


def _list(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{E(b)}</li>" for b in items) + "</ul>"


def context_html(ctx: Context, ui: dict[str, str]) -> str:
    cols = "".join(
        f'<div class="ctx ctx-{k}"><h3>{ui[k]}</h3>{_list(ctx[k])}</div>'
        for k in ("why", "what", "how")
    )
    return _section(ui["context"], f'<div class="ctxgrid">{cols}</div>')


def flow_svg(steps: list[FlowStep]) -> str:
    mid = FLOW_W / 2
    total = len(steps) * FLOW_H + (len(steps) - 1) * FLOW_GAP
    parts = []
    for i, st in enumerate(steps):
        y = i * (FLOW_H + FLOW_GAP)
        tone = st.get("tone") or "n"
        parts.append(
            f'<rect class="fb {tone}" x="1" y="{y + 1}" width="{FLOW_W - 2}" '
            f'height="{FLOW_H}" rx="6"/><text class="ft {tone}" x="{mid}" '
            f'y="{y + FLOW_H / 2 + 5}" text-anchor="middle">{E(st["text"])}</text>'
        )
        if i < len(steps) - 1:
            top, tip = y + FLOW_H + 3, y + FLOW_H + FLOW_GAP - 2
            parts.append(
                f'<line class="fa" x1="{mid}" y1="{top}" x2="{mid}" y2="{tip - 4}"/>'
                f'<path class="fah" d="M{mid - 5} {tip - 6}L{mid} {tip}L{mid + 5} {tip - 6}z"/>'
            )
    size = f'viewBox="0 0 {FLOW_W} {total + 2}" width="{FLOW_W}" height="{total + 2}"'
    return f'<svg class="flow" {size} role="img">{"".join(parts)}</svg>'


def before_after_html(ba: BeforeAfter, ui: dict[str, str]) -> str:
    cols = "".join(
        f'<div class="bacard bacard-{k}"><h3>{ui[k]}</h3>'
        f"{_list(ba[k]['bullets'])}{flow_svg(ba[k]['flow'])}</div>"
        for k in ("before", "after")
    )
    return _section(ui["ba"], f'<div class="bagrid">{cols}</div>')


def _link(url: str, text: str, cls: str) -> str:
    return f'<a class="{cls}" href="{E(url)}" target="_blank" rel="noreferrer">{text}</a>'


def proofs_html(proofs: list[Proof], ui: dict[str, str]) -> str:
    rows = []
    for p in proofs:
        by = _link(p["url"], f"{E(p['by'])} ↗", "pb") if p.get("url") else E(p["by"])
        rows.append(
            f'<div class="pf"><span class="pst {p["status"]}">{ui["s_" + p["status"]]}</span>'
            f'<span class="pc">{E(p["claim"])}</span><span class="pb">{by}</span></div>'
        )
    v = verdict(proofs)
    body = f'<div class="verdict {v}">{ui["v_" + v]}</div><div class="pfs">{"".join(rows)}</div>'
    return _section(ui["proofs"], body)


def _tree(paths: list[str]) -> Tree:
    root: Tree = {}
    for path in paths:
        node = root
        *dirs, name = path.split("/")
        for d in dirs:
            child = node.setdefault(d + "/", {})
            assert isinstance(child, dict), f"{path}: a file and a dir share a name"
            node = child
        node[name] = path
    return root


def _file_row(label: str, path: str, ctx: TreeContext) -> str:
    add, rem = ctx.stats[path]
    w_add, w_rem = (round(BAR_PX * n / ctx.top) for n in (add, rem))
    note = ctx.notes.get(path, "")
    bar = f'<i class="ba" style="width:{w_add}px"></i><i class="bd" style="width:{w_rem}px"></i>'
    return (
        _link(diff_url(ctx.url, path), E(label), "fn")
        + f'<span class="ch"><b class="a">+{add}</b><b class="d">&minus;{rem}</b>'
        + f'<i class="bar">{bar}</i></span>'
        + (f'<span class="nt">{E(note)}</span>' if note else "")
    )


def _tree_rows(node: Tree, depth: int, ctx: TreeContext) -> list[str]:
    out = []
    for key in sorted(node, key=lambda k: (not isinstance(node[k], dict), k)):
        val, label = node[key], key
        while isinstance(val, dict) and len(val) == 1:
            sub, only = next(iter(val.items()))
            if not isinstance(only, dict):
                break
            label, val = label + sub, only
        pad = f' style="--d:{depth}"'
        if isinstance(val, dict):
            out.append(f'<div class="tr dir"{pad}>{E(label)}</div>')
            out += _tree_rows(val, depth + 1, ctx)
        else:
            out.append(f'<div class="tr file"{pad}>{_file_row(label, val, ctx)}</div>')
    return out


def tree_html(stats: dict[str, tuple[int, int]], data: Walkthrough, ui: dict[str, str]) -> str:
    top = max((a + d for a, d in stats.values()), default=1) or 1
    ctx = TreeContext(stats, top, data.get("notes", {}), data["meta"]["url"])
    rows = _tree_rows(_tree(sorted(stats)), 0, ctx)
    return _section(ui["changes"], f'<div class="tree">{"".join(rows)}</div>')


def _page_file(url: str, ref: FileRef) -> PageFile:
    line = ref.get("line")
    label = ref["path"].rsplit("/", 1)[-1] + (f":{line}" if line else "")
    return {"url": diff_url(url, ref["path"], line), "label": label}


def _page_node(url: str, node: Node) -> PageNode:
    return {
        "id": node["id"],
        "title": node.get("title", ""),
        "sub": node.get("sub", ""),
        "x": node.get("col", 0) * COL_W,
        "y": node.get("row", 0) * ROW_H,
        "files": [_page_file(url, f) for f in node.get("files", [])],
    }


def prepare_views(data: Walkthrough) -> list[PageView]:
    url = data["meta"]["url"]
    return [
        {
            "id": view["id"],
            "label": view.get("label", view["id"]),
            "color": view.get("color", "#2f855a"),
            "nodes": [_page_node(url, n) for n in view["nodes"]],
            "edges": view.get("edges", []),
            "tour": view["tour"],
        }
        for view in data["views"]
    ]


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")


def render(data: Walkthrough, stats: dict[str, tuple[int, int]], lang: str) -> str:
    meta, ui = data["meta"], load_ui(lang)
    sections = [
        context_html(data["context"], ui),
        before_after_html(data["before_after"], ui),
        proofs_html(data["proofs"], ui),
        tree_html(stats, data, ui),
    ]
    summary = f'<p class="summary">{E(meta["summary"])}</p>' if meta.get("summary") else ""
    js = (HERE / "page.js").read_text().replace("%NW%", str(NODE_W)).replace("%NH%", str(NODE_H))
    return Template((HERE / "page.html").read_text()).substitute(
        lang=E(lang),
        number=E(str(meta["number"])),
        css=(HERE / "page.css").read_text(),
        title=E(meta["title"]),
        base=E(meta.get("base", "")),
        head=E(meta.get("head", "")),
        stats=E(meta.get("stats", "")),
        url=E(meta["url"]),
        open=ui["open"],
        summary=summary,
        sections="\n".join(sections),
        steps=ui["steps"],
        views=_json(prepare_views(data)),
        ui=_json(ui),
        js=js,
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--lang")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--diff", type=Path)
    args = ap.parse_args()
    base = out_dir()
    raw: object = json.loads(args.data.read_text())
    if not isinstance(raw, dict):
        print("INVALID:\n  top level must be a JSON object", file=sys.stderr)
        return 1
    data = cast("Walkthrough", raw)
    stats = diff_stats(load_diff(args.diff, base, data.get("meta", {}).get("number")))
    errs = validate(data, set(stats))
    if errs:
        print("INVALID:\n  " + "\n  ".join(errs), file=sys.stderr)
        return 1
    lang = resolve_lang(args.lang, base)
    out = args.out or base / f"{data['meta']['number']}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(data, stats, lang))
    print(f"OK lang={lang} -> file://{out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
