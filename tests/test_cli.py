import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from factories import FIXED_NOW, fake_collaborators, set_config_block
from factories import run_cli as run_cli_with_fakes
from fakes import FakeAgentIDE

import code_factory
from code_factory import cli, init_defaults
from code_factory.manager import (
    CandidateKind,
    DecisionRecord,
    HumanOutcomeRecord,
    ManagerVerdict,
    VerdictKind,
)
from code_factory.manager_store import ManagerRun, ManagerStore
from code_factory.models import FactoryConfig, ManagerMode, Organize, TargetConfig, UsagePause
from code_factory.pipeline import default_pipeline, parse_pinned
from code_factory.ports import ThreadMetadataUnavailable
from code_factory.status import Status
from code_factory.task_store import TaskStore

REPO_URL = "git@github.com:o/r.git"
CHECKOUT = "/factory/repos/r"
TWO_STAGE_OVERRIDE: list[dict[str, object]] = [
    {"name": "build", "kind": "agent", "prompt": "discuss.md", "consumes": ["brief"]},
    {"name": "ship", "kind": "publish_pr", "gate": "human"},
]


def run_cli(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    try:
        code = cli.main(list(argv), ide=FakeAgentIDE())
    except SystemExit as usage_exit:
        code = int(usage_exit.code or 0)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def init_store(capsys: pytest.CaptureFixture[str], store: Path) -> list[str]:
    base = ["--tasks-dir", str(store)]
    code, _, _ = run_cli(capsys, *base, "init", "--target", REPO_URL, "--checkout", CHECKOUT)
    assert code == 0
    return base


def task_dirs(store: Path) -> list[str]:
    return sorted(p.name for p in store.iterdir() if p.is_dir() and p.name.startswith("T-"))


def set_lifecycle_override(store: Path, lifecycle: list[dict[str, object]] | None) -> None:
    config_path = store / "factory.yaml"
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    raw.pop("lifecycle", None)
    pr_body = store / "templates" / "pr_body.md"
    pr_body.unlink(missing_ok=True)
    if lifecycle is not None:
        raw["lifecycle"] = lifecycle
        pr_body.parent.mkdir(exist_ok=True)
        pr_body.write_text("$task\n", encoding="utf-8")
    config_path.write_text(yaml.safe_dump(raw), encoding="utf-8")


def test_init_add_status_json_shows_new_queued_task(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = ["--tasks-dir", str(store)]

    code, _, _ = run_cli(
        capsys, *base, "init", "--target", "git@github.com:o/r.git", "--checkout", CHECKOUT
    )
    assert code == 0
    assert (store / "factory.yaml").is_file()

    code, out, _ = run_cli(capsys, *base, "add", "Add retry cap")
    assert code == 0
    assert out.strip() == "T-0001 discuss:queued Add retry cap"

    code, out, _ = run_cli(capsys, *base, "status", "--json")
    assert code == 0
    report = json.loads(out)
    assert report["errors"] == []
    task = report["tasks"][0]
    assert task["id"] == "T-0001"
    assert task["slug"] == "add-retry-cap"
    assert task["title"] == "Add retry cap"
    assert task["stage"] == "discuss"
    assert task["status"] == "queued"
    assert task["resume_status"] is None
    assert task["waiting_gate_kind"] is None
    assert "gate" not in task
    assert "state" not in task
    assert task["kind"] == "feature"
    assert task["priority"] == 2
    assert task["attempt"] == 0

    task_dir = store / "T-0001-add-retry-cap"
    assert {p.name for p in task_dir.iterdir()} == {
        "task.yaml",
        "brief.md",
        "journal.jsonl",
        "pipeline.yaml",
    }
    pinned = parse_pinned(yaml.safe_load((task_dir / "pipeline.yaml").read_text(encoding="utf-8")))
    assert pinned == default_pipeline()
    journal_lines = (task_dir / "journal.jsonl").read_text().splitlines()
    assert len(journal_lines) == 1
    entry = json.loads(journal_lines[0])
    assert entry["from_stage"] is None
    assert entry["from_status"] is None
    assert entry["to_stage"] == "discuss"
    assert entry["to_status"] == "queued"


def test_console_entry_point_is_cli_main() -> None:
    assert code_factory.main is cli.main


def test_init_refuses_existing_config(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    before = (store / "factory.yaml").read_bytes()

    code, _, err = run_cli(
        capsys, *base, "init", "--target", "git@github.com:other/repo.git", "--checkout", CHECKOUT
    )

    assert code == 1
    assert "already exists" in err
    assert (store / "factory.yaml").read_bytes() == before


def test_init_writes_loadable_config(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = tmp_path / "deeper" / "store"

    init_store(capsys, store)

    config = TaskStore(store).load_config()
    assert config == FactoryConfig(
        target=TargetConfig(repo_url=REPO_URL, checkout=Path(CHECKOUT)),
        t3=init_defaults.IMPLEMENTER,
        verifier=init_defaults.VERIFIER,
        prices=init_defaults.PRICES,
    )


def test_init_seeds_claude_agents_and_prices_without_a_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"

    code, out, err = run_cli(
        capsys, "--tasks-dir", str(store), "init", "--target", REPO_URL, "--checkout", CHECKOUT
    )

    config = TaskStore(store).load_config()
    assert code == 0
    assert out.strip() == f"created {store}/factory.yaml"
    assert "warning" not in err
    assert (config.t3, config.verifier) == (init_defaults.IMPLEMENTER, init_defaults.VERIFIER)
    assert init_defaults.IMPLEMENTER.model != init_defaults.VERIFIER.model
    assert {init_defaults.IMPLEMENTER.model, init_defaults.VERIFIER.model} <= set(config.prices)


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


def test_add_sets_priority(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)

    code, _, _ = run_cli(capsys, *base, "add", "Urgent", "--priority", "1")

    assert code == 0
    assert TaskStore(store).load_tasks().tasks[0].priority == 1


@pytest.mark.parametrize(
    "bad_flags",
    [
        pytest.param(["--priority", "0"], id="priority zero"),
        pytest.param(["--priority", "-3"], id="priority negative"),
        pytest.param(["--priority", "high"], id="priority not a number"),
        pytest.param(["--gate", "human"], id="gate option removed"),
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


def test_add_starts_at_the_first_stage_of_the_override(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    set_lifecycle_override(store, TWO_STAGE_OVERRIDE)

    code, out, _ = run_cli(capsys, *base, "add", "Custom flow")

    assert code == 0
    assert out.strip() == "T-0001 build:queued Custom flow"


def test_later_factory_yaml_edits_do_not_change_a_pinned_pipeline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    set_lifecycle_override(store, TWO_STAGE_OVERRIDE)
    run_cli(capsys, *base, "add", "Pinned flow")

    set_lifecycle_override(store, None)
    code, out, _ = run_cli(capsys, *base, "add", "Default flow")

    assert code == 0
    assert out.strip() == "T-0002 discuss:queued Default flow"
    pinned = TaskStore(store).load_pinned("T-0001").pipeline
    assert [stage.name for stage in pinned.stages] == ["build", "ship"]
    assert TaskStore(store).load_pinned("T-0002").pipeline == default_pipeline()


def test_add_with_an_invalid_override_exits_1_and_creates_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    set_lifecycle_override(
        store, [{"name": "build", "kind": "command"}, {"name": "build", "kind": "command"}]
    )

    code, _, err = run_cli(capsys, *base, "add", "Bad flow")

    assert code == 1
    assert "duplicate stage name" in err
    assert task_dirs(store) == []


def test_old_gate_default_in_factory_yaml_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    config_path = store / "factory.yaml"
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    raw["gate_default"] = "auto"
    config_path.write_text(yaml.safe_dump(raw), encoding="utf-8")

    code, _, err = run_cli(capsys, *base, "add", "Follows default")

    assert code == 1
    assert "gate_default" in err
    assert task_dirs(store) == []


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
        pytest.param("   ", None, id="only spaces is refused"),
        pytest.param("Исправить баг", "task", id="no ascii letter falls back to task"),  # noqa: RUF001
        pytest.param("Баг 42", "42", id="ascii digits kept from mixed title"),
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


def test_init_with_empty_target_is_one_error_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"

    code, _, err = run_cli(
        capsys, "--tasks-dir", str(store), "init", "--target", "", "--checkout", CHECKOUT
    )

    error_lines = [line for line in err.splitlines() if line.startswith("code-factory: ")]
    assert code == 1
    assert len(error_lines) == 1
    assert error_lines[0].startswith("code-factory: invalid init input: repo_url")
    assert "Traceback" not in err
    assert not (store / "factory.yaml").exists()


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
    report = json.loads(out)
    assert (report["tasks"], report["errors"]) == ([], [])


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


def test_status_plain_lists_position_kind_priority_attempt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    run_cli(capsys, *base, "add", "Show me", "--priority", "3")

    code, out, _ = run_cli(capsys, *base, "status")

    assert code == 0
    assert out.strip() == "T-0001 discuss:queued feature p3 attempt 0 Show me"


def test_status_json_schema_is_stable(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    run_cli(capsys, *base, "add", "Schema check")

    _, out, _ = run_cli(capsys, *base, "status", "--json")

    report = json.loads(out)
    assert set(report) == {
        "runner_sha",
        "last_tick_at",
        "tasks",
        "errors",
        "usage_pause_until",
    }
    assert set(report["tasks"][0]) == {
        "id",
        "title",
        "slug",
        "kind",
        "priority",
        "stage",
        "status",
        "resume_status",
        "waiting_gate_kind",
        "attempt",
        "created_at",
        "pr_url",
        "last_error",
        "cost_usd",
    }


def test_status_json_carries_runner_sha_and_last_tick_at(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    sha = "ab" * 20
    monkeypatch.setattr("code_factory.cli.installed_runner_sha", lambda: sha)

    _, never_ticked, _ = run_cli(capsys, *base, "status", "--json")
    ticked_at = datetime(2026, 11, 13, 2, 0, tzinfo=UTC)
    TaskStore(store).write_last_tick_at(ticked_at)
    _, out, _ = run_cli(capsys, *base, "status", "--json")

    assert json.loads(never_ticked)["last_tick_at"] is None
    report = json.loads(out)
    assert report["runner_sha"] == sha
    assert report["last_tick_at"] == ticked_at.isoformat()
    assert f'  "runner_sha": "{sha}",' in out.splitlines()


def test_add_is_refused_while_lock_held(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)

    with TaskStore(store).tick_lock():
        code, _, err = run_cli(capsys, *base, "add", "Blocked")

    assert code == 1
    assert "held" in err
    assert task_dirs(store) == []


def test_status_json_reports_the_waiting_gate_kind(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    run_cli(capsys, *base, "add", "At the gate")
    task_path = next(store.glob("T-0001-*")) / "task.yaml"
    raw = yaml.safe_load(task_path.read_text(encoding="utf-8"))
    raw |= {"stage": "human_review", "status": Status.WAITING.value}
    task_path.write_text(yaml.safe_dump(raw), encoding="utf-8")

    _, out, _ = run_cli(capsys, *base, "status", "--json")

    task = json.loads(out)["tasks"][0]
    assert (task["stage"], task["status"], task["waiting_gate_kind"]) == (
        "human_review",
        "waiting",
        "publish_pr",
    )


def test_reject_help_describes_respec_as_restart_from_the_first_stage(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, _ = run_cli(capsys, "reject", "--help")

    assert code == 0
    assert "restart from the first pipeline stage" in " ".join(out.split())


def test_a_new_task_pins_the_gate_note_from_the_customizations_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    custom = tmp_path / "customizations"
    (custom / "templates").mkdir(parents=True)
    (custom / "templates" / "gate.md").write_text("Сделано: <строка>\n", encoding="utf-8")
    monkeypatch.setenv("CODE_FACTORY_CUSTOMIZATIONS_DIR", str(custom))

    code, _, _ = run_cli(capsys, *base, "add", "Add retry cap")

    assert code == 0
    assert TaskStore(store).load_pinned("T-0001").pipeline.gate_note == "Сделано: <строка>\n"


def test_without_the_customizations_env_the_shipped_gate_note_is_pinned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    monkeypatch.delenv("CODE_FACTORY_CUSTOMIZATIONS_DIR", raising=False)

    run_cli(capsys, *base, "add", "Add retry cap")

    assert TaskStore(store).load_pinned("T-0001").pipeline.gate_note == default_pipeline().gate_note


def write_pause(store: Path, until: datetime) -> None:
    TaskStore(store).write_usage_pause(
        UsagePause(
            until=until,
            hit_at=until - timedelta(minutes=60),
            task_id="T-0001",
            run_id="implement:1",
        )
    )


def test_usage_limit_unpause_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    write_pause(store, datetime.now(UTC) + timedelta(minutes=30))

    first = run_cli(capsys, *base, "unpause")
    second = run_cli(capsys, *base, "unpause")

    assert first[:2] == (0, "usage pause cleared\n")
    assert second[:2] == (0, "not paused\n")
    assert not (store / "usage_pause.json").exists()


def test_status_shows_an_active_usage_pause_in_text_and_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    run_cli(capsys, *base, "add", "Paused")
    until = datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=30)
    write_pause(store, until)

    _, text, _ = run_cli(capsys, *base, "status")
    _, out, _ = run_cli(capsys, *base, "status", "--json")

    assert text.splitlines()[-1] == f"usage pause until {until.isoformat()}"
    assert json.loads(out)["usage_pause_until"] == until.isoformat()


def test_status_ignores_an_expired_or_absent_usage_pause(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    run_cli(capsys, *base, "add", "Not paused")

    _, absent, _ = run_cli(capsys, *base, "status", "--json")
    write_pause(store, datetime.now(UTC) - timedelta(minutes=1))
    _, expired, _ = run_cli(capsys, *base, "status", "--json")
    _, text, _ = run_cli(capsys, *base, "status")

    assert json.loads(absent)["usage_pause_until"] is None
    assert json.loads(expired)["usage_pause_until"] is None
    assert "usage pause" not in text


DECISION_ID = "T-0001-discuss-4"


def enable_manager(store: Path) -> None:
    set_config_block(
        TaskStore(store),
        yolo=True,
        verifier={"provider": "codex", "model": "gpt-5"},
        manager={"mode": "shadow"},
    )


def seed_manager_run(store: Path) -> ManagerStore:
    manager_store = ManagerStore(store, None)
    manager_store.write_run(
        ManagerRun(
            decision_id=DECISION_ID,
            task_id="T-0001",
            stage="discuss",
            kind=CandidateKind.GATE,
            journal_len=4,
            branch="cf/T-0001-sample-task",
            thread_id="thread-9",
            agent_run_id=None,
            started_at=FIXED_NOW,
        )
    )
    return manager_store


def verdict_args(base: list[str], decision_id: str, file: Path) -> list[str]:
    return [*base, "manager", "verdict", decision_id, "--file", str(file)]


def test_manager_verdict_writes_a_valid_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    manager_store = seed_manager_run(store)
    file = tmp_path / "verdict.json"
    file.write_text(
        json.dumps({"verdict": "approve", "reason": "checks are concrete", "clauses": ["C1"]}),
        encoding="utf-8",
    )

    code, out, _ = run_cli(capsys, *verdict_args(base, DECISION_ID, file))

    assert code == 0
    assert DECISION_ID in out
    assert manager_store.read_verdict(DECISION_ID) == ManagerVerdict(
        verdict=VerdictKind.APPROVE, reason="checks are concrete", clauses=["C1"]
    )


def test_manager_verdict_rejects_reject_without_notes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    manager_store = seed_manager_run(store)
    file = tmp_path / "verdict.json"
    file.write_text(json.dumps({"verdict": "reject", "reason": "vague"}), encoding="utf-8")

    code, out, err = run_cli(capsys, *verdict_args(base, DECISION_ID, file))

    assert code == cli.EXIT_OPERATION_ERROR
    assert "reject_notes" in err
    assert out == ""
    assert manager_store.read_verdict(DECISION_ID) is None


def test_manager_verdict_refuses_a_blank_clause(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    manager_store = seed_manager_run(store)
    file = tmp_path / "verdict.json"
    file.write_text(
        json.dumps({"verdict": "approve", "reason": "fits", "clauses": ["  "]}), encoding="utf-8"
    )

    code, out, err = run_cli(capsys, *verdict_args(base, DECISION_ID, file))

    assert code == cli.EXIT_OPERATION_ERROR
    assert "blank" in err
    assert out == ""
    assert manager_store.read_verdict(DECISION_ID) is None


def test_manager_verdict_refuses_unknown_decision(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    manager_store = seed_manager_run(store)
    file = tmp_path / "verdict.json"
    file.write_text(json.dumps({"verdict": "approve", "reason": "fits"}), encoding="utf-8")

    code, _, err = run_cli(capsys, *verdict_args(base, "T-0009-plan-1", file))

    assert code == cli.EXIT_OPERATION_ERROR
    assert "T-0009-plan-1" in err
    assert manager_store.read_verdict("T-0009-plan-1") is None


def test_manager_verdict_refuses_an_unreadable_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    seed_manager_run(store)

    code, _, err = run_cli(capsys, *verdict_args(base, DECISION_ID, tmp_path / "absent.json"))

    assert code == cli.EXIT_OPERATION_ERROR
    assert "absent.json" in err


def test_manager_run_without_global_soul_exits_nonzero_naming_the_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    enable_manager(store)
    customizations = tmp_path / "customizations"
    customizations.mkdir()
    monkeypatch.setenv("CODE_FACTORY_CUSTOMIZATIONS_DIR", str(customizations))

    code, out, err = run_cli_with_fakes(capsys, *base, "manager", "run")

    assert code == cli.EXIT_OPERATION_ERROR
    assert str(customizations / "soul.md") in err
    assert out == ""


def test_manager_run_prints_the_typed_soul_error_and_exits_nonzero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    enable_manager(store)
    customizations = tmp_path / "customizations"
    customizations.mkdir()
    (customizations / "soul.md").write_bytes(b"\xff\xfe soul")
    monkeypatch.setenv("CODE_FACTORY_CUSTOMIZATIONS_DIR", str(customizations))

    code, out, err = run_cli_with_fakes(capsys, *base, "manager", "run")

    assert code == cli.EXIT_OPERATION_ERROR
    assert err.startswith("code-factory: ")
    assert str(customizations / "soul.md") in err
    assert "not valid UTF-8" in err
    assert "Traceback" not in err
    assert out == ""


def test_manager_run_without_a_manager_section_does_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)

    code, out, _ = run_cli_with_fakes(capsys, *base, "manager", "run")

    assert code == 0
    assert out.strip() == "manager: 0 started, 0 settled, 0 skipped"


def test_manager_run_archives_a_decided_thread_through_the_token_configured_ide(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    enable_manager(store)
    assert run_cli(capsys, *base, "add", "Add retry cap")[0] == 0
    customizations = tmp_path / "customizations"
    customizations.mkdir()
    (customizations / "soul.md").write_text("Approve concrete specs.", encoding="utf-8")
    monkeypatch.setenv("CODE_FACTORY_CUSTOMIZATIONS_DIR", str(customizations))
    manager_store = seed_manager_run(store)
    manager_store.append_record(
        DecisionRecord(
            kind="decision",
            decision_id=DECISION_ID,
            task_id="T-0001",
            stage="discuss",
            journal_len=4,
            mode=ManagerMode.SHADOW,
            verdict=ManagerVerdict(verdict=VerdictKind.APPROVE, reason="fits"),
            soul_hash="abc123",
            thread_id="thread-9",
            is_applied=False,
            forced_reason=None,
            at=FIXED_NOW,
        )
    )
    tokenless = FakeAgentIDE(
        metadata_error=ThreadMetadataUnavailable("t3 token", "no token file configured")
    )
    token_configured = FakeAgentIDE()

    code, _, _ = run_cli_with_fakes(
        capsys,
        *base,
        "manager",
        "run",
        ide=tokenless,
        collaborators=fake_collaborators(ide=token_configured),
    )

    assert code == 0
    assert token_configured.organized == [("thread-9", Organize.ARCHIVE)]
    assert tokenless.organized == []


def test_manager_report_prints_per_verdict_lines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    manager_store = ManagerStore(store, None)
    manager_store.append_record(
        DecisionRecord(
            kind="decision",
            decision_id=DECISION_ID,
            task_id="T-0001",
            stage="discuss",
            journal_len=4,
            mode=ManagerMode.SHADOW,
            verdict=ManagerVerdict(verdict=VerdictKind.APPROVE, reason="fits"),
            soul_hash="abc123",
            thread_id=None,
            is_applied=False,
            forced_reason=None,
            at=FIXED_NOW,
        )
    )
    manager_store.append_record(
        HumanOutcomeRecord(
            kind="human_outcome", decision_id=DECISION_ID, outcome=VerdictKind.APPROVE, at=FIXED_NOW
        )
    )

    code, out, _ = run_cli(capsys, *base, "manager", "report")

    assert code == 0
    assert out.splitlines()[0] == "approve: the human approved 1 of 1"
    assert out.splitlines()[1].startswith("reject: ")


def test_manager_desk_prints_the_thread_id_and_is_idempotent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "store"
    base = init_store(capsys, store)
    enable_manager(store)
    ide = FakeAgentIDE()

    first = run_cli_with_fakes(capsys, *base, "manager", "desk", ide=ide)
    second = run_cli_with_fakes(capsys, *base, "manager", "desk", ide=ide)

    assert first[0] == second[0] == 0
    assert first[1] == second[1]
    assert first[1].strip() == ManagerStore(store, None).read_desk_thread()
    assert len(ide.started) == 1
