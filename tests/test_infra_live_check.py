import hashlib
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


def registered_line(offset_ns: int, workflows: list[str] | None = None) -> str:
    listed = defined_workflows() if workflows is None else workflows
    detail = {"directory": "/w", "workflows": listed}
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


STAMP = "// lib 0123456789abcdef\n"
WORKFLOWS_SRC = REPO_ROOT / "t3" / "workflows"


def top_level_sources() -> dict[str, str]:
    return {f.name: f.read_text(encoding="utf-8") for f in sorted(WORKFLOWS_SRC.glob("*.ts"))}


def deploy_tree_like_source(workflows: Path) -> None:
    for name, text in top_level_sources().items():
        (workflows / name).write_text(text + STAMP, encoding="utf-8")
    for sub, pattern in (("lib", "*.ts"), ("lib/ports", "*.ts"), ("prompts", "*.md")):
        (workflows / sub).mkdir(parents=True, exist_ok=True)
        for f in (WORKFLOWS_SRC / sub).glob(pattern):
            (workflows / sub / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    (workflows / "bin").mkdir(parents=True, exist_ok=True)
    bin_src = REPO_ROOT / "t3" / "bin"
    (workflows / "bin" / "cf").write_text(
        (bin_src / "launcher.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    for source in sorted((bin_src / "cf").rglob("*.py")):
        target = workflows / "bin" / "cf_pkg" / source.relative_to(bin_src)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")


def deployed_form_of_source(deployed_path: str) -> str:
    package_prefix = "bin/cf_pkg/"
    if deployed_path.startswith(package_prefix):
        source = REPO_ROOT / "t3" / "bin" / deployed_path.removeprefix(package_prefix)
        return source.read_text(encoding="utf-8")
    return (WORKFLOWS_SRC / deployed_path).read_text(encoding="utf-8") + STAMP


def load_failure_line(offset_ns: int) -> str:
    detail = {"message": "boom", "file": "/w/cf-watch.ts"}
    name = json.dumps(["A workflow definitions file was not loaded", detail], indent=2)
    event = {"name": name, "timeUnixNano": str(time.time_ns() + offset_ns)}
    return json.dumps({"type": "effect-span", "events": [event]}) + "\n"


def run_live_check_on_tree(
    tmp_path: Path,
    *,
    edit_in_deployed: str | None,
    new_events: list[str],
    stale_deployed_file: str | None = None,
) -> ProcessResult:
    workflows = tmp_path / "workflows"
    workflows.mkdir()
    deploy_tree_like_source(workflows)
    if stale_deployed_file is not None:
        (workflows / stale_deployed_file).write_text("", encoding="utf-8")
    if edit_in_deployed is not None:
        with (workflows / edit_in_deployed).open("a", encoding="utf-8") as f:
            f.write("// local edit\n")
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "server.trace.ndjson").write_text(registered_line(-HOUR_NS), encoding="utf-8")
    (tmp_path / "newer.ndjson").write_text("".join(new_events), encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    deploy = ['echo "deploy ran" >> "$LIVE_CHECK_TEST_RECORD"']
    if edit_in_deployed is not None:
        restored = deployed_form_of_source(edit_in_deployed)
        (tmp_path / "restored").write_text(restored, encoding="utf-8")
        deploy.append(f'cp "{tmp_path}/restored" "{workflows}/{edit_in_deployed}"')
    deploy.append(f'cp "{tmp_path}/newer.ndjson" "{logs}/server.trace.ndjson.1"')
    write_script(bin_dir / "make", 'if [ "$3" = t3.deploy ]; then\n' + "\n".join(deploy) + "\nfi")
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
        "LIVE_CHECK_REGISTER_WAIT": "2",
        "LIVE_CHECK_TEST_RECORD": str(tmp_path / "record"),
    }
    return run(("bash", str(LIVE_CHECK)), cwd=tmp_path, env=env, timeout=60)


def test_a_tree_equal_to_the_deployed_files_skips_the_deploy(tmp_path: Path) -> None:
    result = run_live_check_on_tree(tmp_path, edit_in_deployed=None, new_events=[])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1. deploy: skipped" in result.stdout
    assert not (tmp_path / "record").exists()


def test_a_changed_cf_watch_file_alone_triggers_a_deploy_that_waits_for_a_newer_event(
    tmp_path: Path,
) -> None:
    result = run_live_check_on_tree(
        tmp_path, edit_in_deployed="cf-watch.ts", new_events=[registered_line(HOUR_NS)]
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "files differ, running make t3.deploy" in result.stdout
    assert "after the deploy" in result.stdout
    assert "will not reload" not in result.stdout


def test_a_changed_cf_watch_file_without_a_newer_event_fails(tmp_path: Path) -> None:
    result = run_live_check_on_tree(tmp_path, edit_in_deployed="cf-watch.ts", new_events=[])
    assert result.returncode == 1, result.stdout + result.stderr
    assert "no 'Workflows registered' event" in result.stdout


def test_an_event_that_lacks_cf_watch_is_not_enough(tmp_path: Path) -> None:
    without_watch = [w for w in defined_workflows() if w != "cf-watch@1"]
    result = run_live_check_on_tree(
        tmp_path,
        edit_in_deployed="cf-watch.ts",
        new_events=[registered_line(HOUR_NS, without_watch)],
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "not registered: cf-watch@1" in result.stdout


def test_the_final_event_after_an_intermediate_one_is_what_counts(tmp_path: Path) -> None:
    without_watch = [w for w in defined_workflows() if w != "cf-watch@1"]
    result = run_live_check_on_tree(
        tmp_path,
        edit_in_deployed="cf-watch.ts",
        new_events=[registered_line(HOUR_NS, without_watch), registered_line(HOUR_NS + 1000)],
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_load_failure_after_the_deploy_fails_the_check(tmp_path: Path) -> None:
    result = run_live_check_on_tree(
        tmp_path,
        edit_in_deployed="cf-watch.ts",
        new_events=[registered_line(HOUR_NS), load_failure_line(HOUR_NS)],
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "a workflow file was not loaded" in result.stdout
    assert "/w/cf-watch.ts: boom" in result.stdout


def test_a_name_registered_twice_fails_the_check(tmp_path: Path) -> None:
    twice = [*defined_workflows(), "cf-watch@1"]
    result = run_live_check_on_tree(
        tmp_path, edit_in_deployed="cf-watch.ts", new_events=[registered_line(HOUR_NS, twice)]
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "defined by more than one file: cf-watch@1" in result.stdout


def test_a_changed_file_of_the_cf_package_triggers_a_deploy(tmp_path: Path) -> None:
    result = run_live_check_on_tree(
        tmp_path, edit_in_deployed="bin/cf_pkg/cf/runs.py", new_events=[]
    )
    assert "files differ, running make t3.deploy" in result.stdout


def test_a_stale_file_left_in_the_deployed_cf_package_triggers_a_deploy(tmp_path: Path) -> None:
    result = run_live_check_on_tree(
        tmp_path,
        edit_in_deployed=None,
        new_events=[],
        stale_deployed_file="bin/cf_pkg/cf/removed_module.py",
    )
    assert "files differ, running make t3.deploy" in result.stdout


def test_a_changed_file_in_lib_ports_alone_triggers_a_deploy(tmp_path: Path) -> None:
    workflows = tmp_path / "workflows"
    workflows.mkdir()
    deploy_tree_like_source(workflows)
    (workflows / "lib" / "ports" / "engine.ts").write_text("// local edit\n", encoding="utf-8")
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "server.trace.ndjson").write_text(registered_line(-HOUR_NS), encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_script(
        bin_dir / "make",
        'if [ "$3" = t3.deploy ]; then echo "deploy ran" >> "$LIVE_CHECK_TEST_RECORD"; fi',
    )
    write_script(bin_dir / "t3", 'echo \'{"run":{"runId":"r1","status":"completed"}}\'')
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "T3_WORKFLOWS": str(workflows),
        "LIVE_CHECK_LOGS": str(logs),
        "LIVE_CHECK_REGISTER_WAIT": "1",
        "LIVE_CHECK_TEST_RECORD": str(tmp_path / "record"),
    }
    run(("bash", str(LIVE_CHECK)), cwd=tmp_path, env=env, timeout=60)
    assert (tmp_path / "record").read_text(encoding="utf-8").strip() == "deploy ran"


def sha256_of_deployed_top_level_files(workflows: Path) -> str:
    joined = b"".join(f.read_bytes() for f in sorted(workflows.glob("*.ts")))
    return hashlib.sha256(joined).hexdigest()


def sha256_of_top_level_sources_as_deployed() -> str:
    joined = "".join(text + STAMP for _, text in sorted(top_level_sources().items()))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def run_on_equal_tree_with_rotated_out_log(
    tmp_path: Path, *, record: dict[str, object] | str | None, since_deploy_needed: bool = False
) -> tuple[ProcessResult, Path]:
    workflows = tmp_path / "workflows"
    workflows.mkdir()
    deploy_tree_like_source(workflows)
    if since_deploy_needed:
        with (workflows / "cf-watch.ts").open("a", encoding="utf-8") as f:
            f.write("// local edit\n")
    logs = tmp_path / "logs"
    logs.mkdir()
    record_file = workflows / "REGISTERED"
    if isinstance(record, dict):
        record_file.write_text(json.dumps(record), encoding="utf-8")
    elif isinstance(record, str):
        record_file.write_text(record, encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "restored").write_text(deployed_form_of_source("cf-watch.ts"), encoding="utf-8")
    write_script(bin_dir / "make", f'cp "{tmp_path}/restored" "{workflows}/cf-watch.ts"')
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
    return run(("bash", str(LIVE_CHECK)), cwd=tmp_path, env=env, timeout=60), record_file


def matching_record() -> dict[str, object]:
    return {
        "workflows_hash": sha256_of_top_level_sources_as_deployed(),
        "at_ms": 1_700_000_000_000,
        "workflows": defined_workflows(),
    }


def test_a_saved_record_stands_in_for_a_rotated_out_event(tmp_path: Path) -> None:
    result, _ = run_on_equal_tree_with_rotated_out_log(tmp_path, record=matching_record())
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1. deploy: skipped" in result.stdout
    assert "evidence: saved registration record from 1700000000000" in result.stdout
    assert "3. all of t3/workflows/*.ts registered once" in result.stdout


def test_no_event_and_no_saved_record_fails_naming_the_missing_record(tmp_path: Path) -> None:
    result, _ = run_on_equal_tree_with_rotated_out_log(tmp_path, record=None)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "no 'Workflows registered' event" in result.stdout
    assert "no saved registration record" in result.stdout


def test_no_event_and_an_unreadable_saved_record_fails_naming_it(tmp_path: Path) -> None:
    result, _ = run_on_equal_tree_with_rotated_out_log(tmp_path, record="not json")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "saved registration record" in result.stdout
    assert "is unreadable" in result.stdout


def test_no_event_and_a_record_of_other_files_fails(tmp_path: Path) -> None:
    other = {
        "workflows_hash": "0" * 64,
        "at_ms": 1_700_000_000_000,
        "workflows": defined_workflows(),
    }
    result, _ = run_on_equal_tree_with_rotated_out_log(tmp_path, record=other)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "is for other workflow files than the deployed ones" in result.stdout


def test_a_record_never_satisfies_the_wait_for_a_reload(tmp_path: Path) -> None:
    result, _ = run_on_equal_tree_with_rotated_out_log(
        tmp_path, record=matching_record(), since_deploy_needed=True
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "after the deploy" in result.stdout
    assert "saved registration record from" not in result.stdout


def test_a_passing_run_leaves_a_record_a_second_run_keeps(tmp_path: Path) -> None:
    result = run_live_check_on_tree(tmp_path, edit_in_deployed=None, new_events=[])
    assert result.returncode == 0, result.stdout + result.stderr
    record_file = tmp_path / "workflows" / "REGISTERED"
    saved = json.loads(record_file.read_text(encoding="utf-8"))
    assert saved["workflows_hash"] == sha256_of_deployed_top_level_files(tmp_path / "workflows")
    assert saved["workflows"] == defined_workflows()
    logged = json.loads((tmp_path / "logs" / "server.trace.ndjson").read_text(encoding="utf-8"))
    event_ns = int(logged["events"][0]["timeUnixNano"])
    assert saved["at_ms"] == event_ns // 10**6
    assert "evidence: log event from" in result.stdout
    assert [f.name for f in (tmp_path / "workflows").glob("REGISTERED*")] == ["REGISTERED"]
    (tmp_path / "logs" / "server.trace.ndjson").unlink()
    again = run(
        ("bash", str(LIVE_CHECK)),
        cwd=tmp_path,
        env={
            "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "T3_WORKFLOWS": str(tmp_path / "workflows"),
            "LIVE_CHECK_LOGS": str(tmp_path / "logs"),
            "LIVE_CHECK_REGISTER_WAIT": "1",
        },
        timeout=60,
    )
    assert again.returncode == 0, again.stdout + again.stderr
    assert "evidence: saved registration record" in again.stdout
    assert json.loads(record_file.read_text(encoding="utf-8")) == saved
