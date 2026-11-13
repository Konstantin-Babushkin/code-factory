from dataclasses import dataclass
from pathlib import Path

import pytest
from stubs import write_script

from code_factory.process import run

SCRIPT = Path(__file__).parent.parent / "infra" / "factory" / "start-dashboard.sh"
ENTRYPOINT = SCRIPT.with_name("entrypoint.sh")
SHELL = "/bin/sh"
TOKENS = ("CLAUDE_CODE_OAUTH_TOKEN", "TELEGRAM_BOT_TOKEN", "GH_TOKEN", "GITHUB_TOKEN")


@dataclass(frozen=True)
class Scene:
    bin_dir: Path
    tasks_dir: Path
    record: Path

    def env(self) -> dict[str, str]:
        tokens = {name: f"{name.lower()}-secret" for name in TOKENS}
        return {"PATH": str(self.bin_dir), "CODE_FACTORY_TASKS_DIR": str(self.tasks_dir), **tokens}

    def ran(self) -> list[str]:
        return self.record.read_text(encoding="utf-8").splitlines() if self.record.exists() else []


@pytest.fixture
def scene(tmp_path: Path) -> Scene:
    bin_dir = tmp_path / "bin"
    tasks_dir = tmp_path / "tasks"
    for directory in (bin_dir, tasks_dir):
        directory.mkdir()
    record = tmp_path / "record"
    seen = " ".join(f'"${{{name}-unset}}"' for name in TOKENS)
    write_script(bin_dir / "code-factory", f"printf '%s\\n' \"argv=$*\" {seen} > {record}")
    return Scene(bin_dir, tasks_dir, record)


def start(env: dict[str, str]) -> tuple[int, str]:
    result = run([SHELL, str(SCRIPT)], cwd=None, env=env, timeout=10)
    return result.returncode, result.stderr


def test_dashboard_starts_on_7332_without_any_token(scene: Scene) -> None:
    code, _ = start(scene.env())

    assert code == 0
    assert scene.ran() == ["argv=dashboard --host 0.0.0.0 --port 7332", *["unset"] * len(TOKENS)]


def test_unset_tasks_dir_starts_nothing(scene: Scene) -> None:
    env = scene.env()
    del env["CODE_FACTORY_TASKS_DIR"]

    code, stderr = start(env)

    assert code == 0
    assert stderr.startswith("factory-dashboard:")
    assert scene.ran() == []


def test_code_factory_not_on_path_starts_nothing(scene: Scene) -> None:
    (scene.bin_dir / "code-factory").unlink()

    code, stderr = start(scene.env())

    assert code == 0
    assert stderr.startswith("factory-dashboard:")


def test_script_parses_and_reads_no_secret_files() -> None:
    result = run([SHELL, "-n", str(SCRIPT)], cwd=None, env={}, timeout=10)

    assert result.returncode == 0, result.stderr
    assert "run/secrets" not in SCRIPT.read_text(encoding="utf-8")


def test_entrypoint_starts_the_dashboard_in_the_background_before_exec() -> None:
    lines = ENTRYPOINT.read_text(encoding="utf-8").splitlines()

    assert lines.count("factory-dashboard &") == 1
    assert lines.index("factory-dashboard &") < lines.index('exec "$@"')
