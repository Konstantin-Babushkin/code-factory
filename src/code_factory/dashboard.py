import html
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from code_factory.dashboard_script import SCRIPT
from code_factory.lifecycle import UNREADABLE_TASK_STATUS, is_failed, is_finished
from code_factory.models import StageKind, Task, thread_title

COLUMNS = ("id", "stage", "status", "time in stage", "attempt", "last error", "thread", "PR")
NO_STAGE = "-"
PR_NUMBER = re.compile(r"/pull/(\d+)/?$")
LINK_SCHEMES = ("http://", "https://")
STYLE = (
    "body{font-family:system-ui,sans-serif;margin:16px;color:#222;background:#fff}"
    "table{border-collapse:collapse;width:100%}"
    "th,td{border:1px solid #ccc;padding:4px 8px;text-align:left;vertical-align:top}"
    "th{background:#f3f3f3;cursor:pointer}"
    ".failed td{background:#fdecea}"
)


@dataclass(frozen=True)
class DashboardRow:
    task: Task
    gate_kind: StageKind | None
    entered_at: datetime


@dataclass(frozen=True)
class UnreadableRow:
    name: str
    message: str


def render_dashboard(
    rows: Sequence[DashboardRow], unreadable: Sequence[UnreadableRow], now: datetime
) -> str:
    body = [
        f"<p>rendered at {_escape(now.astimezone(UTC).isoformat())}</p>",
        _task_table(rows, now),
    ]
    if unreadable:
        body.append(_unreadable_table(unreadable))
    return (
        '<!doctype html>\n<html><head><meta charset="utf-8">'
        "<title>code-factory tasks</title>"
        f"<style>{STYLE}</style></head><body>"
        "<h1>code-factory tasks</h1>"
        '<p><label><input type="checkbox" id="hide-finished"> hide finished</label></p>'
        f'<div id="view">{"".join(body)}</div>'
        f"<script>{SCRIPT}</script></body></html>\n"
    )


def duration_text(delta: timedelta) -> str:
    seconds = max(0, int(delta.total_seconds()))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, seconds = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m"
    return f"{seconds}s"


def status_text(row: DashboardRow) -> str:
    status = row.task.status.value
    return f"{status} ({row.gate_kind.value})" if row.gate_kind else status


def thread_text(task: Task) -> str:
    if task.thread_id is None:
        return ""
    label = task.stage or task.status.value
    return thread_title(task.id, label, task.title, is_failed=is_failed(task))


def pr_cell(url: str | None) -> str:
    if url is None:
        return "<td></td>"
    if not url.startswith(LINK_SCHEMES):
        return _cell(url)
    number = PR_NUMBER.search(url)
    text = f"#{number.group(1)}" if number else url
    return f'<td><a href="{_escape(url)}">{_escape(text)}</a></td>'


def _task_table(rows: Sequence[DashboardRow], now: datetime) -> str:
    header = "".join(f"<th>{name}</th>" for name in COLUMNS)
    lines = [_task_row(row, now) for row in rows] or [
        f'<tr><td colspan="{len(COLUMNS)}">no tasks</td></tr>'
    ]
    return f'<table id="tasks"><tr>{header}</tr>{"".join(lines)}</table>'


def _task_row(row: DashboardRow, now: datetime) -> str:
    task = row.task
    cells = (
        _cell(task.id),
        _cell(task.stage or NO_STAGE),
        _cell(status_text(row)),
        _sorted_cell(duration_text(now - row.entered_at), now - row.entered_at),
        _cell(str(task.attempt)),
        _cell(task.last_error or ""),
        _cell(thread_text(task)),
        pr_cell(task.pr_url),
    )
    classes = "task failed" if is_failed(task) else "task"
    done = " data-finished" if is_finished(task) else ""
    return f'<tr class="{classes}"{done}>{"".join(cells)}</tr>'


def _unreadable_table(unreadable: Sequence[UnreadableRow]) -> str:
    lines = "".join(
        f"<tr>{_cell(item.name)}{_cell(item.message)}{_cell(UNREADABLE_TASK_STATUS.value)}</tr>"
        for item in unreadable
    )
    return (
        "<h2>unreadable</h2><table><tr><th>task dir</th><th>error</th><th>status</th></tr>"
        f"{lines}</table>"
    )


def _sorted_cell(text: str, delta: timedelta) -> str:
    return f'<td data-sort="{max(0, int(delta.total_seconds()))}">{_escape(text)}</td>'


def _cell(text: str) -> str:
    return f"<td>{_escape(text)}</td>"


def _escape(text: str) -> str:
    return html.escape(text, quote=True)
