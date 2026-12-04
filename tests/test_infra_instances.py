import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest
from pydantic import BaseModel
from shell import run

REPO_ROOT = Path(__file__).parents[1]
INFRA = REPO_ROOT / "infra" / "factory"
COMPOSE = INFRA / "compose.yaml"
OVERRIDE = INFRA / "instance.override.yml"
HOST_DOCKER = INFRA / "host-docker.override.yml"
EXAMPLE = REPO_ROOT / "instances" / "example"
DEFAULT_HOST_PORTS = {"7331", "7765"}
HOST_DOCKER_PATHS = ("/home/factory/.t3/worktrees", "/home/factory/cf-live")
SECRET_VARIABLES = ("FACTORY_GH_TOKEN", "FACTORY_CLAUDE_TOKEN", "TELEGRAM_BOT_TOKEN")
VARIABLE = re.compile(r"\$\{(?P<name>[A-Z0-9_]+)")


class Port(BaseModel):
    published: str
    target: int


class Bind(BaseModel):
    create_host_path: bool = True


class Mount(BaseModel):
    type: str
    source: str
    target: str
    read_only: bool = False
    bind: Bind = Bind()


class Service(BaseModel):
    container_name: str
    ports: list[Port]
    volumes: list[Mount]
    group_add: list[str] = []
    environment: dict[str, str | None] = {}


class Named(BaseModel):
    name: str


class Rendered(BaseModel):
    name: str
    services: dict[str, Service]
    volumes: dict[str, Named]
    networks: dict[str, Named]

    @property
    def factory(self) -> Service:
        return self.services["factory"]

    @property
    def published_ports(self) -> set[str]:
        return {port.published for port in self.factory.ports}

    @property
    def resource_names(self) -> set[str]:
        return {item.name for item in (*self.volumes.values(), *self.networks.values())}


@dataclass(frozen=True)
class Compose:
    argv: tuple[str, ...]
    scratch: Path

    def render(
        self, *files: Path, variables: Path | None = None, project: str | None = None
    ) -> str:
        argv = [*self.argv]
        if project is not None:
            argv += ["-p", project]
        if variables is not None:
            argv += ["--env-file", str(variables)]
        for file in files:
            argv += ["-f", str(file)]
        env = {"PATH": os.environ["PATH"], "HOME": str(self.scratch)}
        result = run([*argv, "config", "--format", "json"], cwd=self.scratch, env=env, timeout=60)
        assert result.returncode == 0, result.stderr
        return result.stdout

    def instance(
        self, name: str, port: int, secrets: dict[str, str], docker_gid: str | None = None
    ) -> str:
        template = (EXAMPLE / ".env.example").read_text(encoding="utf-8")
        values = {
            "INSTANCE_NAME": name,
            "INSTANCE_T3_PORT": str(port),
            "INSTANCE_WALKTHROUGH_PORT": str(port + 1),
            **secrets,
        }
        lines: list[str] = []
        for line in template.splitlines():
            key = line.split("=", 1)[0]
            lines.append(f"{key}={values[key]}" if key in values else line)
        variables = self.scratch / f"{name}-variables"
        if docker_gid is not None:
            lines += ["INSTANCE_HOST_DOCKER=1", f"INSTANCE_DOCKER_GID={docker_gid}"]
        variables.write_text("\n".join(lines) + "\n", encoding="utf-8")
        files = (COMPOSE, OVERRIDE) if docker_gid is None else (COMPOSE, OVERRIDE, HOST_DOCKER)
        return self.render(*files, variables=variables, project=name)


def find_compose() -> tuple[str, ...] | None:
    if shutil.which("docker") is not None:
        probe = run(("docker", "compose", "version"), cwd=None, env=os.environ, timeout=30)
        if probe.returncode == 0:
            return ("docker", "compose")
    if shutil.which("docker-compose") is not None:
        return ("docker-compose",)
    return None


@pytest.fixture
def compose(tmp_path: Path) -> Compose:
    argv = find_compose()
    if argv is None:
        pytest.skip("docker compose is not installed; `config` needs no daemon")
    return Compose(argv, tmp_path)


def test_two_instances_get_distinct_container_names_ports_and_resources(compose: Compose) -> None:
    secrets = {name: f"sentinel-{name}-value" for name in SECRET_VARIABLES}
    alpha = compose.instance("alpha", 7341, secrets)
    beta = compose.instance("beta", 7351, secrets)

    first, second = Rendered.model_validate_json(alpha), Rendered.model_validate_json(beta)
    default = Rendered.model_validate_json(compose.render(COMPOSE))
    assert default.factory.container_name == "factory"
    assert first.factory.container_name == "factory-alpha"
    assert second.factory.container_name == "factory-beta"
    assert first.published_ports == {"7341", "7342"}
    assert second.published_ports == {"7351", "7352"}
    assert first.published_ports.isdisjoint(DEFAULT_HOST_PORTS | second.published_ports)
    assert {port.target for port in first.factory.ports} == {7331, 8765}
    assert first.name == "alpha"
    assert first.resource_names.isdisjoint(default.resource_names | second.resource_names)


