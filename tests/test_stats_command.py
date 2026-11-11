import json
from pathlib import Path

import pytest
from factories import init_store, make_task, run_cli, seed_task, set_config_block, snapshot_store
from journals import dispatch, end, line

from code_factory.models import FailureKind, JournalEntry
from code_factory.status import Status
from code_factory.task_store import JOURNAL_FILE, TaskStore


def seed_with_journal(
    store: TaskStore,
    task_id: str,
    slug: str,
    status: Status,
    stage: str,
    *entries: JournalEntry,
) -> None:
    seed_task(store, make_task(Status.QUEUED, task_id=task_id, slug=slug, stage=stage))
    final = make_task(status, task_id=task_id, slug=slug, stage=stage)
    for entry in entries:
        store.save_transition(final, entry)


def seed_three_tasks(root: Path) -> TaskStore:
    store = init_store(root)
    seed_with_journal(
        store,
        "T-0001",
        "first",
        Status.DONE,
        "run_checks",
        dispatch(1, "run_checks", "run_checks:1"),
        end(
            3,
            "run_checks",
            "run_checks:1",
            "implement",
            Status.QUEUED,
            failure=FailureKind.CHECKS_FAILED,
        ),
        dispatch(10, "run_checks", "run_checks:2"),
        end(12, "run_checks", "run_checks:2", "ai_review", Status.QUEUED),
        line(75, "human_review", Status.WAITING, None, Status.DONE),
    )
    seed_with_journal(
        store,
        "T-0002",
        "second",
        Status.FAILED,
        "acceptance_run",
        dispatch(1, "acceptance_run", "acceptance_run:1"),
        end(
            5,
            "acceptance_run",
            "acceptance_run:1",
            "acceptance_run",
            Status.FAILED,
            failure=FailureKind.ACCEPTANCE_FAILED,
        ),
    )
    seed_with_journal(
        store,
        "T-0003",
        "third",
        Status.RUNNING,
        "implement",
        dispatch(1, "implement", "implement:1"),
    )
    return store


RECURRING_HEADER = "recurring failures (same stage and kind in >= 3 tasks)"


def stats(capsys: pytest.CaptureFixture[str], root: Path, *flags: str) -> tuple[int, str, str]:
    return run_cli(capsys, "--tasks-dir", str(root), "stats", *flags)


def row_of(out: str, first_cell: str) -> list[str]:
    [row] = [text.split() for text in out.splitlines() if text.startswith(first_cell)]
    return row


