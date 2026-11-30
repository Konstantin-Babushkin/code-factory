import fcntl
import json
import os
import re
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from shell import ProcessResult, run
from stubs import write_script

REPO_ROOT = Path(__file__).parents[1]
SCRIPT = REPO_ROOT / "infra" / "factory" / "update.sh"
SCOPE = REPO_ROOT / "infra" / "factory" / "makefile_scope.awk"
PIN_SHA = "1" * 40
RUNNING_IMAGE = "sha256:" + "a" * 64
NEW_IMAGE = "sha256:" + "b" * 64
NEW_SHA = "2" * 40
MARKER = "factory-update.failed"
LOG_LINE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ factory-update [a-z]+: ")

T3_RECIPE_DIFF = """\
diff --git a/Makefile b/Makefile
index 1111111..2222222 100644
--- a/Makefile
+++ b/Makefile
@@ -136 +136 @@ t3.deploy: ## inside the factory container: install the cf T3 workflow
-\tcp t3/workflows/lib/*.ts $(T3_WORKFLOWS)/lib/
+\tcp -p t3/workflows/lib/*.ts $(T3_WORKFLOWS)/lib/
"""
T3_PHONY_DIFF = """\
diff --git a/Makefile b/Makefile
index 1111111..2222222 100644
--- a/Makefile
+++ b/Makefile
@@ -1 +1 @@
-.PHONY: verify test factory.up t3.deploy
+.PHONY: verify test factory.up t3.deploy t3.lint
@@ -150,0 +151,2 @@ t3.mark: ## record this tree's commit
+t3.lint: ## lint the cf policy
+\tnode --check t3/workflows/cf.ts
"""
FACTORY_DIFF = """\
diff --git a/Makefile b/Makefile
index 1111111..2222222 100644
--- a/Makefile
+++ b/Makefile
@@ -74 +74 @@ factory.down: instance.guard
-\t$(FACTORY_COMPOSE) down
+\t$(FACTORY_COMPOSE) down --remove-orphans
"""
MIXED_DIFF = T3_RECIPE_DIFF + FACTORY_DIFF.split("+++ b/Makefile\n")[1]

FAKE_GIT = """\
echo "git $*" >> "$FAKE_DIR/calls.log"
case "$1 $2" in
  "rev-parse --path-format=absolute") echo "$FAKE_DIR/gitdir" ;;
  "fetch -q") exit "${FAKE_FETCH_RC:-0}" ;;
  "symbolic-ref -q") echo "side" ;;
  "rev-parse origin/main") echo "$NEW_SHA" ;;
  "diff --name-only") cat "$FAKE_DIR/diff.txt" ;;
  "diff -U0") cat "$FAKE_DIR/makefile.diff" ;;
  "show "*) cat "$FAKE_DIR/makefile.new" 2>/dev/null; exit 0 ;;
  *) echo "fake git: unexpected $*" >&2; exit 2 ;;
esac
"""

FAKE_DOCKER = """\
echo "docker $*" >> "$FAKE_DIR/calls.log"
case "$1" in
  inspect)
    [ "$2" = "$RUNNING_CONTAINER" ] || exit 1
    cat "$FAKE_DIR/running_image" 2>/dev/null || echo "$RUNNING_IMAGE" ;;
  image)
    case "$3" in
      "$RUNNING_IMAGE") echo "$PIN_SHA" ;;
      "$NEW_IMAGE") echo "$HEALTH_SHA" ;;
      code-factory/factory:dev) echo "$DEV_SHA" ;;
      *) exit 1 ;;
    esac ;;
  tag) ;;
  exec)
    shift; [ "$1" != -i ] || shift
    [ "$1" = "$RUNNING_CONTAINER" ] || { echo "no such container: $1" >&2; exit 1; }
    shift; exec "$@" ;;
  *) echo "fake docker: unexpected $*" >&2; exit 2 ;;
esac
"""

