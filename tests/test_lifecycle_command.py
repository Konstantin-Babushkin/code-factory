from pathlib import Path

import pytest
import yaml
from factories import init_store, run_cli

from code_factory.models import GateMode, PipelineFile, ProducesSpec, StageKind, StageSpec
from code_factory.pipeline import default_stages
from code_factory.task_store import TaskStore

DEFAULT_NAMES = (
    "discuss, plan, implement, rebase, run_checks, run_e2e, ai_review, acceptance_run, human_review"
)
DEFAULT_GATED_NAMES = (
    "discuss(human), plan(human), implement, rebase, run_checks, run_e2e, ai_review, "
    "acceptance_run, human_review(human)"
)


def write_override(store: TaskStore, lifecycle: object) -> None:
    config: dict[str, object] = yaml.safe_load(store.config_path.read_text(encoding="utf-8"))
    config["lifecycle"] = lifecycle
    store.config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")


def write_pr_body(store: TaskStore) -> None:
    store.templates_dir.mkdir(exist_ok=True)
    (store.templates_dir / "pr_body.md").write_text("$task\n", encoding="utf-8")


def criterion_four_override(command: str = "uv run lint-imports") -> list[StageSpec]:
    stages = [stage for stage in default_stages() if not stage.acceptance]
    stages = [
        stage.model_copy(
            update={"consumes": [name for name in stage.consumes if name != "acceptance_report"]}
        )
        for stage in stages
    ]
    first_command = next(i for i, stage in enumerate(stages) if stage.kind is StageKind.COMMAND)
    contracts = StageSpec(
        name="import_contracts",
        kind=StageKind.COMMAND,
        run=command,
        produces=ProducesSpec(name="import_log"),
        on_fail="implement",
    )
    return [*stages[: first_command + 1], contracts, *stages[first_command + 1 :]]


def override_as_yaml(stages: list[StageSpec]) -> list[object]:
    dumped: dict[str, list[object]] = yaml.safe_load(
        PipelineFile(lifecycle=stages).model_dump_json(exclude_defaults=True)
    )
    return dumped["lifecycle"]


def check(capsys: pytest.CaptureFixture[str], root: Path) -> tuple[int, str, str]:
    return run_cli(capsys, "--tasks-dir", str(root), "lifecycle", "check")


