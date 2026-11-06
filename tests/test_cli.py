import json
from pathlib import Path

import pytest

import code_factory
from code_factory import cli


def run_cli(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = cli.main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_init_add_status_json_shows_new_queued_task(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = ["--tasks-dir", str(store)]

    code, _, _ = run_cli(capsys, *base, "init", "--target", "git@github.com:o/r.git")
    assert code == 0
    assert (store / "factory.yaml").is_file()

    code, _, _ = run_cli(capsys, *base, "add", "Add retry cap")
    assert code == 0

    code, out, _ = run_cli(capsys, *base, "status", "--json")
    assert code == 0
    report = json.loads(out)
    assert report["errors"] == []
    task = report["tasks"][0]
    assert task["id"] == "T-0001"
    assert task["slug"] == "add-retry-cap"
    assert task["title"] == "Add retry cap"
    assert task["state"] == "queued"
    assert task["kind"] == "feature"
    assert task["gate"] == "human"
    assert task["priority"] == 2
    assert task["attempt"] == 0

    task_dir = store / "T-0001-add-retry-cap"
    assert {p.name for p in task_dir.iterdir()} == {"task.yaml", "brief.md", "journal.jsonl"}
    journal_lines = (task_dir / "journal.jsonl").read_text().splitlines()
    assert len(journal_lines) == 1
    entry = json.loads(journal_lines[0])
    assert entry["to_state"] == "queued"
    assert entry["from_state"] is None


def test_console_entry_point_is_cli_main() -> None:
    assert code_factory.main is cli.main
