import json
from pathlib import Path

import pytest
from factories import init_store, make_task, run_cli, seed_task, snapshot_store
from journals import created, dispatch, end, line

from code_factory.models import DiffStat, FailureKind, JournalEntry, Task
from code_factory.status import Status
from code_factory.task_store import FIXTURES_DIR, TaskStore

BASE_SHA = "0123abc"
PR_URL = "https://github.com/o/r/pull/7"
DIFF = DiffStat(files=2, added=30, removed=4)


def seed_finished(store: TaskStore, status: Status = Status.DONE, task_id: str = "T-0001") -> Task:
    queued = make_task(Status.QUEUED, task_id=task_id, slug="finished", stage="implement")
    seed_task(store, queued, brief="# brief\n")
    final = make_task(status, task_id=task_id, slug="finished", stage="implement").model_copy(
        update={"base_sha": BASE_SHA, "pr_url": PR_URL, "cost_usd": 1.25, "source": "debt-9"}
    )
    entries: list[JournalEntry] = [
        created(0, "implement"),
        dispatch(1, "implement", "implement:1"),
        end(
            3,
            "implement",
            "implement:1",
            "run_checks",
            Status.QUEUED,
            failure=FailureKind.STAGE_FAILED,
        ),
        dispatch(10, "implement", "implement:2"),
        end(15, "implement", "implement:2", "human_review", Status.QUEUED, diff=DIFF),
        line(60, "human_review", Status.WAITING, None, status),
    ]
    for entry in entries:
        store.save_transition(final, entry)
    task_dir = next(store.tasks_dir.glob(f"{task_id}-*"))
    (task_dir / "spec.md").write_text("the spec\n", encoding="utf-8")
    store.write_artifact(task_id, "spec", '{"goal": "x"}')
    store.write_artifact(task_id, "verdict", '{"goal_met": true}')
    run_dir = store.create_run_dir(task_id, "ai_review")
    store.write_run_file(task_id, run_dir, "verdict.json", '{"goal_met": true}')
    return final


def export(capsys: pytest.CaptureFixture[str], root: Path, task_id: str) -> tuple[int, str, str]:
    return run_cli(capsys, "--tasks-dir", str(root), "export", task_id)


def fixture_files(root: Path, task_id: str) -> dict[str, bytes]:
    base = root / FIXTURES_DIR / task_id
    return {
        str(path.relative_to(base)): path.read_bytes()
        for path in sorted(base.rglob("*"))
        if path.is_file()
    }


def without_fixtures(files: dict[str, bytes]) -> dict[str, bytes]:
    return {name: body for name, body in files.items() if not name.startswith(f"{FIXTURES_DIR}/")}


def test_a_done_task_exports_its_brief_spec_verdict_artifacts_and_fixture_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    seed_finished(store)

    code, out, _ = export(capsys, tmp_path, "T-0001")

    target = tmp_path / FIXTURES_DIR / "T-0001"
    files = fixture_files(tmp_path, "T-0001")
    assert code == 0
    assert out.strip() == f"fixture written: {target}"
    assert sorted(files) == [
        "artifacts/spec.json",
        "artifacts/verdict.json",
        "brief.md",
        "fixture.json",
        "spec.md",
        "verdict.json",
    ]
    assert files["brief.md"] == b"# brief\n"
    assert files["spec.md"] == b"the spec\n"
    assert files["verdict.json"] == b'{"goal_met": true}'
    assert files["artifacts/spec.json"] == b'{"goal": "x"}'
    fixture = json.loads(files["fixture.json"])
    assert (fixture["task_id"], fixture["base_sha"], fixture["pr_url"]) == (
        "T-0001",
        BASE_SHA,
        PR_URL,
    )
    assert (fixture["title"], fixture["kind"], fixture["source"], fixture["base_ref"]) == (
        "Sample task",
        "feature",
        "debt-9",
        "main",
    )
    assert fixture["outcome"]["status"] == "done"
    assert fixture["outcome"]["cost_usd"] == 1.25
    assert len(fixture["runs"]) == 2
    assert fixture["runs"][0]["failure"] == "stage_failed"
    assert set(fixture["prompt_hashes"]) >= {"implement", "human_review"}


def test_a_task_without_spec_or_verdict_exports_without_them(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    seed_task(store, make_task(Status.CANCELLED, task_id="T-0001"))

    code, _, _ = export(capsys, tmp_path, "T-0001")

    assert code == 0
    assert sorted(fixture_files(tmp_path, "T-0001")) == ["brief.md", "fixture.json"]


def test_exporting_twice_gives_byte_identical_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed_finished(init_store(tmp_path))
    export(capsys, tmp_path, "T-0001")
    first = fixture_files(tmp_path, "T-0001")

    code, _, _ = export(capsys, tmp_path, "T-0001")

    assert code == 0
    assert fixture_files(tmp_path, "T-0001") == first


def test_a_cancelled_task_exports_too(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    seed_finished(init_store(tmp_path), Status.CANCELLED)

    code, _, _ = export(capsys, tmp_path, "T-0001")

    assert code == 0
    assert json.loads(fixture_files(tmp_path, "T-0001")["fixture.json"])["outcome"]["status"] == (
        "cancelled"
    )


def test_a_failed_task_can_still_be_retried_so_it_is_not_finished_and_names_its_position(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    seed_task(store, make_task(Status.FAILED, task_id="T-0002", stage="run_checks"))

    code, out, err = export(capsys, tmp_path, "T-0002")

    assert code == 1
    assert out == ""
    assert "code-factory: task T-0002 is not finished (run_checks:failed)" in err
    assert not (tmp_path / FIXTURES_DIR).exists()


def test_a_running_task_exits_one_naming_its_position(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    seed_task(store, make_task(Status.RUNNING, task_id="T-0003", stage="implement"))

    code, _, err = export(capsys, tmp_path, "T-0003")

    assert code == 1
    assert "code-factory: task T-0003 is not finished (implement:running)" in err
    assert not (tmp_path / FIXTURES_DIR).exists()


def test_an_unknown_task_exits_one(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    init_store(tmp_path)

    code, _, err = export(capsys, tmp_path, "T-0099")

    assert code == 1
    assert "T-0099" in err


def test_a_path_like_task_id_is_refused_before_anything_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init_store(tmp_path)

    code, _, _ = export(capsys, tmp_path, "../T-0001")

    assert code == 1
    assert not (tmp_path / FIXTURES_DIR).exists()


def test_export_changes_nothing_outside_the_fixtures_dir(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed_finished(init_store(tmp_path))
    before = without_fixtures(snapshot_store(tmp_path))

    export(capsys, tmp_path, "T-0001")

    assert without_fixtures(snapshot_store(tmp_path)) == before


def test_status_tick_and_the_next_task_id_ignore_the_fixtures_dir(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    seed_finished(store)
    export(capsys, tmp_path, "T-0001")

    status_code, status_out, _ = run_cli(capsys, "--tasks-dir", str(tmp_path), "status")
    tick_code, tick_out, _ = run_cli(capsys, "--tasks-dir", str(tmp_path), "tick", "--dry-run")

    assert (status_code, tick_code) == (0, 0)
    assert "load error" not in status_out
    assert FIXTURES_DIR not in tick_out
    assert store.load_tasks().errors == []
    assert store.next_task_id() == "T-0002"


def test_the_command_list_names_the_fixture_dir(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run_cli(capsys, "--help")

    assert code == 0
    assert "fixtures" in out