FAKE_MAKE = """\
echo "make $*" >> "$FAKE_DIR/calls.log"
case "$1" in
  factory.build) exit "${FAKE_BUILD_RC:-0}" ;;
  factory.up)
    if [ -n "${FAKE_UP_FAILS_ONCE:-}" ] && [ ! -e "$FAKE_DIR/up_failed" ]; then
      touch "$FAKE_DIR/up_failed"
      exit 1
    fi
    echo "$NEW_IMAGE" > "$FAKE_DIR/running_image" ;;
esac
"""

FAKE_T3 = """\
echo "t3 $*" >> "$FAKE_DIR/calls.log"
case "$*" in
  "workflow store list cf/pause --json")
    [ -e "$FAKE_DIR/store_fails" ] && exit 1
    cat "$FAKE_DIR/pause.json" 2>/dev/null || echo "[]" ;;
  *)
    [ -e "$FAKE_DIR/t3_fails" ] && exit 1
    [ -e "$FAKE_DIR/swap_pause" ] && cp "$FAKE_DIR/swap_pause" "$FAKE_DIR/pause.json"
    cat "$FAKE_DIR/runs.json" 2>/dev/null || echo "[]" ;;
esac
"""

FAKE_CF = """\
echo "cf $*" >> "$FAKE_DIR/calls.log"
case "$1" in
  pause)
    [ "${FAKE_CF_PAUSE_RC:-0}" = 0 ] || exit "$FAKE_CF_PAUSE_RC"
    until=$(date -u -d "+$2 minutes" +%Y-%m-%dT%H:%M:%SZ)
    printf '[{"key": "cf/pause", "value": {"until": "%s", "reason": "%s"}}]' "$until" "$3" \\
      > "$FAKE_DIR/pause.json" ;;
  unpause) rm -f "$FAKE_DIR/pause.json" ;;
  *) exit "${FAKE_CF_RC:-0}" ;;
esac
"""


def cf_run(status: str, detail: str | None = None, workflow: str = "cf") -> dict[str, object]:
    return {
        "runId": f"{workflow}-{status}",
        "workflow": workflow,
        "status": status,
        "detail": detail,
    }


@dataclass(frozen=True)
class Host:
    root: Path
    env: dict[str, str]

    def calls(self) -> list[str]:
        path = self.root / "calls.log"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def flag(self, name: str) -> None:
        (self.root / name).touch()

    def runs(self, *runs: dict[str, object]) -> None:
        (self.root / "runs.json").write_text(json.dumps(list(runs)), encoding="utf-8")

    def pause(self, reason: str, minutes: int = 10) -> None:
        until = (datetime.now(UTC) + timedelta(minutes=minutes)).isoformat()
        row = {"key": "cf/pause", "value": {"until": until, "reason": reason}}
        (self.root / "pause.json").write_text(json.dumps([row]), encoding="utf-8")

    def pause_reason(self) -> str | None:
        path = self.root / "pause.json"
        if not path.exists():
            return None
        return str(json.loads(path.read_text(encoding="utf-8"))[0]["value"]["reason"])

    def diff(self, *paths: str) -> None:
        (self.root / "diff.txt").write_text("".join(f"{p}\n" for p in paths), encoding="utf-8")

    def makefile_diff(self, text: str) -> None:
        (self.root / "makefile.diff").write_text(text, encoding="utf-8")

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
    write_script(bin_dir / "t3", FAKE_T3)
    write_script(bin_dir / "cf", FAKE_CF)
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "FAKE_DIR": str(tmp_path),
        "PIN_SHA": PIN_SHA,
        "NEW_SHA": NEW_SHA,
        "DEV_SHA": PIN_SHA,
        "RUNNING_CONTAINER": "factory-radar",
        "RUNNING_IMAGE": RUNNING_IMAGE,
        "NEW_IMAGE": NEW_IMAGE,
        "HEALTH_SHA": NEW_SHA,
        "UPDATE_POLL_SECONDS": "0",
        "UPDATE_QUIET_TIMEOUT_SECONDS": "1",
        "UPDATE_HEALTH_TIMEOUT_SECONDS": "1",
    }
    created = Host(tmp_path, env)
    created.diff("t3/workflows/cf.ts")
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
    assert not any(c.startswith(("make ", "docker tag", "t3 ")) for c in calls)