def test_dump_prints_the_shipped_default_pipeline(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run_cli(capsys, "lifecycle", "dump")

    pipeline_file = PipelineFile.model_validate(yaml.safe_load(out))
    assert code == 0
    assert [stage.name for stage in pipeline_file.lifecycle] == DEFAULT_NAMES.split(", ")
    assert pipeline_file.lifecycle == default_stages()


def test_dump_needs_no_task_store(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CODE_FACTORY_TASKS_DIR", raising=False)

    code, out, _ = run_cli(capsys, "lifecycle", "dump")

    assert code == 0
    assert "name: ai_review" in out


def test_check_reports_default_when_no_override(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init_store(tmp_path)

    code, out, _ = check(capsys, tmp_path)

    assert code == 0
    assert f"pipeline ok (default): {DEFAULT_GATED_NAMES}" in out.splitlines()


def test_check_warns_when_an_e2e_stage_has_no_suite_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init_store(tmp_path)

    code, out, err = check(capsys, tmp_path)

    assert code == 0
    assert out.startswith("pipeline ok")
    assert "warning: target.e2e_command is unset" in err
    assert "waive" in err


def test_check_does_not_warn_when_the_suite_command_is_set(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    config: dict[str, dict[str, object]] = yaml.safe_load(
        store.config_path.read_text(encoding="utf-8")
    )
    config["target"]["e2e_command"] = "uv run pytest -m e2e"
    store.config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    code, _, err = check(capsys, tmp_path)

    assert code == 0
    assert "warning" not in err


def test_check_shows_no_gate_on_discuss_and_plan_under_yolo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    config: dict[str, object] = yaml.safe_load(store.config_path.read_text(encoding="utf-8"))
    config["yolo"] = True
    store.config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    code, out, _ = check(capsys, tmp_path)

    names = out.splitlines()[0].removeprefix("pipeline ok (default): ").split(", ")
    assert code == 0
    assert names[:2] == ["discuss", "plan"]
    assert names[-1] == "human_review(human)"


def test_check_override_fully_replaces_default(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    write_pr_body(store)
    write_override(
        store,
        [
            {"name": "build", "kind": "agent", "prompt": "discuss.md", "consumes": ["brief"]},
            {"name": "ship", "kind": "publish_pr", "gate": "human"},
        ],
    )

    code, out, _ = check(capsys, tmp_path)

    assert code == 0
    assert "pipeline ok (override): build, ship(human)" in out.splitlines()
    assert "discuss" not in out
    assert "ai_review" not in out


def test_check_names_stage_with_unknown_kind(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    write_override(store, [{"name": "ship", "kind": "deploy"}])

    code, _, err = check(capsys, tmp_path)

    assert code == 1
    assert "stage ship" in err
    assert "kind" in err


def test_check_names_stage_with_missing_prompt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    write_override(store, [{"name": "think", "kind": "agent", "prompt": "nope.md"}])

    code, _, err = check(capsys, tmp_path)

    assert code == 1
    assert "stage think" in err
    assert "nope.md" in err


def test_check_reads_store_template_before_shipped_prompt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "think.md").write_text("Think about $task.\n", encoding="utf-8")
    write_override(store, [{"name": "think", "kind": "agent", "prompt": "think.md"}])

    code, out, _ = check(capsys, tmp_path)

    assert code == 0
    assert "pipeline ok (override): think" in out.splitlines()


def test_dump_output_pasted_as_override_passes_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    _, dumped, _ = run_cli(capsys, "lifecycle", "dump")
    write_override(store, yaml.safe_load(dumped)["lifecycle"])

    code, out, _ = check(capsys, tmp_path)

    assert code == 0
    assert f"pipeline ok (override): {DEFAULT_GATED_NAMES}" in out.splitlines()


def write_think_and_ship(store: TaskStore, root: Path, gate_field: str) -> None:
    write_pr_body(store)
    (root / "templates" / "think.md").write_text(
        "Think about $task.\n$produces_schema\n", encoding="utf-8"
    )
    write_override(
        store,
        [
            {
                "name": "think",
                "kind": "agent",
                "prompt": "think.md",
                "produces": {"name": "idea", "fields": {"score": {"type": "float"}}},
                "gate": "auto",
                "gate_field": gate_field,
            },
            {"name": "ship", "kind": "publish_pr", "consumes": ["idea"], "gate": "human"},
        ],
    )


def test_check_rejects_auto_gate_field_no_schema_declares(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_think_and_ship(init_store(tmp_path), tmp_path, "confidence")

    code, _, err = check(capsys, tmp_path)

    assert code == 1
    assert "stage think" in err
    assert "confidence" in err


def test_check_accepts_auto_gate_field_a_schema_declares(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_think_and_ship(init_store(tmp_path), tmp_path, "score")

    code, out, _ = check(capsys, tmp_path)

    assert code == 0
    assert "pipeline ok (override): think(auto), ship(human)" in out.splitlines()


def test_check_reports_every_problem_of_the_override(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "think.md").write_text(
        "Think about $task and $nope.\n", encoding="utf-8"
    )
    write_override(
        store,
        [{"name": "think", "kind": "agent", "prompt": "think.md", "on_fail": "ghost"}],
    )

    code, _, err = check(capsys, tmp_path)

    stage_lines = [
        line for line in err.splitlines() if line.startswith("code-factory: stage think")
    ]
    assert code == 1
    assert len(stage_lines) == 2
    assert "nope" in err
    assert "ghost" in err


def test_check_rejects_config_stage_key_naming_no_stage(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    config: dict[str, object] = yaml.safe_load(store.config_path.read_text(encoding="utf-8"))
    config["stage_caps"] = {"deploy": 1}
    store.config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    code, _, err = check(capsys, tmp_path)

    assert code == 1
    assert "stage_caps" in err
    assert "deploy" in err


CRITERION_FOUR_NAMES = (
    "discuss(human), plan(human), implement, rebase, run_checks, import_contracts, run_e2e, "
    "ai_review, human_review(human)"
)


def test_criterion_four_override_keeps_both_human_gates_before_the_code_runs() -> None:
    by_name = {stage.name: stage for stage in criterion_four_override()}

    assert by_name["discuss"].gate is GateMode.HUMAN
    assert by_name["plan"].gate is GateMode.HUMAN
    assert by_name["human_review"].gate is GateMode.HUMAN
    assert by_name["human_review"].consumes == [
        "spec",
        "implementation",
        "verify_log",
        "e2e_log",
        "verdict",
    ]


def test_criterion_four_override_passes_check_with_the_shipped_pr_body(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    write_override(store, override_as_yaml(criterion_four_override()))

    code, out, _ = check(capsys, tmp_path)

    assert code == 0
    assert f"pipeline ok (override): {CRITERION_FOUR_NAMES}" in out.splitlines()


def test_a_store_pr_body_naming_a_dropped_artifact_is_a_check_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    store.templates_dir.mkdir(exist_ok=True)
    (store.templates_dir / "pr_body.md").write_text("$acceptance_report\n", encoding="utf-8")
    write_override(store, override_as_yaml(criterion_four_override()))

    code, _, err = check(capsys, tmp_path)

    assert code == 1
    assert "human_review" in err
    assert "$acceptance_report" in err
