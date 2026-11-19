import fcntl
import os
import re
from dataclasses import dataclass
from pathlib import Path

import pytest
from stubs import write_script

from code_factory.process import ProcessResult, run

REPO_ROOT = Path(__file__).parents[1]
SCRIPT = REPO_ROOT / "infra" / "factory" / "update.sh"
PIN_SHA = "1" * 40
RUNNING_IMAGE = "sha256:" + "a" * 64
NEW_SHA = "2" * 40
MARKER = "factory-update.failed"
LOG_LINE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ factory-update [a-z]+: ")

FAKE_GIT = """\
echo "git $*" >> "$FAKE_DIR/calls.log"
case "$1 $2" in
  "rev-parse --path-format=absolute") echo "$FAKE_DIR/gitdir" ;;
  "fetch -q") exit "${FAKE_FETCH_RC:-0}" ;;
  "rev-parse origin/main") echo "$NEW_SHA" ;;
  "diff --name-only") cat "$FAKE_DIR/diff.txt" ;;
  *) echo "fake git: unexpected $*" >&2; exit 2 ;;
esac
"""

FAKE_DOCKER = """\
echo "docker $*" >> "$FAKE_DIR/calls.log"
case "$1" in
  inspect)
    [ "$2" = "$RUNNING_CONTAINER" ] || exit 1
    echo "$RUNNING_IMAGE" ;;
  image)
    case "$3" in
      "$RUNNING_IMAGE") echo "$PIN_SHA" ;;
      code-factory/factory:dev) echo "$DEV_SHA" ;;
      *) exit 1 ;;
    esac ;;
  tag) ;;
  exec)
    [ "$2" = "$RUNNING_CONTAINER" ] || { echo "no such container: $2" >&2; exit 1; }
    shift 2; exec "$@" ;;
  *) echo "fake docker: unexpected $*" >&2; exit 2 ;;
esac
"""

FAKE_MAKE = """\
echo "make $*" >> "$FAKE_DIR/calls.log"
case "$1" in
  factory.build) exit "${FAKE_BUILD_RC:-0}" ;;
esac
"""

FAKE_CODE_FACTORY = """\
echo "code-factory $*" >> "$FAKE_DIR/calls.log"
case "$1" in
  drain)
    if [ -e "$FAKE_DIR/drained_by_hand" ]; then echo "already draining"
    else echo "draining: started tasks continue"; fi ;;
  undrain) echo "undrained" ;;
  status)
    [ -e "$FAKE_DIR/status_fails" ] && exit 1
    tick='"2026-11-13T01:00:00+00:00"'
    if [ -e "$FAKE_DIR/healthy" ]; then
      echo x >> "$FAKE_DIR/ticks"
      tick="\\"2026-11-13T02:00:0$(wc -l < "$FAKE_DIR/ticks" | tr -d ' ')+00:00\\""
    fi
    state=queued
    [ -e "$FAKE_DIR/running" ] && state=running
    printf '{\\n  "runner_sha": "%s",\\n  "last_tick_at": %s,\\n' "$HEALTH_SHA" "$tick"
    printf '  "tasks": [\\n    {\\n      "id": "T-0001",\\n      "status": "%s"\\n    }\\n' "$state"
    printf '  ],\\n  "errors": []\\n}\\n' ;;
  *) echo "fake code-factory: unexpected $*" >&2; exit 2 ;;
esac
"""


@dataclass(frozen=True)
class Host:
    root: Path
    env: dict[str, str]

    def calls(self) -> list[str]:
        path = self.root / "calls.log"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def flag(self, name: str) -> None:
        (self.root / name).touch()

    def diff(self, *paths: str) -> None:
        (self.root / "diff.txt").write_text("".join(f"{p}\n" for p in paths), encoding="utf-8")

    def update(self, instance: str = "radar", **env: str) -> ProcessResult:
        command = ("sh", str(SCRIPT), instance)
        return run(command, cwd=REPO_ROOT, env={**self.env, **env}, timeout=30)


@pytest.fixture
def host(tmp_path: Path) -> Host:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "gitdir").mkdir()
    write_script(bin_dir / "git", FAKE_GIT)
    write_script(bin_dir / "docker", FAKE_DOCKER)
    write_script(bin_dir / "make", FAKE_MAKE)
    write_script(bin_dir / "code-factory", FAKE_CODE_FACTORY)
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "FAKE_DIR": str(tmp_path),
        "PIN_SHA": PIN_SHA,
        "NEW_SHA": NEW_SHA,
        "DEV_SHA": PIN_SHA,
        "RUNNING_CONTAINER": "factory-radar",
        "RUNNING_IMAGE": RUNNING_IMAGE,
        "HEALTH_SHA": NEW_SHA,
        "UPDATE_POLL_SECONDS": "0",
        "UPDATE_QUIET_TIMEOUT_SECONDS": "1",
        "UPDATE_HEALTH_TIMEOUT_SECONDS": "1",
    }
    created = Host(tmp_path, env)
    created.diff("src/code_factory/tick.py")
    created.flag("healthy")
    return created