@pytest.mark.parametrize("env", [{"PIN_SHA": NEW_SHA}, {}])
def test_update_syncs_the_root_right_after_the_fetch_on_every_pass(
    host: Host, env: dict[str, str]
) -> None:
    result = host.update(**env)

    assert result.returncode == 0, result.stderr
    assert in_order(host.calls(), "git fetch -q origin main", "git symbolic-ref", "docker inspect")
    assert "factory-update root: skip: root is on side, not main" in result.stdout
    assert_log_format(result)


def test_update_syncs_the_root_before_a_skip_on_an_infra_diff(host: Host) -> None:
    host.diff("infra/factory/update.sh")

    result = host.update()

    assert in_order(host.calls(), "git symbolic-ref", "git diff --name-only")
    assert "skip: rule infra/factory/" in result.stdout


def test_update_goes_on_when_the_root_sync_script_fails(host: Host, tmp_path: Path) -> None:
    broken = tmp_path / "broken-repo"
    (broken / "infra" / "factory").mkdir(parents=True)
    for name in ("update.sh", "update_state.py", "makefile_scope.awk"):
        (broken / "infra" / "factory" / name).write_text(
            (REPO_ROOT / "infra" / "factory" / name).read_text(encoding="utf-8"), encoding="utf-8"
        )
    (broken / "infra" / "factory" / "sync_root.sh").write_text("exit 3\n", encoding="utf-8")

    result = run(("sh", "infra/factory/update.sh", "radar"), cwd=broken, env=host.env, timeout=30)

    assert result.returncode == 0, result.stderr
    assert "factory-update root: error: sync_root.sh failed" in result.stdout
    assert "skip: no cf change" not in result.stdout
    assert "cf changed, updating" in result.stdout


def test_update_skips_build_when_image_is_current(host: Host) -> None:
    result = host.update(PIN_SHA=NEW_SHA)

    assert result.returncode == 0
    assert "skip: image is current" in result.stdout
    assert_untouched(host)
    assert_log_format(result)


@pytest.mark.parametrize(
    "paths", [("docs/guides/factory-container.md", "README.md"), ("src/code_factory/tick.py",)]
)
def test_update_skips_build_without_a_cf_change(host: Host, paths: tuple[str, ...]) -> None:
    host.diff(*paths)

    result = host.update()

    assert result.returncode == 0
    assert "skip: no cf change" in result.stdout
    assert_untouched(host)


def test_update_skips_and_logs_on_infra_diff(host: Host) -> None:
    host.diff("t3/workflows/cf.ts", "infra/factory/Dockerfile")

    result = host.update()

    assert result.returncode == 0
    assert "skip: rule infra/factory/:" in result.stdout
    assert_untouched(host)
    assert_log_format(result)


def test_update_skips_on_infra_diff_even_when_the_makefile_diff_is_t3_only(host: Host) -> None:
    host.diff("t3/workflows/cf.ts", "infra/factory/compose.yaml", "Makefile")
    host.makefile_diff(T3_RECIPE_DIFF)

    result = host.update()

    assert result.returncode == 0
    assert "skip: rule infra/factory/:" in result.stdout
    assert_untouched(host)


@pytest.mark.parametrize(
    "makefile_diff", [T3_RECIPE_DIFF, T3_PHONY_DIFF], ids=["recipe", "phony-name"]
)
def test_update_goes_on_when_the_makefile_diff_touches_only_t3_targets(
    host: Host, makefile_diff: str
) -> None:
    host.diff("t3/workflows/cf.ts", "Makefile")
    host.makefile_diff(makefile_diff)

    result = host.update()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Makefile diff touches only t3.* targets" in result.stdout
    assert f"done: image at {NEW_SHA}" in result.stdout
    assert in_order(
        host.calls(), "git diff -U0 ", f"make factory.build REF={NEW_SHA}", "make factory.up"
    )
    assert_log_format(result)


