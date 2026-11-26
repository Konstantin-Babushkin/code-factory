import json
import os
import re
import time
from pathlib import Path

from shell import ProcessResult, run
from stubs import write_script

REPO_ROOT = Path(__file__).parents[1]
LIVE_CHECK = REPO_ROOT / "t3" / "bin" / "live-check.sh"
HOUR_NS = 3600 * 10**9


def defined_workflows() -> list[str]:
    pattern = re.compile(r'\bworkflow\(\s*"([^"]+)"\s*,\s*\{\s*version:\s*(\d+)')
    found: set[str] = set()
    for source in (REPO_ROOT / "t3" / "workflows").glob("*.ts"):
        found.update(f"{m[0]}@{m[1]}" for m in pattern.findall(source.read_text(encoding="utf-8")))
    return sorted(found)


def registered_line(offset_ns: int) -> str:
    detail = {"directory": "/w", "workflows": defined_workflows()}
    name = json.dumps(["Workflows registered", detail], indent=2)
    event = {"name": name, "timeUnixNano": str(time.time_ns() + offset_ns)}
    return json.dumps({"type": "effect-span", "events": [event]}) + "\n"


def run_live_check(tmp_path: Path, *, changes_cf_ts: bool, newer_event: bool) -> ProcessResult:
    workflows = tmp_path / "workflows"
    (workflows / "bin").mkdir(parents=True)
    (workflows / "cf.ts").write_text("// deployed\n", encoding="utf-8")
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "server.trace.ndjson").write_text(registered_line(-HOUR_NS), encoding="utf-8")
    (tmp_path / "newer.ndjson").write_text(registered_line(HOUR_NS), encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    deploy = [f'echo changed > "{workflows}/bin/cf"']
    if changes_cf_ts:
        deploy.append(f'echo "// lib new" >> "{workflows}/cf.ts"')
    if newer_event:
        deploy.append(f'cp "{tmp_path}/newer.ndjson" "{logs}/server.trace.ndjson.1"')
    write_script(bin_dir / "make", "\n".join(deploy))
    write_script(
        bin_dir / "t3",
        'if [ "$2" = start ]; then echo \'{"run":{"runId":"r1"}}\';'
        ' else echo \'{"run":{"status":"completed"}}\'; fi',
    )
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "T3_WORKFLOWS": str(workflows),
        "LIVE_CHECK_LOGS": str(logs),
        "LIVE_CHECK_REGISTER_WAIT": "1",
    }
    return run(("bash", str(LIVE_CHECK)), cwd=tmp_path, env=env, timeout=60)


def test_deploy_that_leaves_cf_ts_alone_uses_the_latest_event(tmp_path: Path) -> None:
    started = time.monotonic()
    result = run_live_check(tmp_path, changes_cf_ts=False, newer_event=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "will not reload" in result.stdout
    assert "after the deploy" not in result.stdout
    assert "live-check: OK" in result.stdout
    assert time.monotonic() - started < 30


def test_deploy_that_changes_cf_ts_needs_a_newer_event(tmp_path: Path) -> None:
    result = run_live_check(tmp_path, changes_cf_ts=True, newer_event=False)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "after the deploy" in result.stdout
    assert "no 'Workflows registered' event" in result.stdout


def test_deploy_that_changes_cf_ts_passes_on_a_newer_event(tmp_path: Path) -> None:
    result = run_live_check(tmp_path, changes_cf_ts=True, newer_event=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "will not reload" not in result.stdout
    assert "live-check: OK" in result.stdout
