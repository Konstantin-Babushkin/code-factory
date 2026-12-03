import os
import time
from pathlib import Path

from stubs import write_script
from test_infra_entrypoint_deploy import run_entrypoint

LINE_PREFIX = "factory-entrypoint walkthroughs: "


def walkthrough_lines(stdout: str) -> list[str]:
    return [line[len(LINE_PREFIX) :] for line in stdout.splitlines() if LINE_PREFIX in line]


def path_without_the_server() -> str:
    # A host or container that has the server installed must not change what "not installed" means.
    dirs = os.environ["PATH"].split(os.pathsep)
    return os.pathsep.join(d for d in dirs if not (Path(d) / "factory-walkthroughs").exists())


def test_without_the_server_installed_the_start_logs_off(tmp_path: Path) -> None:
    result, _ = run_entrypoint(
        tmp_path, None, {"PATH": f"{tmp_path / 'bin'}{os.pathsep}{path_without_the_server()}"}
    )

    assert result.returncode == 0, result.stderr
    assert walkthrough_lines(result.stdout) == ["off (factory-walkthroughs not installed)"]


def test_the_installed_server_is_started_in_the_background(tmp_path: Path) -> None:
    started = tmp_path / "walkthroughs.started"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_script(bin_dir / "factory-walkthroughs", f"touch {started}")

    result, _ = run_entrypoint(tmp_path, None)

    assert result.returncode == 0, result.stderr
    assert walkthrough_lines(result.stdout) == ["started on :8765"]
    deadline = time.monotonic() + 5
    while not started.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert started.exists()


def test_a_failing_server_does_not_fail_the_start(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_script(bin_dir / "factory-walkthroughs", "exit 1")

    result, _ = run_entrypoint(tmp_path, None)

    assert result.returncode == 0, result.stderr