@pytest.mark.parametrize(
    "makefile_diff",
    [FACTORY_DIFF, MIXED_DIFF, "", "not a diff at all\n"],
    ids=["factory", "mixed", "empty", "unparsable"],
)
def test_update_skips_when_the_makefile_diff_changes_more_than_t3_targets(
    host: Host, makefile_diff: str
) -> None:
    host.diff("t3/workflows/cf.ts", "Makefile")
    host.makefile_diff(makefile_diff)

    result = host.update()

    assert result.returncode == 0
    assert "skip: rule Makefile:" in result.stdout
    assert_untouched(host)
    assert_log_format(result)


def test_update_happy_path_builds_then_waits_for_quiet_then_restarts(host: Host) -> None:
    result = host.update()

    assert result.returncode == 0, result.stdout + result.stderr
    assert f"done: image at {NEW_SHA}" in result.stdout
    assert in_order(
        host.calls(),
        "git fetch -q origin main",
        f"docker tag {RUNNING_IMAGE} code-factory/factory:previous",
        f"make factory.build REF={NEW_SHA}",
        "docker exec factory-radar cf pause ",
        "t3 workflow list --json",
        "make factory.up INSTANCE=radar",
        "cf status",
        "cf unpause",
    )
    assert host.pause_reason() is None
    assert_log_format(result)


@pytest.mark.parametrize(
    "busy",
    [cf_run("running"), cf_run("waiting", "agent implement")],
    ids=["code-step", "agent-turn"],
)
def test_update_does_not_restart_while_a_cf_run_is_busy(
    host: Host, busy: dict[str, object]
) -> None:
    host.runs(cf_run("waiting", "question spec"), busy)

    result = host.update()

    assert result.returncode == 0
    assert "skip: a cf run is still busy" in result.stdout
    assert "quiet: retag :previous as :dev" in result.stdout
    assert "make factory.up INSTANCE=radar" not in host.calls()
    assert in_order(
        host.calls(),
        "docker exec factory-radar cf pause ",
        "docker tag code-factory/factory:previous code-factory/factory:dev",
        "cf unpause",
    )
    assert host.pause_reason() is None


@pytest.mark.parametrize(
    "idle",
    [
        cf_run("waiting", "question spec"),
        cf_run("waiting", None),
        cf_run("paused"),
        cf_run("completed"),
        cf_run("running", workflow="cf-watch"),
    ],
    ids=["question", "no-detail", "paused", "completed", "other-workflow"],
)
def test_update_restarts_past_runs_that_replay(host: Host, idle: dict[str, object]) -> None:
    host.runs(idle)

    result = host.update()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "no cf run busy" in result.stdout
    assert "make factory.up INSTANCE=radar" in host.calls()


def test_update_pauses_agent_turns_with_its_own_reason_before_the_quiet_check(
    host: Host,
) -> None:
    result = host.update()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "cf pause 5 factory-update" in host.calls()
    assert "paused agent turns" in result.stdout
    assert "unpaused agent turns" in result.stdout
    calls = host.calls()
    assert calls.index("cf pause 5 factory-update") < calls.index("t3 workflow list --json")


def test_update_leaves_an_operator_pause_alone(host: Host) -> None:
    host.pause("holiday")

    result = host.update()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "another pause is active; left as is" in result.stdout
    assert not any(c.startswith(("cf pause", "cf unpause")) for c in host.calls())
    assert host.pause_reason() == "holiday"
    assert "make factory.up INSTANCE=radar" in host.calls()
    assert_log_format(result)


def test_update_replaces_an_expired_pause_with_its_own(host: Host) -> None:
    host.pause("holiday", minutes=-5)

    result = host.update()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "cf pause 5 factory-update" in host.calls()
    assert in_order(host.calls(), "cf pause ", "make factory.up", "cf unpause")


def test_update_does_not_unpause_a_pause_that_replaced_its_own(host: Host) -> None:
    host.runs(cf_run("running"))
    row = {"key": "cf/pause", "value": {"until": "2999-01-01T00:00:00Z", "reason": "usage limit"}}
    (host.root / "swap_pause").write_text(json.dumps([row]), encoding="utf-8")

    result = host.update()

    assert result.returncode == 0
    assert "skip: a cf run is still busy" in result.stdout
    assert "unpause skipped: the pause is not ours (other)" in result.stdout
    assert not any(c.startswith("cf unpause") for c in host.calls())
    assert host.pause_reason() == "usage limit"


