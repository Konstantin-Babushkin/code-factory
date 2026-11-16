import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from factories import (
    init_store,
    make_task,
    run_cli,
    seed_task,
    set_config_block,
    snapshot_store,
    without_last_tick,
)

from code_factory.models import (
    DaySpend,
    Pipeline,
    ProducesSpec,
    StageKind,
    StageSpec,
    Task,
    TaskKind,
)
from code_factory.pipeline import default_pipeline
from code_factory.status import Status
from code_factory.task_store import DAY_SPEND_FILE, TaskStore

S = Status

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
    review = [make_task(S.WAITING, stage="human_review", task_id=f"T-{n:04d}") for n in range(4, 9)]
    store = store_with(
        tmp_path,
        make_task(S.QUEUED, task_id="T-0001", priority=2, attempt=2),
        make_task(S.QUEUED, task_id="T-0002", priority=1, kind=TaskKind.DEBT),
        make_task(S.QUEUED, stage="implement", task_id="T-0003"),
        *review,
        make_task(S.HELD, task_id="T-0009", resume_status=S.QUEUED),
        make_task(S.DONE, task_id="T-0010"),
    )
    broken = store.tasks_dir / "T-0011-broken"
    broken.mkdir()
    (broken / "task.yaml").write_text("not: [valid", encoding="utf-8")
    return store


def test_show_prints_record_brief_and_journal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    task = make_task(S.WAITING, stage="discuss").model_copy(
        update={"pr_url": "https://github.com/o/r/pull/7", "cost_usd": 1.25}
    )
    store = store_with(tmp_path, task)
    run_cli(capsys, *base_args(store), "approve", "T-0001")

    code, out, _ = run_cli(capsys, *base_args(store), "show", "T-0001")

    assert code == 0
    for line in (
        "id: T-0001",
        "stage: plan",
        "status: queued",
        "priority: 2",
        "pr_url: https://github.com/o/r/pull/7",
        "cost_usd: 1.25",
        BRIEF,
        "- -> discuss:waiting  seeded",
        "discuss:waiting -> plan:queued  operator approve",
    ):
        assert line in out


def test_show_lists_each_pipeline_artifact_then_questions_and_answers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task(S.WAITING, stage="human_review"))
    code, out, _ = run_cli(capsys, *base_args(store), "show", "T-0001")
    assert code == 0
    headers = [line for line in out.splitlines() if line.startswith("artifact ")]
    assert headers == [
        f"artifact {stage.produces.name} ({stage.name}): none"
        for stage in default_pipeline().stages
        if stage.produces is not None
    ]
    assert "questions: none" in out.splitlines()
    assert "answers: none" in out.splitlines()

    store.write_artifact("T-0001", "spec", SPEC)
    store.write_artifact("T-0001", "verdict", VERDICT)
    store.write_questions("T-0001", "Which database?")
    store.append_answers("T-0001", "## Answers", "SQLite")

    code, out, _ = run_cli(capsys, *base_args(store), "show", "T-0001")

    assert code == 0
    assert f"artifact spec (discuss):\n{SPEC}" in out
    assert f"artifact verdict (ai_review):\n{VERDICT}" in out
    assert "artifact plan (plan): none" in out
    assert "questions:\nWhich database?" in out
    assert "answers:\n\n## Answers\n\nSQLite" in out
    assert "spec: none" not in out
    assert "verdict: none" not in out


def test_show_follows_a_renamed_artifact_of_the_pinned_pipeline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sketch = StageSpec(
        name="sketch",
        kind=StageKind.AGENT,
        prompt="discuss.md",
        produces=ProducesSpec(name="design_note"),
    )
    store = init_store(tmp_path / "store")
    seed_task(
        store,
        make_task(S.QUEUED, stage="sketch"),
        brief=BRIEF,
        pipeline=Pipeline(stages=[sketch], prompts={"sketch": "x"}),
    )
    store.write_artifact("T-0001", "design_note", SPEC)

    code, out, _ = run_cli(capsys, *base_args(store), "show", "T-0001")

    assert code == 0
    assert [line for line in out.splitlines() if line.startswith("artifact ")] == [
        "artifact design_note (sketch):"
    ]
    assert SPEC in out
    assert "spec:" not in out
    assert "verdict:" not in out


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
    feature_line = "T-0001  dispatch  discuss  slot_free"
    debt_line = "T-0002  dispatch  discuss  slot_free"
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


