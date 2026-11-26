import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).parents[1]
COMPOSE = REPO_ROOT / "infra" / "factory" / "compose.yaml"
DOCKERFILE = REPO_ROOT / "infra" / "factory" / "Dockerfile"
MIN_SHM_BYTES = 1024**3


def shm_bytes(value: str) -> int:
    number, unit = re.fullmatch(r"(\d+)\s*([kmg]?b?)", value.lower()).groups()  # type: ignore[union-attr]
    scale = {"": 1, "b": 1, "k": 1024, "kb": 1024, "m": 1024**2, "mb": 1024**2}
    return int(number) * scale.get(unit, 1024**3)


def test_the_image_ships_chromium_for_agents() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")

    apt_install = re.search(r"apt-get install -y --no-install-recommends ([^&]+?)\s*\\", text)

    assert apt_install is not None
    assert "chromium" in apt_install.group(1).split()
    assert "CHROME_BIN=/usr/bin/chromium" in text


def test_chromium_runs_without_its_own_sandbox_because_the_container_drops_every_capability() -> (
    None
):
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    text = DOCKERFILE.read_text(encoding="utf-8")

    assert compose["services"]["factory"]["cap_drop"] == ["ALL"]
    assert "--no-sandbox" in text
    assert "/etc/chromium.d/" in text


def test_the_container_has_enough_shared_memory_for_chromium() -> None:
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))

    assert shm_bytes(str(compose["services"]["factory"]["shm_size"])) >= MIN_SHM_BYTES
