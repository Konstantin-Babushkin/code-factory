import os
import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from stubs import write_script

from code_factory.process import ProcessResult, run

REPO_ROOT = Path(__file__).parents[1]
INSTANCES = REPO_ROOT / "instances"
FACTORY_GOALS = (
    "factory.up",
    "factory.down",
    "factory.logs",
    "factory.shell",
    "factory.pair",
    "factory.codex-login",
    "factory.daemon",
)
UNSET_VARIABLES = (
    "FACTORY_GH_TOKEN",
    "FACTORY_CLAUDE_TOKEN",
    "TELEGRAM_BOT_TOKEN",
    "CODE_FACTORY_TASKS_DIR",
)


def make(*arguments: str, extra_env: dict[str, str] | None = None) -> ProcessResult:
    env = {"PATH": os.environ["PATH"], "HOME": "/nonexistent"} | (extra_env or {})
    return run(("make", "-s", *arguments), cwd=REPO_ROOT, env=env, timeout=60)


@pytest.fixture
def instance() -> Iterator[str]:
    name = f"t-{uuid.uuid4().hex[:8]}"
    folder = INSTANCES / name
    folder.mkdir(parents=True)
    (folder / ".env").write_text(f"INSTANCE_NAME={name}\n", encoding="utf-8")
    yield name
    shutil.rmtree(folder)


@pytest.mark.parametrize("goal", FACTORY_GOALS)
def test_goals_without_an_instance_drive_the_radar_instance(goal: str) -> None:
    result = make("-n", goal)

    assert result.returncode == 0, result.stderr
    assert "docker compose -p radar " in result.stdout
    assert f"--env-file {REPO_ROOT}/instances/radar/.env" in result.stdout
    assert f"-f {REPO_ROOT}/infra/factory/instance.override.yml" in result.stdout


@pytest.mark.parametrize("goal", FACTORY_GOALS)
def test_instance_goals_run_compose_for_that_instance_only(goal: str) -> None:
    result = make("-n", goal, "INSTANCE=demo")

    assert result.returncode == 0, result.stderr
    assert "docker compose -p demo " in result.stdout
    assert f"--env-file {REPO_ROOT}/instances/demo/.env" in result.stdout
    assert f"-f {REPO_ROOT}/infra/factory/instance.override.yml" in result.stdout
    for name in UNSET_VARIABLES:
        assert f"-u {name}" in result.stdout


def test_an_exported_instance_does_not_redirect_the_radar_instance() -> None:
    result = make("-n", "factory.down", extra_env={"INSTANCE": "demo"})

    assert "docker compose -p radar " in result.stdout
    assert "-p demo" not in result.stdout


@pytest.mark.parametrize(
    ("value", "message"),
    [("", "INSTANCE= is empty"), ("Bad_Name", "Bad INSTANCE"), ("../x", "Bad INSTANCE")],
)
def test_bad_instance_names_are_refused_before_compose(value: str, message: str) -> None:
    result = make("factory.down", f"INSTANCE={value}", "FACTORY_COMPOSE=false")

    assert result.returncode != 0
    assert message in result.stdout + result.stderr


def test_an_instance_without_its_env_file_is_refused() -> None:
    result = make("factory.down", f"INSTANCE=t-{uuid.uuid4().hex[:8]}", "FACTORY_COMPOSE=false")

    assert result.returncode != 0
    assert "is missing" in result.stdout + result.stderr


def test_an_env_file_naming_another_instance_is_refused(instance: str) -> None:
    (INSTANCES / instance / ".env").write_text("INSTANCE_NAME=other\n", encoding="utf-8")

    result = make("factory.down", f"INSTANCE={instance}", "FACTORY_COMPOSE=false")

    assert result.returncode != 0
    assert f"must be {instance}" in result.stdout + result.stderr


def test_a_valid_instance_reaches_compose(instance: str, tmp_path: Path) -> None:
    record = tmp_path / "record"
    stub = write_script(tmp_path / "compose-stub", f'echo "$*" >> {record}')

    result = make("factory.down", f"INSTANCE={instance}", f"FACTORY_COMPOSE={stub}")

    assert result.returncode == 0, result.stderr
    assert record.read_text(encoding="utf-8").splitlines() == ["down"]


def test_up_names_the_instance_env_file_when_a_token_is_missing(instance: str) -> None:
    result = make("factory.up", f"INSTANCE={instance}", "FACTORY_COMPOSE=false")

    assert result.returncode != 0
    assert f"FACTORY_GH_TOKEN is not set in instances/{instance}/.env" in (
        result.stdout + result.stderr
    )


def test_update_drives_the_radar_instance_by_default() -> None:
    result = make("-n", "factory.update", extra_env={"INSTANCE": "demo"})

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines()[-1] == "infra/factory/update.sh radar"