def test_tick_dry_run_reports_stop(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store = mixed_store(tmp_path)
    store.request_stop()
    before = snapshot_store(store.tasks_dir)

    code, out, _ = run_cli(capsys, *base_args(store), "tick", "--dry-run")

    assert code == 0
    assert out == "tick stopped: STOP present\n"
    assert snapshot_store(store.tasks_dir) == before


def budgeted_store(tmp_path: Path) -> TaskStore:
    store = store_with(tmp_path, make_task(S.QUEUED, task_id="T-0001"))
    set_config_block(store, budget_usd={"per_day": 5})
    return store


def logged_events(err: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in err.splitlines() if line.startswith("{")]


def test_tick_dry_run_skips_on_daily_budget(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = budgeted_store(tmp_path)
    store.write_day_spend(DaySpend(day=datetime.now(UTC).date(), usd=6.0))

    code, out, err = run_cli(capsys, *base_args(store), "tick", "--dry-run")

    assert code == 0
    assert "T-0001  skip  -  daily_budget" in out.splitlines()
    [reached] = [e for e in logged_events(err) if e["event"] == "daily budget reached"]
    assert reached["cost_usd"] == 6.0


def test_tick_dry_run_ignores_day_spend_of_another_day(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = budgeted_store(tmp_path)
    yesterday = datetime.now(UTC).date() - timedelta(days=1)
    store.write_day_spend(DaySpend(day=yesterday, usd=6.0))

    code, out, _ = run_cli(capsys, *base_args(store), "tick", "--dry-run")

    assert code == 0
    assert "T-0001  dispatch  discuss  slot_free" in out.splitlines()


def test_tick_dry_run_with_unreadable_day_spend_still_prints_decisions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = budgeted_store(tmp_path)
    (store.tasks_dir / DAY_SPEND_FILE).write_text("garbage", encoding="utf-8")

    code, out, err = run_cli(capsys, *base_args(store), "tick", "--dry-run")

    assert code == 0
    assert "T-0001  dispatch  discuss  slot_free" in out.splitlines()
    assert [e for e in logged_events(err) if e["event"] == "day spend unreadable"]


def test_tick_without_dry_run_on_a_store_without_tasks_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path / "store")
    before = snapshot_store(store.tasks_dir)

    code, _, _ = run_cli(capsys, *base_args(store), "tick")

    assert code == 0
    assert without_last_tick(snapshot_store(store.tasks_dir)) == before
    assert store.read_last_tick_at() is not None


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
    assert first["stage"] == "discuss"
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
    store = store_with(tmp_path, make_task(S.QUEUED))
    damage(task_dir_of(store, "T-0001"))
    before = snapshot_store(store.tasks_dir)

    code, _, err = run_cli(capsys, *base_args(store), "show", "T-0001")

    assert code == 1
    assert err.startswith("code-factory: ")
    assert expected in err
    assert snapshot_store(store.tasks_dir) == before


def write_stage_caps(store: TaskStore, caps: dict[str, int]) -> None:
    config: dict[str, object] = yaml.safe_load(store.config_path.read_text(encoding="utf-8"))
    config["stage_caps"] = caps
    store.config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")


def unknown_key_warnings(err: str) -> list[dict[str, str]]:
    lines = [json.loads(line) for line in err.splitlines() if line.startswith("{")]
    return [line for line in lines if line["event"] == "config stage key unknown"]


def test_tick_dry_run_warns_about_a_config_key_no_pinned_pipeline_defines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task())
    _, plain_out, _ = run_cli(capsys, *base_args(store), "tick", "--dry-run")
    write_stage_caps(store, {"deploy": 1})

    code, out, err = run_cli(capsys, *base_args(store), "tick", "--dry-run")

    assert code == 0
    assert out == plain_out
    [warning] = unknown_key_warnings(err)
    assert warning["level"] == "warning"
    assert "stage_caps names unknown stage deploy" in warning["reason"]


def test_tick_dry_run_does_not_warn_about_a_known_config_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path, make_task())
    write_stage_caps(store, {"implement": 2})

    code, _, err = run_cli(capsys, *base_args(store), "tick", "--dry-run")

    assert code == 0
    assert unknown_key_warnings(err) == []


def test_tick_dry_run_does_not_warn_without_a_loaded_task(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = store_with(tmp_path)
    write_stage_caps(store, {"deploy": 1})

    code, _, err = run_cli(capsys, *base_args(store), "tick", "--dry-run")

    assert code == 0
    assert unknown_key_warnings(err) == []
