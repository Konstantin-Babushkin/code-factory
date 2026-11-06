import json
from collections.abc import Callable
from pathlib import Path

import pytest
from factories import init_store, make_task, run_cli, seed_task, snapshot_store

from code_factory.models import Task, TaskKind, TaskState
from code_factory.task_store import TaskStore

BRIEF = "Make the retry cap configurable."
SPEC = "SPEC: cap lives in factory.yaml"
VERDICT = '{"verdict": "pass"}'


def store_with(tmp_path: Path, *tasks: Task) -> TaskStore:
    store = init_store(tmp_path / "store")
    for task in tasks:
        seed_task(store, task, brief=BRIEF)
    return store


def base_args(store: TaskStore) -> list[str]:
    return ["--tasks-dir", str(store.tasks_dir)]


def task_dir_of(store: TaskStore, task_id: str) -> Path:
    [match] = store.tasks_dir.glob(f"{task_id}-*")
    return match


def mixed_store(tmp_path: Path) -> TaskStore:
    review = [make_task(TaskState.AWAITING_REVIEW, task_id=f"T-{n:04d}") for n in range(4, 9)]
    store = store_with(
        tmp_path,
        make_task(TaskState.QUEUED, task_id="T-0001", priority=2, attempt=2),
        make_task(TaskState.QUEUED, task_id="T-0002", priority=1, kind=TaskKind.DEBT),
        make_task(TaskState.APPROVED, task_id="T-0003"),
        *review,
        make_task(TaskState.HELD, task_id="T-0009", resume_state=TaskState.QUEUED),
        make_task(TaskState.DONE, task_id="T-0010"),
    )
    broken = store.tasks_dir / "T-0011-broken"
    broken.mkdir()
    (broken / "task.yaml").write_text("not: [valid", encoding="utf-8")
    return store


def test_show_prints_record_brief_and_journal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    task = make_task(TaskState.AWAITING_APPROVAL).model_copy(
        update={"pr_url": "https://github.com/o/r/pull/7", "cost_usd": 1.25}
    )
    store = store_with(tmp_path, task)
    run_cli(capsys, *base_args(store), "approve", "T-0001")

    code, out, _ = run_cli(capsys, *base_args(store), "show", "T-0001")

    assert code == 0
    for line in (
        "id: T-0001",
        "state: approved",
        "gate: human",
        "priority: 2",
        "pr_url: https://github.com/o/r/pull/7",
        "cost_usd: 1.25",
        BRIEF,
        "- -> awaiting_approval  seeded",
        "awaiting_approval -> approved  operator approve",
    ):
        assert line in out


def test_show_includes_spec_and_latest_verdict_when_present(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(TaskState.AWAITING_REVIEW))
    code, out, _ = run_cli(capsys, *base_args(store), "show", "T-0001")
    assert code == 0
    assert "spec: none" in out
    assert "verdict: none" in out

    task_dir = task_dir_of(store, "T-0001")
    (task_dir / "spec.md").write_text(SPEC, encoding="utf-8")
    run_dir = task_dir / "runs" / "01-verify"
    run_dir.mkdir(parents=True)
    (run_dir / "verdict.json").write_text(VERDICT, encoding="utf-8")

    code, out, _ = run_cli(capsys, *base_args(store), "show", "T-0001")

    assert code == 0
    assert SPEC in out
    assert VERDICT in out
    assert "spec: none" not in out


def test_show_unknown_id_exits_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = store_with(tmp_path)

    code, _, err = run_cli(capsys, *base_args(store), "show", "T-0042")

    assert code == 1
    assert "code-factory: " in err


def test_status_by_id_lists_only_that_task(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(task_id="T-0001"), make_task(task_id="T-0002"))

    code, out, _ = run_cli(capsys, *base_args(store), "status", "T-0002")
    assert code == 0
    assert "T-0002" in out
    assert "T-0001" not in out

    code, out, _ = run_cli(capsys, *base_args(store), "status", "T-0002", "--json")
    assert code == 0
    assert [task["id"] for task in json.loads(out)["tasks"]] == ["T-0002"]


