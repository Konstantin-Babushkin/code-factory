import json
import os
from pathlib import Path

from cf_cmd import CF_ARGV, CF_PYTHONPATH
from shell import ProcessResult, run
from stubs import write_script

REPO = Path(__file__).parents[1]
RUNS = [
    {"workflow": "cf", "status": "running", "title": "T-0108 YOLO", "runId": "r1"},
    {"workflow": "cf", "status": "completed", "title": "T-0107 done", "runId": "r2"},
    {"workflow": "cf", "status": "waiting", "title": "T-0110 limits", "runId": "r3"},
    {"workflow": "cf-watch", "status": "running", "title": "watch", "runId": "r4"},
]


def message(msg_id: str, model: str, output: int) -> str:
    return json.dumps(
        {
            "type": "assistant",
            "timestamp": "2026-11-26T17:04:08.583Z",
            "message": {
                "id": msg_id,
                "model": model,
                "usage": {"input_tokens": 0, "output_tokens": output},
            },
        }
    )


def run_cf(tmp_path: Path, *args: str) -> ProcessResult:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    listing = tmp_path / "runs.json"
    listing.write_text(json.dumps(RUNS), encoding="utf-8")
    write_script(bin_dir / "t3", f'case "$*" in "workflow list --json") cat {listing} ;; esac')
    projects = tmp_path / "projects"
    for dir_name, lines in {
        "-w-code-factory-cf-T-0108-yolo-aaaa": [
            message("a", "claude-opus-5-5", 1_000_000),
            message("a", "claude-opus-5-5", 1_000_000),
        ],
        "-w-code-factory-cf-T-0110-limits-bbbb": [message("b", "claude-new-model", 1_000_000)],
    }.items():
        (projects / dir_name).mkdir(parents=True)
        (projects / dir_name / "s.jsonl").write_text("\n".join(lines), encoding="utf-8")
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "PYTHONPATH": CF_PYTHONPATH,
        "CF_WORKFLOWS": str(REPO / "t3" / "workflows"),
        "CF_CLAUDE_PROJECTS": str(projects),
    }
    return run((*CF_ARGV, *args), cwd=None, env=env, timeout=60)


def test_spend_lists_live_tasks_and_uses_the_workflow_pricing(tmp_path: Path) -> None:
    result = run_cf(tmp_path, "spend")

    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[1] == "  T-0108  $20.00"  # one message listed twice, opus output $20 per 1M
    assert lines[2] == "  T-0110  $20.00"  # unknown model at the dearest known price
    assert "T-0107" not in result.stdout
    assert "claude-new-model" in lines[3]


def test_spend_named_tasks_include_an_ended_one_and_a_task_without_transcripts(
    tmp_path: Path,
) -> None:
    result = run_cf(tmp_path, "spend", "T-0108", "T-0999")

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[1:3] == ["  T-0108  $20.00", "  T-0999  $0.00"]


def test_spend_rejects_a_bad_task_id(tmp_path: Path) -> None:
    result = run_cf(tmp_path, "spend", "../x")

    assert result.returncode != 0