def test_tracer_stats_prints_stages_tasks_and_leaves_the_store_untouched(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = seed_three_tasks(tmp_path)
    before = snapshot_store(tmp_path)

    code, out, err = stats(capsys, tmp_path)

    assert code == 0
    assert "stats computed" in err
    assert snapshot_store(tmp_path) == before
    assert [
        name for name in out.splitlines() if name in ("stages", "tasks", "unreadable tasks")
    ] == [
        "stages",
        "tasks",
        "unreadable tasks",
    ]
    checks = row_of(out, "run_checks")
    assert checks[1:4] == ["2", "1", "50%"]
    assert "checks_failed=1" in checks
    assert "acceptance_failed=1" in row_of(out, "acceptance_run")
    assert row_of(out, "T-0001")[1:3] == ["done", "-"]
    assert "1h15m" in row_of(out, "T-0001")
    assert row_of(out, "T-0002")[1] == "failed"
    assert row_of(out, "T-0003")[1] == "running"
    assert out.splitlines()[-1] == RECURRING_HEADER
    assert store.load_task("T-0003").status is Status.RUNNING


def test_tracer_stats_json_has_the_same_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed_three_tasks(tmp_path)

    code, out, _ = stats(capsys, tmp_path, "--json")

    report = json.loads(out)
    assert code == 0
    assert set(report) == {"stages", "tasks", "unreadable", "flag_after", "recurring"}
    assert (report["flag_after"], report["recurring"]) == (3, [])
    [checks] = [stage for stage in report["stages"] if stage["stage"] == "run_checks"]
    assert (checks["runs"], checks["failed"], checks["fail_rate"]) == (2, 1, 0.5)
    assert checks["failures"] == {"checks_failed": 1}
    assert [task["task_id"] for task in report["tasks"]] == ["T-0001", "T-0002", "T-0003"]
    assert report["tasks"][0]["cycle_minutes"] == 75.0
    assert report["tasks"][2]["cycle_minutes"] is None


def test_an_empty_store_prints_every_header_and_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init_store(tmp_path)

    code, out, _ = stats(capsys, tmp_path)
    json_code, json_out, _ = stats(capsys, tmp_path, "--json")

    assert code == json_code == 0
    assert out.splitlines()[:1] == ["stages"]
    assert "tasks" in out.splitlines()
    assert "unreadable tasks" in out.splitlines()
    assert json.loads(json_out) == {
        "stages": [],
        "tasks": [],
        "unreadable": [],
        "flag_after": 3,
        "recurring": [],
    }
    assert out.splitlines()[-1] == RECURRING_HEADER


def test_a_task_with_a_corrupt_journal_is_listed_and_the_others_still_count(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = seed_three_tasks(tmp_path)
    [journal] = tmp_path.glob(f"T-0003-*/{JOURNAL_FILE}")
    journal.write_text("not json\n", encoding="utf-8")
    before = snapshot_store(tmp_path)

    code, out, _ = stats(capsys, tmp_path)

    assert code == 0
    assert snapshot_store(tmp_path) == before
    unreadable = out.split("unreadable tasks\n", 1)[1]
    assert "T-0003" in unreadable
    assert "T-0001" in out.split("tasks\n", 1)[1].split("unreadable tasks")[0]
    assert store.load_task("T-0001").status is Status.DONE


def test_a_task_that_cannot_be_loaded_is_listed_as_unreadable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed_three_tasks(tmp_path)
    [task_file] = tmp_path.glob("T-0002-*/task.yaml")
    task_file.write_text("id: [broken\n", encoding="utf-8")

    code, out, _ = stats(capsys, tmp_path, "--json")

    report = json.loads(out)
    assert code == 0
    assert [task["task_id"] for task in report["tasks"]] == ["T-0001", "T-0003"]
    assert len(report["unreadable"]) == 1
    assert report["unreadable"][0].startswith("T-0002-second")


def test_stats_without_a_task_store_config_exits_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = stats(capsys, tmp_path)

    assert code == 1
    assert "factory.yaml" in err


def test_stats_help_mentions_json(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run_cli(capsys, "stats", "--help")

    assert code == 0
    assert "--json" in out


def seed_checks_failures(root: Path, task_count: int) -> TaskStore:
    store = init_store(root)
    for number in range(1, task_count + 1):
        task_id = f"T-000{number}"
        seed_with_journal(
            store,
            task_id,
            f"task-{number}",
            Status.FAILED,
            "run_checks",
            dispatch(1, "run_checks", "run_checks:1"),
            end(
                2,
                "run_checks",
                "run_checks:1",
                "run_checks",
                Status.FAILED,
                failure=FailureKind.CHECKS_FAILED,
            ),
        )
    return store


def test_a_failure_in_three_tasks_is_listed_after_the_unreadable_tasks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed_checks_failures(tmp_path, 3)
    before = snapshot_store(tmp_path)

    code, out, _ = stats(capsys, tmp_path)

    lines = out.splitlines()
    assert code == 0
    assert snapshot_store(tmp_path) == before
    assert lines.index("unreadable tasks") < lines.index(RECURRING_HEADER)
    assert lines[lines.index(RECURRING_HEADER) + 1 :] == [
        "run_checks checks_failed: T-0001, T-0002, T-0003"
    ]


def test_the_threshold_comes_from_the_stats_block_of_the_config(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = seed_checks_failures(tmp_path, 2)
    set_config_block(store, stats={"flag_after": 2})

    code, out, _ = stats(capsys, tmp_path)
    _, json_out, _ = stats(capsys, tmp_path, "--json")

    assert code == 0
    assert "recurring failures (same stage and kind in >= 2 tasks)" in out.splitlines()
    assert "run_checks checks_failed: T-0001, T-0002" in out.splitlines()
    report = json.loads(json_out)
    assert report["flag_after"] == 2
    assert report["recurring"] == [
        {"stage": "run_checks", "failure": "checks_failed", "task_ids": ["T-0001", "T-0002"]}
    ]


def test_a_flag_files_no_debt_task_or_alert(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed_checks_failures(tmp_path, 3)
    before = sorted(path.name for path in tmp_path.iterdir())

    stats(capsys, tmp_path)

    assert sorted(path.name for path in tmp_path.iterdir()) == before


def test_a_zero_threshold_in_the_config_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    set_config_block(store, stats={"flag_after": 0})

    code, _, err = stats(capsys, tmp_path)

    assert code == 1
    assert "flag_after" in err