def test_cf_links_walkthrough_pages_to_the_host_port_each_setup_publishes(compose: Compose) -> None:
    secrets = dict.fromkeys(SECRET_VARIABLES, "unused")

    default = Rendered.model_validate_json(compose.render(COMPOSE)).factory
    instance = Rendered.model_validate_json(compose.instance("alpha", 7341, secrets)).factory

    assert default.environment["CF_WALKTHROUGH_PORT"] == "7765"
    assert instance.environment["CF_WALKTHROUGH_PORT"] == "7342"


def test_rendered_instance_holds_no_secret_value(compose: Compose) -> None:
    secrets = {name: f"sentinel-{name}-value" for name in SECRET_VARIABLES}

    rendered = compose.instance("alpha", 7341, secrets)

    assert "sentinel" not in rendered
    for name in SECRET_VARIABLES:
        assert f'"environment": "{name}"' in rendered


def test_rendered_instance_mounts_its_own_project_file_read_only(compose: Compose) -> None:
    secrets = dict.fromkeys(SECRET_VARIABLES, "unused")

    rendered = Rendered.model_validate_json(compose.instance("alpha", 7341, secrets))

    [mount] = [item for item in rendered.factory.volumes if item.target == "/run/project.env"]
    assert mount.type == "bind"
    assert mount.read_only
    assert Path(mount.source) == REPO_ROOT / "instances" / "alpha" / "project.env"


def test_default_setup_is_still_one_container_without_a_project_file(compose: Compose) -> None:
    rendered = Rendered.model_validate_json(compose.render(COMPOSE))

    assert rendered.name == "code-factory"
    assert rendered.published_ports == DEFAULT_HOST_PORTS
    assert all("project.env" not in item.source for item in rendered.factory.volumes)


def test_an_instance_without_the_switch_renders_no_socket_group_extra_bind_or_variable(
    compose: Compose,
) -> None:
    secrets = dict.fromkeys(SECRET_VARIABLES, "unused")

    service = Rendered.model_validate_json(compose.instance("alpha", 7341, secrets)).factory

    assert {mount.target for mount in service.volumes} >= {"/run/project.env"}
    assert all(
        mount.target not in {"/var/run/docker.sock", *HOST_DOCKER_PATHS}
        for mount in service.volumes
    )
    assert service.group_add == []
    assert "CF_LIVE_ROOT" not in service.environment
    assert "CF_INSTANCE" not in service.environment


def test_an_instance_with_the_switch_renders_the_socket_group_binds_and_variables(
    compose: Compose,
) -> None:
    secrets = dict.fromkeys(SECRET_VARIABLES, "unused")

    service = Rendered.model_validate_json(compose.instance("alpha", 7341, secrets, "998")).factory

    by_target = {mount.target: mount for mount in service.volumes}
    for path in ("/var/run/docker.sock", *HOST_DOCKER_PATHS):
        assert by_target[path].type == "bind"
        assert by_target[path].source == path
        assert not by_target[path].bind.create_host_path
    assert service.group_add == ["998"]
    assert service.environment["CF_LIVE_ROOT"] == "/home/factory/cf-live"
    assert service.environment["CF_INSTANCE"] == "alpha"
    assert "/run/project.env" in by_target


def test_override_variables_are_all_in_the_example_env() -> None:
    wanted = set(VARIABLE.findall(OVERRIDE.read_text(encoding="utf-8")))
    offered = {
        line.split("=", 1)[0]
        for line in (EXAMPLE / ".env.example").read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.startswith("#")
    }

    assert wanted
    assert wanted <= offered
    assert set(SECRET_VARIABLES) <= offered


def git_check_ignore(path: str, *flags: str) -> tuple[bool, str]:
    result = run(("git", "check-ignore", *flags, path), cwd=REPO_ROOT, env=os.environ, timeout=30)
    return result.returncode == 0, result.stdout


@pytest.mark.parametrize(
    "path",
    [
        "instances/demo/.env",
        "instances/demo/project.env",
        "instances/demo/anything.txt",
        "instances/example/.env",
        "instances/example/project.env",
    ],
)
def test_real_instance_files_are_ignored_by_the_instances_gitignore(path: str) -> None:
    is_ignored, _ = git_check_ignore(path)
    _, verbose = git_check_ignore(path, "-v")

    assert is_ignored
    assert verbose.startswith("instances/.gitignore:")


@pytest.mark.parametrize(
    "path",
    [
        "instances/.gitignore",
        "instances/example/.env.example",
        "instances/example/project.env.example",
        "instances/example/README.md",
    ],
)
def test_example_files_are_not_ignored(path: str) -> None:
    is_ignored, _ = git_check_ignore(path)

    assert not is_ignored


def test_image_build_context_leaves_instances_out() -> None:
    lines = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()

    assert "instances" in lines


def test_the_stryker_incremental_cache_survives_a_recreate(compose: Compose) -> None:
    makefile = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")
    match = re.search(r"^STRYKER_CACHE \?= \$\(HOME\)(?P<path>\S+)$", makefile, re.MULTILINE)
    assert match is not None
    cache_dir = str(Path("/home/factory" + match["path"]).parent)

    service = Rendered.model_validate_json(compose.render(COMPOSE)).factory

    [mount] = [item for item in service.volumes if item.target == cache_dir]
    assert mount.type == "volume"
