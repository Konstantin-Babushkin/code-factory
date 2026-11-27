import json
import os
from pathlib import Path

from cf_cmd import CF_ARGV, CF_PYTHONPATH
from shell import ProcessResult, run
from stubs import write_script

RUNS = [
    {"runId": "r1", "workflow": "cf", "status": "waiting"},
    {"runId": "r2", "workflow": "cf", "status": "waiting"},
    {"runId": "r3", "workflow": "cf", "status": "running"},
    {"runId": "r4", "workflow": "cf-watch", "status": "waiting"},
    {"runId": "r5", "workflow": "cf", "status": "stopped"},
]


def wait_step(name: str, status: str = "running", kind: str = "wait") -> dict[str, str]:
    return {"name": name, "kind": kind, "status": status}


SHOWS = {
    "r1": [wait_step("implement/pause-wait-2")],
    "r2": [wait_step("slot-impl-1/wait"), wait_step("review-1-1/pause-wait-1")],
    "r3": [wait_step("implement/pause-wait-1")],
    "r4": [wait_step("x/pause-wait-1")],
}


def run_unpause(tmp_path: Path, fail_signal: bool = False) -> tuple[ProcessResult, list[str]]:
    record = tmp_path / "t3.record"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "runs.json").write_text(json.dumps(RUNS), encoding="utf-8")
    cases = ['  "workflow list --json") cat ' + str(tmp_path / "runs.json") + " ;;"]
    for run_id, steps in SHOWS.items():
        path = tmp_path / f"show-{run_id}.json"
        path.write_text(
            json.dumps({"run": next(r for r in RUNS if r["runId"] == run_id), "steps": steps}),
            encoding="utf-8",
        )
        cases.append(f'  "workflow show {run_id} --json") cat {path} ;;')
    if fail_signal:
        cases.append("  *signal*) exit 1 ;;")
    cases.append("  *) ;;")
    nl = "\n"
    write_script(bin_dir / "t3", f'echo "$*" >> {record}\ncase "$*" in\n{nl.join(cases)}\nesac')
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "PYTHONPATH": CF_PYTHONPATH,
    }
    result = run((*CF_ARGV, "unpause"), cwd=None, env=env, timeout=30)
    return result, record.read_text(encoding="utf-8").splitlines()


def signals(calls: list[str]) -> list[str]:
    return [c for c in calls if c.startswith("workflow signal")]


def test_unpause_deletes_the_entry_then_wakes_each_run_waiting_on_the_pause(tmp_path: Path) -> None:
    result, calls = run_unpause(tmp_path)

    assert result.returncode == 0, result.stderr
    assert calls[0] == "workflow store delete cf/pause"
    assert signals(calls) == [
        "workflow signal null --run r1 --wait implement/pause-wait-2",
        "workflow signal null --run r2 --wait review-1-1/pause-wait-1",
    ]
    assert "unpaused (2 waiting runs woken)" in result.stdout


def test_unpause_succeeds_when_a_signal_fails(tmp_path: Path) -> None:
    result, calls = run_unpause(tmp_path, fail_signal=True)

    assert result.returncode == 0, result.stderr
    assert len(signals(calls)) == 2
    assert "unpaused" in result.stdout


def test_unpause_succeeds_when_the_run_list_fails(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_script(bin_dir / "t3", 'case "$*" in *list*) exit 1 ;; esac')
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "PYTHONPATH": CF_PYTHONPATH,
    }

    result = run((*CF_ARGV, "unpause"), cwd=None, env=env, timeout=30)

    assert result.returncode == 0, result.stderr
    assert "unpaused (0 waiting runs woken)" in result.stdout
