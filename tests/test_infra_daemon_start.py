import re
import signal
import subprocess
import time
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
            "PATH": f"{self.bin_dir}:/usr/bin:/bin",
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


RESTART_LINE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z exit=(\d+)$")


def fake_daemon(scene: Scene, body: str) -> Path:
    runs = scene.record.with_name("runs")
    write_script(scene.bin_dir / "code-factory", f"echo run >> {runs}\nruns={runs}\n{body}")
    return runs


def run_count(runs: Path) -> int:
    return len(runs.read_text(encoding="utf-8").splitlines())


def restart_codes(scene: Scene) -> list[str]:
    log = scene.tasks_dir / "daemon_restarts.log"
    lines = log.read_text(encoding="utf-8").splitlines()
    matches = [RESTART_LINE.match(line) for line in lines]
    assert all(matches), lines
    return [match.group(1) for match in matches if match]


def supervised(scene: Scene, **extra: str) -> dict[str, str]:
    return scene.env(FACTORY_DAEMON_RESTART_DELAY_SECONDS="0", **extra)


def test_a_crashed_daemon_is_restarted_and_recorded(scene: Scene) -> None:
    runs = fake_daemon(scene, '[ "$(wc -l < "$runs")" -ge 2 ] && exit 0\nexit 1')

    code, stderr = start(supervised(scene))

    assert code == 0
    assert run_count(runs) == 2
    assert "daemon exited with code 1; restart 1 of 5 in 0s" in stderr
    assert restart_codes(scene) == ["1"]


def test_a_killed_daemon_is_restarted(scene: Scene) -> None:
    runs = fake_daemon(scene, '[ "$(wc -l < "$runs")" -ge 2 ] && exit 0\nkill -KILL $$')

    code, stderr = start(supervised(scene))

    assert code == 0
    assert run_count(runs) == 2
    assert "daemon exited with code 137; restart 1 of 5" in stderr
    assert restart_codes(scene) == ["137"]


def test_the_supervisor_gives_up_after_max_restarts(scene: Scene) -> None:
    runs = fake_daemon(scene, "exit 1")

    code, stderr = start(supervised(scene, FACTORY_DAEMON_MAX_RESTARTS="2"))

    assert code == 1
    assert run_count(runs) == 3
    assert "giving up after 2 restarts" in stderr
    assert restart_codes(scene) == ["1", "1"]


def test_a_stable_run_resets_the_restart_count(scene: Scene) -> None:
    runs = fake_daemon(scene, '[ "$(wc -l < "$runs")" -ge 4 ] && exit 0\nexit 1')

    code, _ = start(
        supervised(scene, FACTORY_DAEMON_MAX_RESTARTS="1", FACTORY_DAEMON_STABLE_SECONDS="0")
    )

    assert code == 0
    assert run_count(runs) == 4
    assert restart_codes(scene) == ["1", "1", "1"]


def test_a_held_lock_is_not_restarted(scene: Scene) -> None:
    runs = fake_daemon(scene, "exit 3")

    code, stderr = start(supervised(scene))

    assert code == 3
    assert run_count(runs) == 1
    assert not (scene.tasks_dir / "daemon_restarts.log").exists()
    assert "another daemon holds the lock" in stderr


def test_sigterm_stops_the_daemon_without_restart(scene: Scene) -> None:
    got = scene.record.with_name("got")
    runs = fake_daemon(
        scene, f'trap "echo term >> {got}; exit 0" TERM\nwhile :; do sleep 0.1; done'
    )
    supervisor = subprocess.Popen(
        [SHELL, str(SCRIPT)], env=supervised(scene), stderr=subprocess.PIPE, text=True
    )
    deadline = time.monotonic() + 5
    while not runs.exists() and time.monotonic() < deadline:
        time.sleep(0.05)

    supervisor.send_signal(signal.SIGTERM)
    _, stderr = supervisor.communicate(timeout=10)

    assert supervisor.returncode == 0
    assert run_count(runs) == 1
    assert got.read_text(encoding="utf-8") == "term\n"
    assert "stopping on signal; not restarting" in stderr
