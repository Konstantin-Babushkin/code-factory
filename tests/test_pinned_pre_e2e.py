import json
from pathlib import Path

import pytest
import yaml
from factories import init_store, make_task, run_cli, seed_task
from tick_harness import PLAN, REVIEW_ARTIFACTS, TASK_ID, rig_for

from code_factory.models import Pipeline, StageKind, T3Config, VerifierConfig
from code_factory.pipeline import default_pipeline, parse_pinned
from code_factory.status import Status

PINNED_FILE = Path(__file__).parent / "fixtures" / "pinned_pre_e2e" / "pipeline.yaml"
SECOND_THREAD = "thread-2"
E2E_ARTIFACTS = {"e2e_log"}


def pinned_pipeline() -> Pipeline:
    return parse_pinned(yaml.safe_load(PINNED_FILE.read_text(encoding="utf-8")))


def old_artifacts() -> dict[str, dict[str, object]]:
    return {name: body for name, body in REVIEW_ARTIFACTS.items() if name not in E2E_ARTIFACTS}


def verifier_stage() -> str:
    return next(stage.name for stage in pinned_pipeline().stages if stage.verifier)


def publish_stage() -> str:
    stage = next(s for s in pinned_pipeline().stages if s.kind is StageKind.PUBLISH_PR)
    return stage.name


def test_the_fixture_has_no_e2e_stage_and_no_e2e_fields() -> None:
    pinned = pinned_pipeline()
    shipped = default_pipeline()

    assert {stage.name for stage in shipped.stages} - {stage.name for stage in pinned.stages} == {
        "run_e2e"
    }
    assert not any(stage.e2e or stage.declares_e2e for stage in pinned.stages)
    spec = next(s.produces for s in pinned.stages if s.produces and s.produces.name == "spec")
    assert spec is not None
    assert not {"e2e_tests", "e2e_waiver"} & set(spec.fields)


def test_a_task_pinned_before_e2e_loads_and_shows_in_status(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = init_store(tmp_path / "store")
    stage = verifier_stage()
    seed_task(store, make_task(Status.QUEUED, stage=stage), pipeline=pinned_pipeline())

    code, out, _ = run_cli(capsys, "--tasks-dir", str(store.tasks_dir), "status", "--json")

    assert code == 0
    assert [(t["id"], t["stage"]) for t in json.loads(out)["tasks"]] == [(TASK_ID, stage)]


def test_tick_runs_the_pinned_verifier_stage_without_an_e2e_log(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.configure(
        t3=T3Config(provider="claudeAgent", model="claude-opus-5-5"),
        verifier=VerifierConfig(provider="claudeAgent", model="claude-sonnet-5-5"),
    )
    stage = verifier_stage()
    artifacts = {k: v for k, v in old_artifacts().items() if k != "verdict"}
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


def test_tick_runs_the_pinned_publish_stage_to_the_human_gate(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    stage = publish_stage()
    rig.seed(stage, artifacts=old_artifacts(), pipeline=pinned_pipeline())

    rig.tick()
    rig.tick()

    task = rig.task()
    assert (task.status, task.stage) == (Status.WAITING, stage)
    assert task.pr_url == "https://code.example/o/r/pull/1"