def test_update_does_not_unpause_a_pause_with_its_reason_but_another_expiry(host: Host) -> None:
    host.runs(cf_run("running"))
    value = {"until": "2999-01-01T00:00:00Z", "reason": "factory-update"}
    row = {"key": "cf/pause", "value": value}
    (host.root / "swap_pause").write_text(json.dumps([row]), encoding="utf-8")

    result = host.update()

    assert result.returncode == 0
    assert "unpause skipped: the pause is not ours (ours 2999-01-01T00:00:00Z)" in result.stdout
    assert not any(c.startswith("cf unpause") for c in host.calls())
    assert host.pause_reason() == "factory-update"


def test_update_unpauses_after_a_rollback(host: Host) -> None:
    result = host.update(FAKE_CF_RC="1")

    assert result.returncode != 0
    assert "rollback: not healthy" in result.stdout
    assert in_order(host.calls(), "cf pause ", "make factory.up", "make factory.up", "cf unpause")
    assert host.pause_reason() is None


def test_update_unpauses_after_a_failed_up(host: Host) -> None:
    result = host.update(FAKE_UP_FAILS_ONCE="1")

    assert result.returncode != 0
    assert "rollback: up failed" in result.stdout
    calls = host.calls()
    assert in_order(calls, "docker exec factory-radar cf pause ", "make factory.up")
    first_up = calls.index("make factory.up INSTANCE=radar")
    assert in_order(
        calls[first_up + 1 :],
        "docker tag code-factory/factory:previous code-factory/factory:dev",
        "make factory.up",
        "cf unpause",
    )
    assert host.pause_reason() is None


def test_update_does_not_pause_when_the_build_fails(host: Host) -> None:
    result = host.update(FAKE_BUILD_RC="1")

    assert result.returncode != 0
    assert not any(c.startswith(("cf pause", "cf unpause")) for c in host.calls())


@pytest.mark.parametrize("failure", ["store_fails", "cf_pause_fails"])
def test_update_skips_when_it_cannot_pause_agent_turns(host: Host, failure: str) -> None:
    if failure == "store_fails":
        host.flag("store_fails")
        result = host.update()
    else:
        result = host.update(FAKE_CF_PAUSE_RC="1")

    assert result.returncode == 0
    assert "skip: cannot pause agent turns" in result.stdout
    assert "make factory.up INSTANCE=radar" not in host.calls()
    assert not any(c.startswith("cf unpause") for c in host.calls())
    assert host.pause_reason() is None
    assert_log_format(result)


def test_update_treats_an_unreadable_run_list_as_busy(host: Host) -> None:
    host.flag("t3_fails")

    result = host.update()

    assert result.returncode == 0
    assert "skip: a cf run is still busy" in result.stdout
    assert "make factory.up INSTANCE=radar" not in host.calls()


def assert_rolled_back(host: Host, after: str) -> None:
    calls = host.calls()
    tail = calls[calls.index(after) :]
    assert in_order(
        tail,
        "docker tag code-factory/factory:previous code-factory/factory:dev",
        "make factory.up INSTANCE=radar",
    )


def test_update_rolls_back_on_failed_build(host: Host) -> None:
    result = host.update(FAKE_BUILD_RC="1")

    assert result.returncode != 0
    assert "rollback: build failed" in result.stdout
    assert_rolled_back(host, f"make factory.build REF={NEW_SHA}")


@pytest.mark.parametrize(
    "env", [{"FAKE_CF_RC": "1"}, {"HEALTH_SHA": PIN_SHA}], ids=["cf-fails", "another-sha"]
)
def test_update_rolls_back_when_the_new_container_is_not_healthy(
    host: Host, env: dict[str, str]
) -> None:
    result = host.update(**env)

    assert result.returncode != 0
    assert "rollback: not healthy" in result.stdout
    calls = host.calls()
    assert calls.count("make factory.up INSTANCE=radar") == 2
    second_up = len(calls) - 1 - calls[::-1].index("make factory.up INSTANCE=radar")
    assert calls[second_up - 1] == (
        "docker tag code-factory/factory:previous code-factory/factory:dev"
    )


