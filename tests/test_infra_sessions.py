from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).parents[1]
COMPOSE = REPO_ROOT / "infra" / "factory" / "compose.yaml"
DOCKERFILE = REPO_ROOT / "infra" / "factory" / "Dockerfile"
SESSIONS_PATH = "/home/factory/.claude/projects"
SESSIONS_VOLUME = "claude-projects"


def test_claude_session_transcripts_live_on_a_named_volume() -> None:
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))

    mounts = compose["services"]["factory"]["volumes"]

    assert f"{SESSIONS_VOLUME}:{SESSIONS_PATH}" in mounts
    assert SESSIONS_VOLUME in compose["volumes"]


def test_the_image_creates_the_sessions_directory_so_the_volume_is_factory_owned() -> None:
    lines = DOCKERFILE.read_text(encoding="utf-8").splitlines()
    user_line = next(i for i, line in enumerate(lines) if line.strip() == "USER factory")
    mkdir_line = next(i for i, line in enumerate(lines) if f"mkdir -p {SESSIONS_PATH}" in line)

    assert mkdir_line > user_line
