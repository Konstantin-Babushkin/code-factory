from dataclasses import dataclass
from pathlib import Path

import pytest
from stubs import write_script

from code_factory.process import run

SCRIPT = Path(__file__).parent.parent / "infra" / "factory" / "start-daemon.sh"
ENTRYPOINT = SCRIPT.with_name("entrypoint.sh")
SHELL = "/bin/sh"


@dataclass(frozen=True)
class Scene:
    bin_dir: Path
    secrets_dir: Path
    tasks_dir: Path
    record: Path

    def env(self, **extra: str) -> dict[str, str]:
        base = {
            "PATH": str(self.bin_dir),
            "FACTORY_SECRETS_DIR": str(self.secrets_dir),
            "CODE_FACTORY_TASKS_DIR": str(self.tasks_dir),
            "CLAUDE_CODE_OAUTH_TOKEN": "claude-secret",
        }
        return base | extra

    def ran(self) -> list[str]:
        return self.record.read_text(encoding="utf-8").splitlines() if self.record.exists() else []


@pytest.fixture
def scene(tmp_path: Path) -> Scene:
    bin_dir = tmp_path / "bin"
    secrets_dir = tmp_path / "secrets"
    tasks_dir = tmp_path / "tasks"
    for directory in (bin_dir, secrets_dir, tasks_dir):
        directory.mkdir()
    (tasks_dir / "factory.yaml").write_text("target: {}\n", encoding="utf-8")
    record = tmp_path / "record"
    write_script(
        bin_dir / "code-factory",
        f"printf 'argv=%s\\ntelegram=%s\\nclaude=%s\\n' \"$*\""
        f' "${{TELEGRAM_BOT_TOKEN-unset}}" "${{CLAUDE_CODE_OAUTH_TOKEN-unset}}" > {record}',
    )
    return Scene(bin_dir, secrets_dir, tasks_dir, record)


def start(env: dict[str, str]) -> tuple[int, str]:
    result = run([SHELL, str(SCRIPT)], cwd=None, env=env, timeout=10)
    return result.returncode, result.stderr


def test_daemon_env_has_the_telegram_token_and_no_claude_token(scene: Scene) -> None:
    (scene.secrets_dir / "telegram_token").write_text("tg-secret\n", encoding="utf-8")

    code, _ = start(scene.env())

    assert code == 0
    assert scene.ran() == ["argv=daemon", "telegram=tg-secret", "claude=unset"]


def test_an_empty_token_file_leaves_the_token_unset(scene: Scene) -> None:
    (scene.secrets_dir / "telegram_token").write_text("", encoding="utf-8")

    code, _ = start(scene.env())

    assert code == 0
    assert scene.ran() == ["argv=daemon", "telegram=unset", "claude=unset"]


def test_a_missing_token_file_still_starts_the_daemon(scene: Scene) -> None:
    code, _ = start(scene.env())

    assert code == 0
    assert scene.ran()[1] == "telegram=unset"


def test_a_token_file_without_trailing_newline_is_read_and_never_printed(scene: Scene) -> None:
    (scene.secrets_dir / "telegram_token").write_text("tg-secret", encoding="utf-8")

    _, stderr = start(scene.env())

    assert "tg-secret" not in stderr
    assert scene.ran()[1] == "telegram=tg-secret"


def test_unset_tasks_dir_starts_nothing(scene: Scene) -> None:
    env = scene.env()
    del env["CODE_FACTORY_TASKS_DIR"]

    code, stderr = start(env)

    assert code == 0
    assert stderr.startswith("factory-daemon:")
    assert len(stderr.splitlines()) == 1
    assert scene.ran() == []


def test_missing_factory_yaml_starts_nothing(scene: Scene) -> None:
    (scene.tasks_dir / "factory.yaml").unlink()

    code, stderr = start(scene.env())

    assert code == 0
    assert stderr.startswith("factory-daemon:")
    assert len(stderr.splitlines()) == 1
    assert scene.ran() == []


def test_code_factory_not_on_path_starts_nothing(scene: Scene) -> None:
    (scene.bin_dir / "code-factory").unlink()

    code, stderr = start(scene.env())

    assert code == 0
    assert stderr.startswith("factory-daemon:")
    assert len(stderr.splitlines()) == 1
    assert scene.ran() == []


@pytest.mark.parametrize("script", [SCRIPT, ENTRYPOINT])
def test_shell_scripts_parse(script: Path) -> None:
    result = run([SHELL, "-n", str(script)], cwd=None, env={}, timeout=10)

    assert result.returncode == 0, result.stderr


def test_entrypoint_starts_the_daemon_in_the_background_before_exec() -> None:
    lines = ENTRYPOINT.read_text(encoding="utf-8").splitlines()

    assert lines.count("factory-daemon &") == 1
    assert lines.index("factory-daemon &") < lines.index('exec "$@"')
