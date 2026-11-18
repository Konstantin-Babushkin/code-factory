import json
import logging
from pathlib import Path

import pytest
from factories import init_store, make_task, run_cli, seed_task, snapshot_store

from code_factory.models import RunLease, RunSession
from code_factory.operations import MAX_COPY_BYTES, MAX_REPORT_BYTES
from code_factory.status import Status
from code_factory.task_store import TaskStore

TASK_ID = "T-0001"
RUN_DIR = "01-discuss"
GATE_NOTE = (
    "Result: the retry cap moves to factory.yaml\n"
    "Approach: read it at load\n"
    "Check: make verify\n"
    "Open: none\n"
    "File: docs/spec.md"
)


def report_body(spec_file: str) -> dict[str, object]:
    return {
        "outcome": "ok",
        "goal": "retry cap lives in factory.yaml",
        "acceptance_checks": ["cap read from config"],
        "ambiguity": 0.1,
        "e2e_waiver": "no behavior change",
        "spec_file": spec_file,
        "gate_note": GATE_NOTE,
    }


class Scene:
    def __init__(self, tmp_path: Path, store: TaskStore, worktree: Path) -> None:
        self.tmp_path = tmp_path
        self.store = store
        self.worktree = worktree
        self.run_dir = store.run_dir_path(TASK_ID, RUN_DIR)

    def submit(self, capsys: pytest.CaptureFixture[str], spec_file: str) -> tuple[int, str, str]:
        return self.submit_raw(capsys, json.dumps(report_body(spec_file)))

    def submit_raw(self, capsys: pytest.CaptureFixture[str], text: str) -> tuple[int, str, str]:
        file = self.tmp_path / "report-input.json"
        file.write_text(text, encoding="utf-8")
        return run_cli(
            capsys,
            "--tasks-dir",
            str(self.store.tasks_dir),
            "report",
            TASK_ID,
            "discuss",
            "--file",
            str(file),
        )

    def agent_file(self, relative: str, content: bytes = b"# spec\n") -> Path:
        path = self.worktree / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def run_dir_names(self) -> list[str]:
        return sorted(entry.name for entry in self.run_dir.iterdir())


def make_scene(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, has_worktree: bool = True
) -> Scene:
    store = init_store(tmp_path / "tasks")
    worktree = tmp_path / "wt"
    worktree.mkdir()
    task = make_task(Status.RUNNING, run=RunLease(id="discuss:1", run_dir=RUN_DIR)).model_copy(
        update={"worktree": worktree if has_worktree else None}
    )
    seed_task(store, task)
    store.create_run_dir(TASK_ID, "discuss")
    monkeypatch.chdir(worktree)
    return Scene(tmp_path, store, worktree)


