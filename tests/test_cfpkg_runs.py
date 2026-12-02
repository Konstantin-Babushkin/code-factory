import pytest
from cf.errors import CliError
from cf.model import Run, Step
from cf.runs import (
    answer_value,
    cf_runs,
    find_run_id,
    format_run_line,
    format_step_line,
    is_task_id,
    live_task_ids,
    open_ask_names,
    open_pause_wait_names,
    waiting_cf_runs,
)


def run(
    run_id: str,
    title: str = "",
    *,
    workflow: str = "cf",
    status: str = "running",
    version: int | None = 4,
    detail: str | None = None,
    repo: str | None = None,
) -> Run:
    return Run(run_id, workflow, version, title, status, detail, repo)


def step(name: str, kind: str = "wait", status: str = "running") -> Step:
    return Step(name, kind, status)


RUNS = [
    run("r1", "T-0108 YOLO"),
    run("r2", "T-0108 older twin", status="completed"),
    run("r3", "T-01080 other", status="waiting"),
    run("r4", "T-0110 limits", workflow="cf-watch"),
    run("r5", "T-0111 limits", status="stopped"),
]


@pytest.mark.parametrize(
    ("ref", "expected"),
    [
        ("abc123", "abc123"),
        ("T-0108", "r1"),
        ("T-01080", "r3"),
        ("T-0111", "r5"),
    ],
)
def test_a_task_ref_resolves_to_the_first_cf_run_with_that_title_prefix(
    ref: str, expected: str
) -> None:
    assert find_run_id(ref, lambda: RUNS) == expected


def test_a_run_id_is_used_as_given_without_listing_runs() -> None:
    def must_not_list() -> list[Run]:
        raise AssertionError

    assert find_run_id("e0558db5", must_not_list) == "e0558db5"


@pytest.mark.parametrize("ref", ["T-0110", "T-0999", "T-010"])
def test_an_unknown_task_ref_is_an_error_naming_it(ref: str) -> None:
    with pytest.raises(CliError, match=f"no cf run for {ref}"):
        find_run_id(ref, lambda: RUNS)


def test_ls_hides_ended_runs_and_other_workflows_unless_all() -> None:
    assert [r.run_id for r in cf_runs(RUNS, include_ended=False)] == ["r1", "r3"]
    assert [r.run_id for r in cf_runs(RUNS, include_ended=True)] == ["r1", "r2", "r3", "r5"]


@pytest.mark.parametrize("status", ["completed", "stopped", "cancelled", "skipped"])
def test_every_ended_status_is_hidden_from_ls(status: str) -> None:
    assert cf_runs([run("x", status=status)], include_ended=False) == []


def test_a_run_line_pads_status_and_detail_and_cuts_a_long_detail() -> None:
    line = format_run_line(
        run("rid", "T-1 title", status="waiting", detail="agent " + "x" * 40, repo="code-factory")
    )
    assert line == f"rid  v4  {'code-factory':16}  waiting    {'agent ' + 'x' * 22}  T-1 title"


def test_a_run_line_without_version_or_detail() -> None:
    assert (
        format_run_line(run("rid", "t", version=None))
        == f"rid  v?  {'-':16}  running    {'':28}  t"
    )


def test_a_run_line_shows_a_repo_name_longer_than_the_column_in_full() -> None:
    line = format_run_line(run("rid", "t", repo="a-very-long-repository-name"))
    assert line == f"rid  v4  a-very-long-repository-name  running    {'':28}  t"


def test_a_step_line_pads_status_and_kind() -> None:
    assert format_step_line(step("implement", "agent", "completed")) == (
        "  completed  agent  implement"
    )


def test_open_questions_are_ask_steps_still_running() -> None:
    steps = (
        step("human-1", "ask", "completed"),
        step("human-2", "ask"),
        step("wait-1", "wait"),
        step("human-3", "ask"),
    )
    assert open_ask_names(steps) == ["human-2", "human-3"]


def test_open_pause_waits_are_running_wait_steps_named_pause_wait_n() -> None:
    steps = (
        step("slot-impl-1/wait"),
        step("review-1-1/pause-wait-1"),
        step("implement/pause-wait-12"),
        step("implement/pause-wait-2", status="completed"),
        step("implement/pause-wait-3", kind="step"),
        step("implement/pause-wait-x"),
        step("implement/pause-wait-4/more"),
    )
    assert open_pause_wait_names(steps) == ["review-1-1/pause-wait-1", "implement/pause-wait-12"]


def test_only_waiting_cf_runs_can_wait_on_the_pause() -> None:
    runs = [
        run("a", status="waiting"),
        run("b", status="running"),
        run("c", status="waiting", workflow="cf-watch"),
    ]
    assert [r.run_id for r in waiting_cf_runs(runs)] == ["a"]


def test_live_tasks_are_unended_cf_runs_with_a_task_id_title_sorted() -> None:
    runs = [
        run("a", "T-0110 b"),
        run("b", "T-0108 a", status="waiting"),
        run("c", "T-0107 done", status="completed"),
        run("d", "cf-watch trigger", workflow="cf-watch"),
        run("e", "no id here"),
        run("f", "T-0109"),
        run("g", " T-0111 leading space"),
        run("h", ""),
    ]
    assert live_task_ids(runs) == ["T-0108", "T-0109", "T-0110"]


@pytest.mark.parametrize(
    ("text", "is_valid"),
    [
        ("T-0108", True),
        ("X-1", True),
        ("T-", False),
        ("t-0108", False),
        ("T-01a", False),
        ("../x", False),
        ("T-0108 ", False),
        ("T-0108\n", False),
        ("xT-1", False),
    ],
)
def test_task_ids_are_a_capital_letter_dash_and_digits(text: str, is_valid: bool) -> None:
    assert is_task_id(text) is is_valid


def test_an_answer_carries_the_reason_only_when_given() -> None:
    assert answer_value("merge", None) == {"choice": "merge"}
    assert answer_value("changes", "fix x") == {"choice": "changes", "reason": "fix x"}
