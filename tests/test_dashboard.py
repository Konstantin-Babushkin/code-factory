from dataclasses import dataclass
from datetime import timedelta

import pytest
from factories import FIXED_NOW, make_task

from code_factory.dashboard import (
    DashboardRow,
    UnreadableRow,
    duration_text,
    render_dashboard,
)
from code_factory.models import FAILED_MARK, StageKind, Task
from code_factory.status import Status

NOW = FIXED_NOW + timedelta(hours=3, minutes=5)
PR_URL = "https://github.com/o/r/pull/7"


def row(task: Task, gate_kind: StageKind | None = None) -> DashboardRow:
    return DashboardRow(task=task, gate_kind=gate_kind, entered_at=FIXED_NOW)


@dataclass(frozen=True)
class Case:
    rows: list[DashboardRow]
    present: list[str]
    absent: list[str]


CASES = {
    "empty_store": Case(
        rows=[],
        present=["no tasks", '<meta http-equiv="refresh" content="30">', "<th>time in stage</th>"],
        absent=["<script", " src="],
    ),
    "waiting_gate": Case(
        rows=[
            row(
                make_task(Status.WAITING, stage="discuss").model_copy(
                    update={"thread_id": "thread-1"}
                ),
                StageKind.AGENT,
            )
        ],
        present=[
            "<td>T-0001</td>",
            "<td>discuss</td>",
            "<td>waiting (agent)</td>",
            "<td>3h 05m</td>",
            "<td>0001 discuss · Sample task</td>",
        ],
        absent=["no tasks", FAILED_MARK],
    ),
    "failed_task": Case(
        rows=[
            row(
                make_task(
                    Status.FAILED, stage="implement", attempt=2, last_error="verify exited 2"
                ).model_copy(update={"thread_id": "thread-1"})
            )
        ],
        present=[
            '<tr class="failed">',
            "<td>failed</td>",
            "<td>2</td>",
            "<td>verify exited 2</td>",
            f"0001 implement {FAILED_MARK} · Sample task",
        ],
        absent=[],
    ),
    "done_task": Case(
        rows=[row(make_task(Status.DONE).model_copy(update={"stage": None, "pr_url": PR_URL}))],
        present=["<td>-</td>", "<td>done</td>", f'<a href="{PR_URL}">#7</a>'],
        absent=['class="failed"'],
    ),
}


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_render(case: Case) -> None:
    page = render_dashboard(case.rows, [], NOW)

    for text in case.present:
        assert text in page
    for text in case.absent:
        assert text not in page


def test_escapes_title_and_error() -> None:
    task = make_task(Status.FAILED, title="<b>x</b>", last_error='a<script>&"').model_copy(
        update={"thread_id": "thread-1", "pr_url": 'https://x/"><script>'}
    )

    page = render_dashboard([row(task)], [UnreadableRow("<i>dir</i>", "<bad>")], NOW)

    assert "<script" not in page
    assert "<b>" not in page
    assert "<i>" not in page
    assert "&lt;b&gt;x&lt;/b&gt;" in page
    assert "a&lt;script&gt;&amp;&quot;" in page
    assert "&lt;bad&gt;" in page


def test_non_http_pr_url_is_not_a_link() -> None:
    task = make_task(Status.WAITING).model_copy(update={"pr_url": "javascript:alert(1)"})

    page = render_dashboard([row(task)], [], NOW)

    assert "<a " not in page
    assert "<td>javascript:alert(1)</td>" in page


def test_unreadable_rows_listed() -> None:
    page = render_dashboard([], [UnreadableRow("T-0009-x", "task.yaml is not valid UTF-8")], NOW)

    assert "<td>T-0009-x</td><td>task.yaml is not valid UTF-8</td><td>failed</td>" in page


@pytest.mark.parametrize(
    ("delta", "text"),
    [
        (timedelta(seconds=-5), "0s"),
        (timedelta(seconds=45), "45s"),
        (timedelta(minutes=12, seconds=30), "12m"),
        (timedelta(hours=3, minutes=5), "3h 05m"),
        (timedelta(days=2, hours=4, minutes=1), "2d 4h"),
    ],
)
def test_duration_text(delta: timedelta, text: str) -> None:
    assert duration_text(delta) == text
