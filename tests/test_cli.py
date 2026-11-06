import json
from pathlib import Path

import pytest
import yaml

import code_factory
from code_factory import cli
from code_factory.models import FactoryConfig, Gate, TargetConfig
from code_factory.task_store import TaskStore

REPO_URL = "git@github.com:o/r.git"


def run_cli(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    try:
        code = cli.main(list(argv))
    except SystemExit as usage_exit:
        code = int(usage_exit.code or 0)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def init_store(capsys: pytest.CaptureFixture[str], store: Path) -> list[str]:
    base = ["--tasks-dir", str(store)]
    code, _, _ = run_cli(capsys, *base, "init", "--target", REPO_URL)
    assert code == 0
    return base


def task_dirs(store: Path) -> list[str]:
    return sorted(p.name for p in store.iterdir() if p.is_dir())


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


def test_init_refuses_existing_config(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    before = (store / "factory.yaml").read_bytes()

    code, _, err = run_cli(capsys, *base, "init", "--target", "git@github.com:other/repo.git")

    assert code == 1
    assert "already exists" in err
    assert (store / "factory.yaml").read_bytes() == before


def test_init_writes_loadable_config(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = tmp_path / "deeper" / "store"

    init_store(capsys, store)

    config = TaskStore(store).load_config()
    assert config == FactoryConfig(target=TargetConfig(repo_url=REPO_URL))


def test_add_reads_brief_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    brief = tmp_path / "brief.txt"
    brief.write_text("Cap retries at three.\nKeep backoff.\n", encoding="utf-8")

    code, _, _ = run_cli(capsys, *base, "add", "Add retry cap", "--brief", str(brief))

    assert code == 0
    brief_copy = store / "T-0001-add-retry-cap" / "brief.md"
    assert brief_copy.read_text(encoding="utf-8") == "Cap retries at three.\nKeep backoff.\n"


def test_add_with_missing_brief_file_fails_and_creates_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)

    code, _, err = run_cli(
        capsys, *base, "add", "Add retry cap", "--brief", str(tmp_path / "missing.md")
    )

    assert code == 1
    assert "cannot read brief" in err
    assert task_dirs(store) == []


def test_add_sets_priority_and_gate(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)

    code, _, _ = run_cli(capsys, *base, "add", "Urgent", "--priority", "1", "--gate", "auto")

    assert code == 0
    task = TaskStore(store).load_tasks().tasks[0]
    assert task.priority == 1
    assert task.gate == Gate.AUTO


@pytest.mark.parametrize(
    "bad_flags",
    [
        pytest.param(["--priority", "0"], id="priority zero"),
        pytest.param(["--priority", "-3"], id="priority negative"),
        pytest.param(["--priority", "high"], id="priority not a number"),
        pytest.param(["--gate", "bogus"], id="unknown gate"),
    ],
)
def test_add_rejects_invalid_options_without_creating_a_task(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], bad_flags: list[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)

    code, _, _ = run_cli(capsys, *base, "add", "Anything", *bad_flags)

    assert code == 2
    assert task_dirs(store) == []


def test_add_uses_config_gate_default(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    config_path = store / "factory.yaml"
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    raw["gate_default"] = "auto"
    config_path.write_text(yaml.safe_dump(raw), encoding="utf-8")

    code, _, _ = run_cli(capsys, *base, "add", "Follows default")

    assert code == 0
    assert TaskStore(store).load_tasks().tasks[0].gate == Gate.AUTO


def test_ids_are_max_plus_one(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)

    run_cli(capsys, *base, "add", "First")
    run_cli(capsys, *base, "add", "Second")
    assert task_dirs(store) == ["T-0001-first", "T-0002-second"]

    (store / "T-0007-old").mkdir()
    run_cli(capsys, *base, "add", "After gap")
    assert "T-0008-after-gap" in task_dirs(store)


@pytest.mark.parametrize(
    ("title", "expected_slug"),
    [
        pytest.param("Add  retry-cap (v2)!", "add-retry-cap-v2", id="punctuation collapses"),
        pytest.param("a" * 60, "a" * 40, id="truncated to 40"),
        pytest.param("a" * 39 + " bcd", "a" * 39, id="trailing dash trimmed after cut"),
        pytest.param("Ünïcode café", "n-code-caf", id="non-ascii becomes dash"),
        pytest.param("!!!", None, id="no letter or digit is refused"),
    ],
)
def test_slug_rules(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    title: str,
    expected_slug: str | None,
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)

    code, _, err = run_cli(capsys, *base, "add", title)

    if expected_slug is None:
        assert code == 1
        assert "letter or digit" in err
        assert task_dirs(store) == []
    else:
        assert code == 0
        assert task_dirs(store) == [f"T-0001-{expected_slug}"]


def test_add_without_init_fails_loudly(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = tmp_path / "store"

    code, _, err = run_cli(capsys, "--tasks-dir", str(store), "add", "No store yet")

    assert code == 1
    assert "init" in err
    assert not store.exists()


def test_status_with_invalid_config_fails_loudly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    store.mkdir()
    (store / "factory.yaml").write_text("target: not-a-mapping\n", encoding="utf-8")

    code, _, err = run_cli(capsys, "--tasks-dir", str(store), "status")

    assert code == 1
    assert "factory.yaml" in err


def test_tasks_dir_is_required_and_the_error_names_both_sources(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("CODE_FACTORY_TASKS_DIR", raising=False)

    code, _, err = run_cli(capsys, "status")

    assert code == 2
    assert "--tasks-dir" in err
    assert "CODE_FACTORY_TASKS_DIR" in err


def test_tasks_dir_env_alone_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    init_store(capsys, store)
    monkeypatch.setenv("CODE_FACTORY_TASKS_DIR", str(store))

    code, out, _ = run_cli(capsys, "status", "--json")

    assert code == 0
    assert json.loads(out) == {"tasks": [], "errors": []}


def test_tasks_dir_flag_wins_over_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env_store = tmp_path / "env-store"
    flag_store = tmp_path / "flag-store"
    init_store(capsys, env_store)
    flag_base = init_store(capsys, flag_store)
    run_cli(capsys, *flag_base, "add", "In flag store")
    monkeypatch.setenv("CODE_FACTORY_TASKS_DIR", str(env_store))

    _, out, _ = run_cli(capsys, *flag_base, "status", "--json")

    assert [task["slug"] for task in json.loads(out)["tasks"]] == ["in-flag-store"]


def test_status_plain_lists_state_kind_priority_attempt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    run_cli(capsys, *base, "add", "Show me", "--priority", "3")

    code, out, _ = run_cli(capsys, *base, "status")

    assert code == 0
    assert out.strip() == "T-0001 queued feature p3 attempt 0 Show me"


def test_status_json_schema_is_stable(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    run_cli(capsys, *base, "add", "Schema check")

    _, out, _ = run_cli(capsys, *base, "status", "--json")

    report = json.loads(out)
    assert set(report) == {"tasks", "errors"}
    assert set(report["tasks"][0]) == {
        "id",
        "title",
        "slug",
        "kind",
        "priority",
        "gate",
        "state",
        "resume_state",
        "attempt",
        "created_at",
        "pr_url",
        "last_error",
        "cost_usd",
    }


def test_add_is_refused_while_lock_held(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)

    with TaskStore(store).tick_lock():
        code, _, err = run_cli(capsys, *base, "add", "Blocked")

    assert code == 1
    assert "held" in err
    assert task_dirs(store) == []