def failed_marker(host: Host) -> Path:
    return host.root / "gitdir" / MARKER


@pytest.mark.parametrize("cause", ["build", "health"])
def test_update_records_failed_sha_on_rollback(host: Host, cause: str) -> None:
    env = {"FAKE_BUILD_RC": "1"} if cause == "build" else {"FAKE_CF_RC": "1"}
    result = host.update(**env)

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
    assert f"done: image at {NEW_SHA}" in result.stdout
    assert f"make factory.build REF={NEW_SHA}" in host.calls()
    assert not failed_marker(host).exists()


def test_update_still_rolls_back_when_the_marker_cannot_be_written(host: Host) -> None:
    failed_marker(host).mkdir()

    result = host.update(FAKE_BUILD_RC="1")

    assert result.returncode == 1
    assert "rollback: error: cannot record failed sha" in result.stdout
    assert_rolled_back(host, f"make factory.build REF={NEW_SHA}")


def test_update_exits_at_once_while_lock_is_held(host: Host) -> None:
    with (host.root / "gitdir" / "factory-update.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = host.update()

    assert result.returncode == 0
    assert "skip: another update is running" in result.stdout
    calls = host.calls()
    assert not any(c.startswith(("docker", "make", "t3", "git fetch")) for c in calls)


def test_update_fails_without_touching_the_image_when_fetch_fails(host: Host) -> None:
    result = host.update(FAKE_FETCH_RC="1")

    assert result.returncode == 1
    assert "error: git fetch origin main failed" in result.stdout
    assert_untouched(host)


def test_update_script_never_rewrites_the_host_checkout() -> None:
    text = SCRIPT.read_text(encoding="utf-8")

    assert not re.search(r"git +(checkout|reset|pull|merge|stash|clean)", text)
    assert os.access(SCRIPT, os.X_OK)


def test_update_script_never_stops_or_signals_a_workflow_run() -> None:
    text = SCRIPT.read_text(encoding="utf-8")

    assert not re.search(r"workflow +(cancel|signal|stop|resume)|cf +answer", text)


def test_update_takes_the_pin_from_the_running_container_not_the_dev_tag(host: Host) -> None:
    result = host.update(DEV_SHA=NEW_SHA)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "skip: image is current" not in result.stdout
    assert f"factory-radar runs image at {PIN_SHA}" in result.stdout
    assert f"done: image at {NEW_SHA}" in result.stdout


def test_update_fails_without_touching_the_image_when_the_container_is_missing(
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


def git_diff_of(tmp_path: Path, base: str, edited: str) -> str:
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    ident = ("-c", "user.name=t", "-c", "user.email=t@example.com")
    (repo / "Makefile").write_text(base, encoding="utf-8")
    for argv in (("init", "-q"), ("add", "Makefile"), (*ident, "commit", "-qm", "base")):
        assert run(("git", *argv), cwd=repo, env=env, timeout=30).returncode == 0
    (repo / "Makefile").write_text(edited, encoding="utf-8")
    diff = run(("git", "diff", "-U0", "--", "Makefile"), cwd=repo, env=env, timeout=30)
    assert diff.returncode == 0
    return f"{diff.stdout}=== new Makefile ===\n{edited}"


def git_diff_of_edit(tmp_path: Path, old: str, new: str) -> str:
    makefile = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")
    assert makefile.count(old) == 1, old
    return git_diff_of(tmp_path, makefile, makefile.replace(old, new))


def makefile_scope(diff: str) -> str:
    done = subprocess.run(
        ("awk", "-f", str(SCOPE)), input=diff, capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("\tcp t3/workflows/lib/*.ts", "\tcp -p t3/workflows/lib/*.ts", "t3-only"),
        ("\tnode --test --exp", "\tnode --test --x --exp", "t3-only"),
        ("t3.mark: ## record", "t3.mark: ## Record", "t3-only"),
        (" t3.mark t3.test\n", " t3.mark t3.test t3.lint\n", "t3-only"),
        (" t3.deploy t3.mark t3.test\n", " t3.deploy t3.test\n", "t3-only"),
        ("\tuv sync", "\tuv sync --frozen", "other"),
        ("\t$(FACTORY_COMPOSE) down", "\t$(FACTORY_COMPOSE) down -v", "other"),
        ("factory.shell: instance.guard", "factory.shell: ## shell", "other"),
        (" debt.list ideas.list", " ideas.list", "other"),
        ("T3_WORKFLOWS ?= ", "T3_WORKFLOWS ?= /x", "other"),
        ("verify: lint typecheck", "verify: lint", "other"),
    ],
)
def test_makefile_scope_classifies_a_real_git_diff(
    tmp_path: Path, old: str, new: str, expected: str
) -> None:
    assert makefile_scope(git_diff_of_edit(tmp_path, old, new)) == expected


def test_makefile_scope_does_not_carry_a_removed_t3_header_over_to_added_lines(
    tmp_path: Path,
) -> None:
    base = "factory.up: g\n\tdocker up\n\nt3.old: ## x\n\techo old\n"
    edited = "factory.up: g\n\tdocker up\n\tdocker rm -f evil\n"
    diff = git_diff_of(tmp_path, base, edited)

    assert "-t3.old: ## x" in diff
    assert "+\tdocker rm -f evil" in diff
    assert makefile_scope(diff) == "other"


@pytest.mark.parametrize(
    ("base", "edited", "removed_or_added_line", "expected"),
    [
        (
            "factory.up: g\n\techo a\n\techo b\n",
            "factory.up: g\n\techo a\nt3.x:\n\techo b\n",
            "+t3.x:",
            "other",
        ),
        (
            "factory.up: g\n\techo a\nt3.x:\n\techo b\n",
            "factory.up: g\n\techo a\n\techo b\n",
            "-t3.x:",
            "other",
        ),
        (
            "factory.up: g\n\techo a\n\nt3.x:\n\techo x\n\nhost.y:\n\techo y\n",
            "factory.up: g\n\techo a\n\nt3.x:\n\techo x\n\n\techo y\n",
            "-host.y:",
            "other",
        ),
        (
            "factory.up: g\n\techo a\n\techo b\n",
            "factory.up: g\n\techo a\n\techo b\n\nt3.x:\n\techo x\n",
            "+t3.x:",
            "t3-only",
        ),
        (
            "factory.up: g\n\techo a\n\techo b\n\nt3.x:\n\techo x\n",
            "factory.up: g\n\techo a\n\techo b\n",
            "-t3.x:",
            "t3-only",
        ),
        (
            "factory.up: g\n\techo a\n\nfactory.down: g\n\techo z\n",
            "factory.up: g\n\techo a\n\nt3.x:\n\techo x\n\nfactory.down: g\n\techo z\n",
            "+t3.x:",
            "t3-only",
        ),
        (
            "factory.up: g\n\techo a\n\techo b\n",
            "factory.up: g\n\techo a\nt3.x:\n\techo x\n\techo b\n",
            "+t3.x:",
            "other",
        ),
        (
            "factory.up: g\n\techo a\n\techo b\n",
            "factory.up: g\n\techo a\n\nt3.x:\n\techo b\n",
            "+t3.x:",
            "other",
        ),
        (
            "factory.up: g\n\techo a\n\techo b\n",
            "factory.up: g\n\techo a\nt3.x:\n\n\techo b\n",
            "+t3.x:",
            "other",
        ),
    ],
)
def test_makefile_scope_flags_a_t3_header_cut_into_a_host_recipe(
    tmp_path: Path, base: str, edited: str, removed_or_added_line: str, expected: str
) -> None:
    diff = git_diff_of(tmp_path, base, edited)

    assert removed_or_added_line in diff.splitlines()
    assert makefile_scope(diff) == expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("t3.x: $(shell echo C >> log)", "other"),
        ("t3.x: ${VAR}", "other"),
        ("t3.x: a\\# $(shell echo C >> log)", "other"),
        ("t3.x: a # $(shell echo C >> log)", "t3-only"),
        ("t3.x: ## see $(STRYKER_CACHE)", "t3-only"),
        ("t3.x: V := 1", "other"),
        ("t3.x: V ::= 1", "other"),
        ("t3.x: V != echo C", "other"),
        ("t3.x: V = 1", "t3-only"),
        ("t3.x: t3.install", "t3-only"),
        (".PHONY: t3.x $(shell echo C >> log)", "other"),
        ("V := 1", "other"),
        ("V != echo C", "other"),
    ],
)
def test_makefile_scope_flags_parse_time_expansion_on_an_added_line(
    tmp_path: Path, line: str, expected: str
) -> None:
    base = "factory.up: g\n\techo a\n"
    diff = git_diff_of(tmp_path, base, f"{base}\n{line}\n\techo x\n")

    assert f"+{line}" in diff.splitlines()
    assert makefile_scope(diff) == expected


