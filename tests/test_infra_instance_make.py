import os
import re
import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from shell import ProcessResult, run
from stubs import write_script

REPO_ROOT = Path(__file__).parents[1]
INSTANCES = REPO_ROOT / "instances"
FACTORY_GOALS = (
    "factory.up",
    "factory.down",
    "factory.logs",
    "factory.shell",
    "factory.pair",
    "factory.codex-login",
)
COMPOSE_FILE = re.compile(r"-f (\S+\.yml|\S+\.yaml)")
BASE_FILES = ["compose.yaml", "instance.override.yml"]
UNSET_VARIABLES = (
    "FACTORY_GH_TOKEN",
    "FACTORY_CLAUDE_TOKEN",
    "TELEGRAM_BOT_TOKEN",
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


PROBE = "--eval=probe: ; @echo $$CF_INSTANCE"


@pytest.mark.parametrize("selector", [[], ["INSTANCE=demo"]])
def test_the_runtime_cf_instance_reaches_recipes_unchanged(selector: list[str]) -> None:
    result = make("probe", PROBE, *selector, extra_env={"CF_INSTANCE": "spike"})

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "spike"


def write_env(name: str, *lines: str) -> None:
    (INSTANCES / name / ".env").write_text(
        "\n".join((f"INSTANCE_NAME={name}", *lines, "")), "utf-8"
    )


def compose_files(goal: str, name: str) -> list[str]:
    result = make("-n", goal, f"INSTANCE={name}")
    assert result.returncode == 0, result.stderr
    return [Path(path).name for path in COMPOSE_FILE.findall(result.stdout)]


@pytest.mark.parametrize("goal", FACTORY_GOALS)
def test_the_switch_adds_the_host_docker_file_after_the_instance_override(
    instance: str, goal: str
) -> None:
    write_env(instance, "INSTANCE_HOST_DOCKER=1", "INSTANCE_DOCKER_GID=998")

    assert compose_files(goal, instance) == [*BASE_FILES, "host-docker.override.yml"]


@pytest.mark.parametrize(
    "lines",
    [
        [],
        ["# INSTANCE_HOST_DOCKER=1"],
        ["INSTANCE_HOST_DOCKER="],
        ["INSTANCE_HOST_DOCKER=1 # on"],
        ["X_INSTANCE_HOST_DOCKER=1"],
    ],
)
def test_without_the_exact_switch_line_the_files_are_the_base_ones(
    instance: str, lines: list[str]
) -> None:
    write_env(instance, *lines)

    assert compose_files("factory.down", instance) == BASE_FILES
    down = make("-n", "factory.down", f"INSTANCE={instance}").stdout
    assert down.rstrip().endswith("infra/factory/instance.override.yml down")
    assert "host-docker" not in down


def test_an_instance_with_no_env_file_gets_the_base_files() -> None:
    assert compose_files("factory.down", "t-no-such-instance") == BASE_FILES


def test_one_instance_switch_does_not_leak_into_another(instance: str) -> None:
    write_env(instance, "INSTANCE_HOST_DOCKER=1", "INSTANCE_DOCKER_GID=998")

    assert compose_files("factory.down", "demo") == BASE_FILES


def guard(name: str) -> ProcessResult:
    return make("factory.down", f"INSTANCE={name}", "FACTORY_COMPOSE=true")


@pytest.mark.parametrize("gid", [None, "INSTANCE_DOCKER_GID=", "INSTANCE_DOCKER_GID=docker"])
def test_the_switch_without_a_numeric_group_id_is_refused(instance: str, gid: str | None) -> None:
    write_env(instance, "INSTANCE_HOST_DOCKER=1", *([gid] if gid else []))

    result = guard(instance)

    assert result.returncode != 0
    assert "INSTANCE_HOST_DOCKER=1" in result.stdout + result.stderr
    assert "INSTANCE_DOCKER_GID" in result.stdout + result.stderr


@pytest.mark.parametrize("value", ["0", "true", '"1"', "1 ", "yes", "11"])
def test_any_switch_value_but_one_or_empty_is_refused(instance: str, value: str) -> None:
    write_env(instance, f"INSTANCE_HOST_DOCKER={value}", "INSTANCE_DOCKER_GID=998")

    result = guard(instance)

    assert result.returncode != 0
    assert "INSTANCE_HOST_DOCKER" in result.stdout + result.stderr


@pytest.mark.parametrize(
    "lines",
    [
        [],
        ["INSTANCE_HOST_DOCKER="],
        ["INSTANCE_HOST_DOCKER=", "INSTANCE_DOCKER_GID=oops"],
        ["INSTANCE_HOST_DOCKER=1", "INSTANCE_DOCKER_GID=998"],
    ],
)
def test_the_guard_passes_for_no_switch_an_empty_switch_and_a_complete_one(
    instance: str, lines: list[str]
) -> None:
    write_env(instance, *lines)

    assert guard(instance).returncode == 0