def test_status_unknown_id_exits_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = store_with(tmp_path, make_task())

    code, _, err = run_cli(capsys, *base_args(store), "status", "T-0042")

    assert code == 1
    assert "code-factory: " in err


def test_tick_dry_run_prints_decision_per_task(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = mixed_store(tmp_path)

    code, out, _ = run_cli(capsys, *base_args(store), "tick", "--dry-run")

    assert code == 0
    lines = out.splitlines()
    feature_line = "T-0001  dispatch  align  slot_free"
    debt_line = "T-0002  dispatch  align  slot_free"
    assert lines.index(feature_line) < lines.index(debt_line)
    assert "T-0003  skip  -  wip_cap" in lines
    assert "T-0009  skip  -  held" in lines
    assert "T-0010  skip  -  terminal" in lines
    for n in range(4, 9):
        assert f"T-{n:04d}  skip  -  not_dispatchable" in lines
    [error_line] = [line for line in lines if line.startswith("T-0011-broken")]
    assert error_line.startswith("T-0011-broken  skip  -  load_error: ")


def test_tick_dry_run_leaves_store_byte_identical(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = mixed_store(tmp_path)
    before = snapshot_store(store.tasks_dir)

    code, _, _ = run_cli(capsys, *base_args(store), "tick", "--dry-run")

    assert code == 0
    assert snapshot_store(store.tasks_dir) == before


def test_tick_without_dry_run_is_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = mixed_store(tmp_path)
    before = snapshot_store(store.tasks_dir)

    code, _, _ = run_cli(capsys, *base_args(store), "tick")

    assert code == 2
    assert snapshot_store(store.tasks_dir) == before


def test_tick_dry_run_with_invalid_config_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task())
    store.config_path.write_text(
        "target:\n  repo_url: git@github.com:o/r.git\nwip_review_cap: 11\n", encoding="utf-8"
    )
    before = snapshot_store(store.tasks_dir)

    code, _, err = run_cli(capsys, *base_args(store), "tick", "--dry-run")

    assert code == 1
    assert "wip_review_cap" in err
    assert snapshot_store(store.tasks_dir) == before


def test_tick_dry_run_skips_when_lock_held(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = mixed_store(tmp_path)
    before = snapshot_store(store.tasks_dir)

    with store.tick_lock():
        code, out, _ = run_cli(capsys, *base_args(store), "tick", "--dry-run")

    assert code == 0
    assert out.strip() == "tick skipped: lock held"
    assert snapshot_store(store.tasks_dir) == before


def test_tick_dry_run_logs_each_decision(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = mixed_store(tmp_path)

    code, _, err = run_cli(capsys, *base_args(store), "tick", "--dry-run")

    assert code == 0
    lines = [json.loads(line) for line in err.splitlines() if line.startswith("{")]
    decisions = {line["task_id"]: line for line in lines if line["event"] == "dispatch decision"}
    assert set(decisions) == {f"T-{n:04d}" for n in range(1, 11)}
    first = decisions["T-0001"]
    assert first["decision"] == "dispatch"
    assert first["stage"] == "align"
    assert first["reason"] == "slot_free"
    assert first["attempt"] == 2
    held = decisions["T-0009"]
    assert held["decision"] == "skip"
    assert held["reason"] == "held"
    assert held["attempt"] == 0


@pytest.mark.parametrize(
    ("damage", "expected"),
    [
        pytest.param(
            lambda d: (d / "journal.jsonl").write_text("{not json\n", encoding="utf-8"),
            "journal.jsonl",
            id="corrupt journal line -> clear error",
        ),
        pytest.param(
            lambda d: (d / "brief.md").unlink(),
            "brief.md",
            id="missing brief -> clear error",
        ),
    ],
)
def test_show_reports_unreadable_task_files_without_traceback(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    damage: Callable[[Path], object],
    expected: str,
) -> None:
    store = store_with(tmp_path, make_task(TaskState.QUEUED))
    damage(task_dir_of(store, "T-0001"))
    before = snapshot_store(store.tasks_dir)

    code, _, err = run_cli(capsys, *base_args(store), "show", "T-0001")

    assert code == 1
    assert err.startswith("code-factory: ")
    assert expected in err
    assert snapshot_store(store.tasks_dir) == before
