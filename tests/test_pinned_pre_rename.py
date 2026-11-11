import json
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml
from factories import init_store, make_task, run_cli, seed_task, set_config_block
from tick_harness import PLAN, REVIEW_ARTIFACTS, TASK_ID, rig_for

from code_factory.models import Pipeline, StageKind, StageSpec, T3Config, VerifierConfig
from code_factory.pipeline import default_pipeline, parse_pinned
from code_factory.status import Status

PINNED_FILE = Path(__file__).parent / "fixtures" / "pinned_pre_rename" / "pipeline.yaml"
SECOND_THREAD = "thread-2"


def pinned_pipeline() -> Pipeline:
    return parse_pinned(yaml.safe_load(PINNED_FILE.read_text(encoding="utf-8")))


def old_stage(pipeline: Pipeline, is_wanted: Callable[[StageSpec], bool]) -> str:
    return next(stage.name for stage in pipeline.stages if is_wanted(stage))


def old_command_stage() -> str:
    return old_stage(pinned_pipeline(), lambda stage: stage.kind is StageKind.COMMAND)


def old_verifier_stage() -> str:
    return old_stage(pinned_pipeline(), lambda stage: stage.verifier)


def old_publish_stage() -> str:
    return old_stage(pinned_pipeline(), lambda stage: stage.kind is StageKind.PUBLISH_PR)


def test_the_fixture_holds_stage_names_the_shipped_pipeline_no_longer_has() -> None:
    shipped = {stage.name for stage in default_pipeline().stages}

    renamed = {old_command_stage(), old_verifier_stage(), old_publish_stage()}

    assert renamed.isdisjoint(shipped)


def test_a_task_pinned_before_the_rename_loads_and_shows_in_status(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path / "store")
    stage = old_verifier_stage()
    seed_task(store, make_task(Status.QUEUED, stage=stage), pipeline=pinned_pipeline())

    pinned = store.load_pinned(TASK_ID)
    code, out, _ = run_cli(capsys, "--tasks-dir", str(store.tasks_dir), "status", "--json")

    assert [s.name for s in pinned.pipeline.stages] == [s.name for s in pinned_pipeline().stages]
    assert pinned.task.stage == stage
    assert code == 0
    assert [(t["id"], t["stage"]) for t in json.loads(out)["tasks"]] == [(TASK_ID, stage)]


def test_tick_dispatches_and_reconciles_the_old_named_verifier_stage(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.configure(
        t3=T3Config(provider="claudeAgent", model="claude-opus-5-5"),
        verifier=VerifierConfig(provider="claudeAgent", model="claude-sonnet-5-5"),
    )
    stage = old_verifier_stage()
    artifacts = {k: v for k, v in REVIEW_ARTIFACTS.items() if k != "verdict"}
    rig.seed(stage, artifacts={**artifacts, "plan": PLAN}, pipeline=pinned_pipeline())

    rig.tick()
    running = rig.task()
    rig.write_report({"outcome": "ok", "goal_met": True, "checks_run": ["read diff"], "issues": []})
    rig.ide.finish(SECOND_THREAD)
    rig.tick()

    task = rig.task()
    assert (running.status, running.stage) == (Status.RUNNING, stage)
    assert rig.artifact("verdict")["goal_met"] is True
    assert task.stage == "acceptance_run"


def test_tick_runs_the_old_named_publish_stage_to_the_human_gate(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    stage = old_publish_stage()
    rig.seed(stage, artifacts=REVIEW_ARTIFACTS, pipeline=pinned_pipeline())

    rig.tick()
    rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (Status.WAITING, stage)
    assert task.pr_url == "https://code.example/o/r/pull/1"


def test_a_config_key_with_an_old_stage_name_fails_lifecycle_check_naming_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path)
    stage = old_verifier_stage()
    set_config_block(store, stage_timeout_minutes={stage: 30})

    code, out, err = run_cli(capsys, "--tasks-dir", str(tmp_path), "lifecycle", "check")

    assert code == 1
    assert f"stage_timeout_minutes names unknown stage {stage}" in out + err