def in_order(calls: list[str], *expected: str) -> bool:
    positions = [next((i for i, c in enumerate(calls) if c.startswith(e)), -1) for e in expected]
    return -1 not in positions and positions == sorted(positions)


def assert_log_format(result: ProcessResult) -> None:
    lines = [line for line in result.stdout.splitlines() if "factory-update" in line]
    assert lines
    assert all(LOG_LINE.match(line) for line in lines), lines


def assert_untouched(host: Host) -> None:
    calls = host.calls()
    assert not any(c.startswith(("make ", "docker tag", "code-factory drain")) for c in calls)


def test_update_skips_build_when_image_is_current(host: Host) -> None:
    result = host.update(PIN_SHA=NEW_SHA)

    assert result.returncode == 0
    assert "skip: image is current" in result.stdout
    assert_untouched(host)
    assert_log_format(result)


def test_update_skips_build_on_docs_only_diff(host: Host) -> None:
    host.diff("docs/guides/factory-container.md", "README.md")

    result = host.update()

    assert result.returncode == 0
    assert "skip: no runner change" in result.stdout
    assert_untouched(host)


@pytest.mark.parametrize("infra_path", ["infra/factory/Dockerfile", "Makefile"])
def test_update_skips_and_logs_on_infra_diff(host: Host, infra_path: str) -> None:
    host.diff("src/code_factory/tick.py", infra_path)

    result = host.update()

    assert result.returncode == 0
    assert "skip: diff touches infra/factory/ or Makefile" in result.stdout
    assert_untouched(host)


def test_update_undrains_again_when_conveyor_never_quiet(host: Host) -> None:
    host.flag("running")

    result = host.update()

    assert result.returncode == 0
    assert "skip: conveyor not quiet" in result.stdout
    calls = host.calls()
    assert in_order(calls, "code-factory drain", "code-factory status", "code-factory undrain")
    assert not any(c.startswith(("make ", "docker tag")) for c in calls)


def test_update_happy_path_runs_steps_in_order(host: Host) -> None:
    result = host.update()

    assert result.returncode == 0, result.stdout + result.stderr
    assert f"done: runner at {NEW_SHA}" in result.stdout
    assert in_order(
        host.calls(),
        "git fetch -q origin main",
        "code-factory drain",
        f"docker tag {RUNNING_IMAGE} code-factory/factory:previous",
        f"make factory.build REF={NEW_SHA}",
        "make factory.up INSTANCE=radar",
        "code-factory undrain",
    )
    assert host.calls().count("code-factory undrain") == 1
    assert_log_format(result)


def assert_rolled_back(host: Host, after: str) -> None:
    calls = host.calls()
    tail = calls[calls.index(after) :]
    assert in_order(
        tail,
        "docker tag code-factory/factory:previous code-factory/factory:dev",
        "make factory.up INSTANCE=radar",
        "code-factory undrain",
    )
    assert calls.count("code-factory undrain") == 1


def test_update_rolls_back_on_failed_build(host: Host) -> None:
    result = host.update(FAKE_BUILD_RC="1")

    assert result.returncode != 0
    assert "rollback: build failed" in result.stdout
    assert_rolled_back(host, f"make factory.build REF={NEW_SHA}")
    assert "make factory.up INSTANCE=radar" in host.calls()


def test_update_rolls_back_without_healthy_tick(host: Host) -> None:
    (host.root / "healthy").unlink()

    result = host.update()

    assert result.returncode != 0
    assert "rollback: no healthy tick" in result.stdout
    calls = host.calls()
    assert calls.count("make factory.up INSTANCE=radar") == 2
    second_up = len(calls) - 1 - calls[::-1].index("make factory.up INSTANCE=radar")
    assert calls[second_up - 1] == (
        "docker tag code-factory/factory:previous code-factory/factory:dev"
    )
    assert calls[-1] == "code-factory undrain"


def test_update_rolls_back_when_the_new_image_reports_another_sha(host: Host) -> None:
    result = host.update(HEALTH_SHA=PIN_SHA)

    assert result.returncode != 0
    assert "rollback: no healthy tick" in result.stdout


def failed_marker(host: Host) -> Path:
    return host.root / "gitdir" / MARKER