@pytest.fixture
def scene(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Scene:
    return make_scene(tmp_path, monkeypatch)


def test_relative_path_is_copied_into_the_run_dir_and_rewritten(
    scene: Scene, capsys: pytest.CaptureFixture[str]
) -> None:
    scene.agent_file("docs/spec.md", b"# spec\n\xff")

    code, _, _ = scene.submit(capsys, "docs/spec.md")

    copy = scene.run_dir / "spec_file-spec.md"
    report = json.loads((scene.run_dir / "report.json").read_text(encoding="utf-8"))
    assert code == 0
    assert copy.read_bytes() == b"# spec\n\xff"
    assert report["spec_file"] == str(copy.resolve())
    assert Path(report["spec_file"]).is_absolute()


def test_absolute_path_inside_the_worktree_is_accepted(
    scene: Scene, capsys: pytest.CaptureFixture[str]
) -> None:
    source = scene.agent_file("spec.md")

    code, _, _ = scene.submit(capsys, str(source))

    assert code == 0
    assert (scene.run_dir / "spec_file-spec.md").is_file()


def test_name_with_spaces_is_stored_with_underscores(
    scene: Scene, capsys: pytest.CaptureFixture[str]
) -> None:
    scene.agent_file("my spec.md")

    code, _, _ = scene.submit(capsys, "my spec.md")

    assert code == 0
    assert "spec_file-my_spec.md" in scene.run_dir_names()


@pytest.mark.parametrize("reported", ["../outside.md", "/etc/hostname"])
def test_path_outside_the_worktree_is_rejected_and_nothing_is_written(
    scene: Scene, capsys: pytest.CaptureFixture[str], reported: str
) -> None:
    (scene.tmp_path / "outside.md").write_text("secret", encoding="utf-8")
    before = snapshot_store(scene.store.tasks_dir)

    code, _, err = scene.submit(capsys, reported)

    assert code == 1
    assert "spec_file" in err
    assert "outside the task worktree" in err
    assert scene.run_dir_names() == []
    assert snapshot_store(scene.store.tasks_dir) == before


def test_symlink_pointing_outside_the_worktree_is_rejected(
    scene: Scene, capsys: pytest.CaptureFixture[str]
) -> None:
    outside = scene.tmp_path / "outside.md"
    outside.write_text("secret", encoding="utf-8")
    (scene.worktree / "link.md").symlink_to(outside)

    code, _, err = scene.submit(capsys, "link.md")

    assert code == 1
    assert "outside the task worktree" in err
    assert scene.run_dir_names() == []


def test_missing_file_is_rejected(scene: Scene, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = scene.submit(capsys, "docs/nope.md")

    assert code == 1
    assert "not found" in err
    assert scene.run_dir_names() == []


def test_directory_is_rejected(scene: Scene, capsys: pytest.CaptureFixture[str]) -> None:
    (scene.worktree / "docs").mkdir()

    code, _, err = scene.submit(capsys, "docs")

    assert code == 1
    assert "not a regular file" in err
    assert scene.run_dir_names() == []


def test_file_over_the_copy_cap_is_rejected_and_one_at_the_cap_is_accepted(
    scene: Scene, capsys: pytest.CaptureFixture[str]
) -> None:
    big = scene.agent_file("big.md")
    big.write_bytes(b"")
    with big.open("r+b") as handle:
        handle.truncate(MAX_COPY_BYTES + 1)

    code, _, err = scene.submit(capsys, "big.md")

    assert code == 1
    assert "too large" in err
    assert scene.run_dir_names() == []

    with big.open("r+b") as handle:
        handle.truncate(MAX_COPY_BYTES)
    code, _, _ = scene.submit(capsys, "big.md")

    assert code == 0


def test_report_file_over_one_megabyte_is_rejected_before_parsing(
    scene: Scene, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = scene.submit_raw(capsys, "x" * (MAX_REPORT_BYTES + 1))

    assert code == 1
    assert "too large" in err
    assert "Invalid JSON" not in err
    assert scene.run_dir_names() == []


def test_task_without_a_worktree_and_a_path_field_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    scene = make_scene(tmp_path, monkeypatch, has_worktree=False)
    scene.agent_file("spec.md")

    code, _, err = scene.submit(capsys, "spec.md")

    assert code == 1
    assert "no worktree" in err
    assert scene.run_dir_names() == []


def test_rejection_is_logged_with_the_check_and_never_the_file_content(
    scene: Scene, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    scene.agent_file("spec.md", b"SECRET-CONTENT")
    caplog.set_level(logging.INFO, logger="code_factory.operations")

    scene.submit(capsys, "../outside.md")
    scene.submit(capsys, "spec.md")

    rejected, accepted = caplog.records
    assert (rejected.getMessage(), accepted.getMessage()) == ("report rejected", "report accepted")
    assert (rejected.task_id, rejected.stage, rejected.run_id) == (TASK_ID, "discuss", "discuss:1")  # type: ignore[attr-defined]
    assert "SECRET-CONTENT" not in caplog.text


def test_two_reports_in_a_row_leave_the_second_complete_file_and_touch_only_the_run_dir(
    scene: Scene, capsys: pytest.CaptureFixture[str]
) -> None:
    scene.agent_file("spec.md", b"first")
    scene.agent_file("other.md", b"second")
    before = snapshot_store(scene.store.tasks_dir)

    scene.submit(capsys, "spec.md")
    code, _, _ = scene.submit(capsys, "other.md")

    after = snapshot_store(scene.store.tasks_dir)
    report = json.loads((scene.run_dir / "report.json").read_text(encoding="utf-8"))
    assert code == 0
    assert report["spec_file"].endswith("spec_file-other.md")
    outside_run_dir = {
        k: v for k, v in after.items() if not k.startswith(f"T-0001-sample-task/runs/{RUN_DIR}/")
    }
    assert outside_run_dir == before
    assert not [name for name in scene.run_dir_names() if name.endswith(".tmp")]


def test_report_is_accepted_while_the_tick_lock_is_held(
    scene: Scene, capsys: pytest.CaptureFixture[str]
) -> None:
    scene.agent_file("spec.md")

    with scene.store.tick_lock():
        code, _, _ = scene.submit(capsys, "spec.md")

    assert code == 0


def make_session_scene(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Scene, Path]:
    store = init_store(tmp_path / "tasks")
    task_worktree = tmp_path / "wt"
    session_worktree = tmp_path / "verifier-wt"
    task_worktree.mkdir()
    session_worktree.mkdir()
    session = RunSession(thread_id="t-2", branch="b-05-discuss", worktree=session_worktree)
    task = make_task(
        Status.RUNNING, run=RunLease(id="discuss:1", run_dir=RUN_DIR, session=session)
    ).model_copy(update={"worktree": task_worktree})
    seed_task(store, task)
    store.create_run_dir(TASK_ID, "discuss")
    monkeypatch.chdir(session_worktree)
    return Scene(tmp_path, store, session_worktree), task_worktree


def test_path_inside_the_run_session_worktree_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    scene, _ = make_session_scene(tmp_path, monkeypatch)
    source = scene.agent_file("spec.md")

    code, _, _ = scene.submit(capsys, str(source))

    assert code == 0
    assert (scene.run_dir / "spec_file-spec.md").is_file()


def test_path_inside_the_task_worktree_is_still_accepted_with_a_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    scene, task_worktree = make_session_scene(tmp_path, monkeypatch)
    source = task_worktree / "spec.md"
    source.write_text("# spec\n", encoding="utf-8")

    code, _, _ = scene.submit(capsys, str(source))

    assert code == 0


def test_path_outside_both_worktrees_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    scene, _ = make_session_scene(tmp_path, monkeypatch)
    (tmp_path / "outside.md").write_text("secret", encoding="utf-8")

    code, _, err = scene.submit(capsys, "../outside.md")

    assert code == 1
    assert "outside the task worktree" in err
    assert scene.run_dir_names() == []


def test_ok_acceptance_with_all_passed_false_is_rejected_and_nothing_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path / "tasks")
    run_dir = "01-acceptance_run"
    lease = RunLease(id="acceptance_run:1", run_dir=run_dir)
    seed_task(store, make_task(Status.RUNNING, stage="acceptance_run", run=lease))
    assert store.create_run_dir(TASK_ID, "acceptance_run") == run_dir
    monkeypatch.chdir(tmp_path)
    report = tmp_path / "acceptance.json"
    report.write_text(
        json.dumps({"outcome": "ok", "cases": ["1. a | fail"], "all_passed": False}),
        encoding="utf-8",
    )

    code, _, err = run_cli(
        capsys,
        "--tasks-dir",
        str(store.tasks_dir),
        "report",
        TASK_ID,
        "acceptance_run",
        "--file",
        str(report),
    )

    assert code == 1
    assert "outcome ok needs all_passed true on an acceptance stage" in err
    assert not (store.run_dir_path(TASK_ID, run_dir) / "report.json").exists()


def test_ok_verdict_with_goal_met_false_is_rejected_and_nothing_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path / "tasks")
    run_dir = "01-ai_review"
    lease = RunLease(id="ai_review:1", run_dir=run_dir)
    seed_task(store, make_task(Status.RUNNING, stage="ai_review", run=lease))
    assert store.create_run_dir(TASK_ID, "ai_review") == run_dir
    monkeypatch.chdir(tmp_path)
    verdict = tmp_path / "verdict.json"
    verdict.write_text(
        json.dumps({"outcome": "ok", "goal_met": False, "checks_run": ["make verify"]}),
        encoding="utf-8",
    )

    code, _, err = run_cli(
        capsys,
        "--tasks-dir",
        str(store.tasks_dir),
        "report",
        TASK_ID,
        "ai_review",
        "--file",
        str(verdict),
    )

    assert code == 1
    assert "outcome ok needs goal_met true" in err
    assert not (store.run_dir_path(TASK_ID, run_dir) / "report.json").exists()


@pytest.mark.parametrize(
    ("note", "reason"),
    [
        pytest.param(None, "gate_note is empty", id="missing note"),
        pytest.param("  \n", "gate_note is empty", id="blank note"),
        pytest.param(
            GATE_NOTE.replace("Check: make verify\n", ""),
            "gate_note lacks the lines Check",
            id="note without a Check line",
        ),
        pytest.param(
            GATE_NOTE + "\n- a\n- b\n- c\n- d",
            "gate_note has 9 lines, at most 8",
            id="note over eight lines",
        ),
    ],
)
def test_ok_report_at_a_human_gate_without_a_shaped_note_is_rejected(
    scene: Scene, capsys: pytest.CaptureFixture[str], note: str | None, reason: str
) -> None:
    scene.agent_file("spec.md")
    body = report_body("spec.md") | {"gate_note": note}

    code, _, err = scene.submit_raw(capsys, json.dumps(body))

    assert code != 0
    assert reason in err
    assert "report.json" not in scene.run_dir_names()


def test_questions_report_at_a_human_gate_needs_no_note(
    scene: Scene, capsys: pytest.CaptureFixture[str]
) -> None:
    scene.agent_file("spec.md")
    body = report_body("spec.md") | {
        "outcome": "questions",
        "questions": "Which config file?",
        "gate_note": None,
    }

    code, _, _ = scene.submit_raw(capsys, json.dumps(body))

    assert code == 0
