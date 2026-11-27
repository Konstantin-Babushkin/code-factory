import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).parents[1]
INFRA = REPO_ROOT / "infra" / "factory"
HOST_DOCKER = INFRA / "host-docker.override.yml"
UNTOUCHED_FILES = (INFRA / "compose.yaml", INFRA / "instance.override.yml")
ENV_EXAMPLE = REPO_ROOT / "instances" / "example" / ".env.example"
VARIABLE = re.compile(r"\$\{(?P<name>[A-Z0-9_]+)")
SOCKET = "/var/run/docker.sock"
SHARED_PATHS = ("/home/factory/.t3/worktrees", "/home/factory/cf-live")


def factory_service() -> dict[str, object]:
    document = yaml.safe_load(HOST_DOCKER.read_text(encoding="utf-8"))
    assert list(document) == ["services"]
    assert list(document["services"]) == ["factory"]
    service: dict[str, object] = document["services"]["factory"]
    return service


def mounts() -> list[dict[str, object]]:
    volumes = factory_service()["volumes"]
    assert isinstance(volumes, list)
    return volumes


def test_the_override_only_adds_the_socket_group_binds_and_two_variables() -> None:
    assert set(factory_service()) == {"group_add", "environment", "volumes"}


def test_the_override_binds_the_host_socket_at_the_same_path() -> None:
    [socket] = [mount for mount in mounts() if mount["source"] == SOCKET]

    assert socket["type"] == "bind"
    assert socket["target"] == SOCKET
    assert socket["bind"] == {"create_host_path": False}


def test_the_worktree_and_live_roots_are_host_binds_at_the_same_absolute_path() -> None:
    shared = [mount for mount in mounts() if mount["source"] != SOCKET]

    assert sorted(str(mount["source"]) for mount in shared) == sorted(SHARED_PATHS)
    for mount in shared:
        assert mount["type"] == "bind"
        assert mount["target"] == mount["source"]
        assert mount["bind"] == {"create_host_path": False}


def test_the_group_comes_from_a_required_variable_whose_message_names_it() -> None:
    groups = factory_service()["group_add"]
    assert isinstance(groups, list)
    [group] = [str(item) for item in groups]

    assert group.startswith("${INSTANCE_DOCKER_GID:?")
    assert "INSTANCE_DOCKER_GID" in group.split(":?", 1)[1]


def test_the_override_names_the_live_root_and_a_stable_owner() -> None:
    assert factory_service()["environment"] == {
        "CF_LIVE_ROOT": "/home/factory/cf-live",
        "CF_INSTANCE": "${INSTANCE_NAME}",
    }


def test_the_base_files_never_name_the_docker_socket() -> None:
    for path in UNTOUCHED_FILES:
        assert "docker.sock" not in path.read_text(encoding="utf-8"), path.name


def test_the_override_leaves_capabilities_secrets_and_ports_alone() -> None:
    text = HOST_DOCKER.read_text(encoding="utf-8")

    for key in ("cap_drop", "cap_add", "security_opt", "secrets", "ports", "privileged"):
        assert not re.search(rf"^\s*{key}:", text, re.MULTILINE), key


def test_the_example_env_offers_the_switch_and_the_group_commented_out_with_a_comment_line() -> (
    None
):
    lines = ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()

    for name in ("INSTANCE_HOST_DOCKER", "INSTANCE_DOCKER_GID"):
        [number] = [index for index, line in enumerate(lines) if re.match(rf"# {name}=", line)]
        assert lines[number - 1].startswith("# "), name
        assert not any(line.startswith(f"{name}=") for line in lines), name


def test_every_variable_of_the_override_is_in_the_example_env() -> None:
    wanted = set(VARIABLE.findall(HOST_DOCKER.read_text(encoding="utf-8")))
    text = ENV_EXAMPLE.read_text(encoding="utf-8")

    assert wanted == {"INSTANCE_DOCKER_GID", "INSTANCE_NAME"}
    for name in wanted:
        assert re.search(rf"^(# )?{name}=", text, re.MULTILINE), name