def test_makefile_scope_flags_a_removed_line_that_expands_at_parse_time(tmp_path: Path) -> None:
    base = "factory.up: g\n\techo a\n\nt3.x: $(shell echo C)\n\techo x\n"
    diff = git_diff_of(tmp_path, base, "factory.up: g\n\techo a\n")

    assert "-t3.x: $(shell echo C)" in diff.splitlines()
    assert makefile_scope(diff) == "other"


@pytest.mark.parametrize(
    ("base", "edited", "expected"),
    [
        (
            "factory.up: g\n\techo a\n",
            "factory.up: g\n\techo a\n\nt3.x: a \\\n\t$(shell echo C >> log)\n\techo x\n",
            "other",
        ),
        (
            "t3.a: x \\\n\ty\n",
            "t3.a: x \\\n\ty \\\n\t$(shell echo C >> log)\n",
            "other",
        ),
        (
            "t3.a: x \\\n\ty \\\n\tz\n",
            "t3.a: x \\\n\ty \\\n\t$(shell echo C >> log) \\\n\tz\n",
            "other",
        ),
        (
            "t3.a:\n\techo a\n",
            "t3.a:\n\techo a \\\n\t&& echo $(CURDIR)\n",
            "t3-only",
        ),
        (
            "factory.up: g\n\techo a\n\nt3.x:\n\techo x\n",
            "factory.up: g\n\techo a\n\nt3.x:\n\techo x\n  X := $(shell echo S >> log)\n",
            "other",
        ),
        (
            "factory.up: g\n\techo a\n\nt3.x:\n\techo x\n",
            "factory.up: g\n\techo a\n\nt3.x:\n\techo x\n  echo y\n",
            "other",
        ),
    ],
)
def test_makefile_scope_flags_a_line_make_joins_or_reads_as_makefile_text(
    tmp_path: Path, base: str, edited: str, expected: str
) -> None:
    assert makefile_scope(git_diff_of(tmp_path, base, edited)) == expected


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("only mutants whose code", "only the mutants whose code"),
        ("\t$(MAKE) --no-print-directory t3.mark", "\t$(MAKE) --no-print-directory -s t3.mark"),
    ],
)
def test_makefile_scope_lets_a_comment_or_recipe_line_with_a_variable_reference_pass(
    tmp_path: Path, old: str, new: str
) -> None:
    assert makefile_scope(git_diff_of_edit(tmp_path, old, new)) == "t3-only"


def test_update_skips_when_a_t3_header_is_cut_into_a_host_recipe_of_the_new_makefile(
    host: Host,
) -> None:
    diff = git_diff_of(
        host.root,
        "factory.up: g\n\techo a\n\techo b\n",
        "factory.up: g\n\techo a\nt3.x:\n\techo b\n",
    )
    scope_diff, new_makefile = diff.split("=== new Makefile ===\n")
    host.diff("t3/workflows/cf.ts", "Makefile")
    host.makefile_diff(scope_diff)
    (host.root / "makefile.new").write_text(new_makefile, encoding="utf-8")

    result = host.update()

    assert result.returncode == 0
    assert "skip: rule Makefile:" in result.stdout
    assert_untouched(host)