@pytest.mark.parametrize("cause", ["build", "health"])
def test_update_records_failed_sha_on_rollback(host: Host, cause: str) -> None:
    if cause == "health":
        (host.root / "healthy").unlink()
    result = host.update(FAKE_BUILD_RC="1" if cause == "build" else "0")

    assert result.returncode != 0
    assert f"rollback: recorded {NEW_SHA} as failed" in result.stdout
    assert failed_marker(host).read_text(encoding="utf-8").strip() == NEW_SHA


def test_update_skips_sha_that_failed_before(host: Host) -> None:
    failed_marker(host).write_text(f"{NEW_SHA}\n", encoding="utf-8")

    result = host.update()

    assert result.returncode == 0
    assert f"skip: {NEW_SHA} failed before; delete {failed_marker(host)} to retry" in result.stdout
    assert_untouched(host)
    assert_log_format(result)


def test_update_retries_once_origin_moves(host: Host) -> None:
    failed_marker(host).write_text("3" * 40 + "\n", encoding="utf-8")

    result = host.update()

    assert result.returncode == 0, result.stdout + result.stderr
    assert f"done: runner at {NEW_SHA}" in result.stdout
    assert f"make factory.build REF={NEW_SHA}" in host.calls()
    assert not failed_marker(host).exists()


def test_update_still_rolls_back_when_the_marker_cannot_be_written(host: Host) -> None:
    failed_marker(host).mkdir()

    result = host.update(FAKE_BUILD_RC="1")

    assert result.returncode == 1
    assert "rollback: error: cannot record failed sha" in result.stdout
    assert_rolled_back(host, f"make factory.build REF={NEW_SHA}")


def test_update_treats_an_unreadable_status_as_not_quiet(host: Host) -> None:
    host.flag("status_fails")

    result = host.update()

    assert result.returncode == 0
    assert "skip: conveyor not quiet" in result.stdout
    assert not any(c.startswith(("make ", "docker tag")) for c in host.calls())
    assert host.calls()[-1] == "code-factory undrain"


def test_update_exits_at_once_while_lock_is_held(host: Host) -> None:
    with (host.root / "gitdir" / "factory-update.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = host.update()

    assert result.returncode == 0
    assert "skip: another update is running" in result.stdout
    calls = host.calls()
    assert not any(c.startswith(("docker", "make", "code-factory", "git fetch")) for c in calls)


def test_update_does_not_start_when_drained_by_hand(host: Host) -> None:
    host.flag("drained_by_hand")

    result = host.update()

    assert result.returncode == 0
    assert "skip: conveyor drained by hand" in result.stdout
    calls = host.calls()
    assert "code-factory undrain" not in calls
    assert not any(c.startswith(("make ", "docker tag")) for c in calls)


def test_update_fails_without_touching_the_conveyor_when_fetch_fails(host: Host) -> None:
    result = host.update(FAKE_FETCH_RC="1")

    assert result.returncode == 1
    assert "error: git fetch origin main failed" in result.stdout
    assert_untouched(host)


def test_update_script_never_rewrites_the_host_checkout() -> None:
    text = SCRIPT.read_text(encoding="utf-8")

    assert not re.search(r"git +(checkout|reset|pull|merge|stash|clean)", text)
    assert os.access(SCRIPT, os.X_OK)


def test_update_takes_the_pin_from_the_running_container_not_the_dev_tag(host: Host) -> None:
    result = host.update(DEV_SHA=NEW_SHA)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "skip: image is current" not in result.stdout
    assert f"factory-radar runs image at {PIN_SHA}" in result.stdout
    assert f"done: runner at {NEW_SHA}" in result.stdout
    assert in_order(
        host.calls(),
        "docker inspect factory-radar",
        "docker exec factory-radar code-factory drain",
        f"docker tag {RUNNING_IMAGE} code-factory/factory:previous",
        f"make factory.build REF={NEW_SHA}",
        "make factory.up INSTANCE=radar",
        "docker exec factory-radar code-factory undrain",
    )


def test_update_fails_without_touching_the_conveyor_when_the_container_is_missing(
    host: Host,
) -> None:
    result = host.update(RUNNING_CONTAINER="factory")

    assert result.returncode == 1
    assert "error: container factory-radar not found" in result.stdout
    assert_untouched(host)
    assert not any(c.startswith("docker exec") for c in host.calls())


@pytest.mark.parametrize("name", ["", "Radar", "../x", "-x", "a b"])
def test_update_refuses_a_bad_instance_name(host: Host, name: str) -> None:
    result = host.update(name)

    assert result.returncode == 2
    assert "bad instance name" in result.stderr
    assert host.calls() == []
