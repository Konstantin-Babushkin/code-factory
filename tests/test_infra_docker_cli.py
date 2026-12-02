import re
from pathlib import Path

REPO_ROOT = Path(__file__).parents[1]
DOCKERFILE = REPO_ROOT / "infra" / "factory" / "Dockerfile"
PINNED_PACKAGES = {
    "docker-ce-cli": "DOCKER_CLI_VERSION",
    "docker-compose-plugin": "DOCKER_COMPOSE_VERSION",
    "docker-buildx-plugin": "DOCKER_BUILDX_VERSION",
}
INSTALL = re.compile(
    r"apt-get install -y --no-install-recommends (?P<packages>[^&]+?)\s*\\", re.MULTILINE
)


def dockerfile() -> str:
    return DOCKERFILE.read_text(encoding="utf-8")


def test_the_docker_packages_are_installed_at_the_version_of_a_build_arg() -> None:
    text = dockerfile()

    for package, arg in PINNED_PACKAGES.items():
        declared = re.search(rf"^ARG {arg}=(?P<version>\S+)$", text, re.MULTILINE)
        assert declared is not None, arg
        assert re.fullmatch(r"(\d+:)?\d+\.\d+\.\d+-1~debian\.12~bookworm", declared["version"])
        assert f"{package}=${{{arg}}}" in text


def test_the_docker_packages_come_from_the_docker_bookworm_repository() -> None:
    text = dockerfile()

    assert "https://download.docker.com/linux/debian/gpg" in text
    assert "signed-by=/etc/apt/keyrings/docker.asc" in text
    assert "https://download.docker.com/linux/debian bookworm stable" in text


def test_the_image_installs_no_docker_daemon() -> None:
    installed = {
        item.split("=")[0]
        for match in INSTALL.finditer(dockerfile())
        for item in match["packages"].split()
    }

    assert set(PINNED_PACKAGES) <= installed
    assert not {
        name for name in installed if "containerd" in name or name.startswith("docker-ce")
    } - set(PINNED_PACKAGES)


def test_the_docker_layer_comes_after_the_slow_tool_downloads() -> None:
    text = dockerfile()

    assert text.index("docker-ce-cli=") > text.index("pnpm dlx @opengsd/gsd-core")
