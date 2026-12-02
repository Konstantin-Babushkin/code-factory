import json
import os
import sys
from pathlib import Path

import pytest
from cf_cmd import CF_ARGV, CF_PYTHONPATH
from shell import ProcessResult, run

T3_LIST_CAP = 500
LIVE_RUN = "live-cf"
ENDED_RUN = "ended-cf"

# Mirrors t3 0.1.12 `workflow list`: newest first, filters by status and tag, then the 500 cap.
FAKE_T3 = f"""#!{sys.executable}
import json, sys
from pathlib import Path

here = Path(__file__).parent
args = sys.argv[1:]
with open(here / "calls", "a") as calls:
    calls.write(" ".join(args) + "\\n")
runs = json.loads((here / "runs.json").read_text())
if args[:2] == ["workflow", "list"]:
    def flag(name):
        return args[args.index(name) + 1] if name in args else None
    status, tag = flag("--status"), flag("--tag")
    listed = [
        r for r in sorted(runs, key=lambda r: r["startedAt"], reverse=True)
        if (status is None or r["status"] == status) and (tag is None or tag in r["tags"])
    ]
    print(json.dumps(listed[:{T3_LIST_CAP}]))
elif args[:2] == ["workflow", "show"]:
    run = next(r for r in runs if r["runId"] == args[2])
    steps = [{{"name": "implement/ask-1", "kind": "ask", "status": "running"}}]
    print(json.dumps({{"run": run, "steps": steps}}))
elif args[:2] == ["workflow", "signal"]:
    print("signalled")
"""


def cf_row(run_id: str, title: str, status: str, started_at: str) -> dict[str, object]:
    return {
        "runId": run_id,
        "workflow": "cf",
        "version": 9,
        "title": title,
        "status": status,
        "tags": ["cf", "code-factory", title.split(" ", maxsplit=1)[0]],
        "startedAt": started_at,
    }


def chat_rows(count: int) -> list[dict[str, object]]:
    return [
        {
            "runId": f"tg-{i}",
            "workflow": "cf-tg",
            "version": 1,
            "title": "tg",
            "status": "completed",
            "tags": [],
            "startedAt": f"2026-12-02T{i // 60:02d}:{i % 60:02d}:00.000Z",
        }
        for i in range(count)
    ]


class CappedT3:
    def __init__(self, tmp_path: Path) -> None:
        self.bin_dir = tmp_path / "bin"
        self.bin_dir.mkdir()
        rows = [
            cf_row(ENDED_RUN, "T-0112 done", "completed", "2026-11-30T09:00:00.000Z"),
            cf_row(LIVE_RUN, "T-0113 still waiting", "waiting", "2026-12-01T09:00:00.000Z"),
            *chat_rows(T3_LIST_CAP + 100),
        ]
        (self.bin_dir / "runs.json").write_text(json.dumps(rows), encoding="utf-8")
        script = self.bin_dir / "t3"
        script.write_text(FAKE_T3, encoding="utf-8")
        script.chmod(0o755)
        self.env = {
            "PATH": f"{self.bin_dir}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "PYTHONPATH": CF_PYTHONPATH,
        }

    def cf(self, *args: str) -> ProcessResult:
        return run((*CF_ARGV, *args), cwd=None, env=self.env, timeout=60)

    def calls(self) -> list[str]:
        return (self.bin_dir / "calls").read_text(encoding="utf-8").splitlines()


@pytest.fixture
def t3(tmp_path: Path) -> CappedT3:
    return CappedT3(tmp_path)


def test_ls_lists_a_live_cf_run_older_than_the_newest_500_runs(t3: CappedT3) -> None:
    result = t3.cf("ls")

    assert result.returncode == 0, result.stderr
    assert [line.split()[0] for line in result.stdout.splitlines()] == [LIVE_RUN]


def test_ls_all_lists_live_and_ended_cf_runs_newest_first(t3: CappedT3) -> None:
    result = t3.cf("ls", "--all")

    assert result.returncode == 0, result.stderr
    assert [line.split()[0] for line in result.stdout.splitlines()] == [LIVE_RUN, ENDED_RUN]


def test_show_finds_live_and_ended_cf_runs_by_task_id(t3: CappedT3) -> None:
    live = t3.cf("show", "T-0113")
    ended = t3.cf("show", "T-0112")

    assert live.returncode == 0, live.stderr
    assert live.stdout.startswith("T-0113 still waiting  [waiting]")
    assert ended.returncode == 0, ended.stderr
    assert ended.stdout.startswith("T-0112 done  [completed]")


def test_answer_finds_the_live_cf_run_by_task_id(t3: CappedT3) -> None:
    result = t3.cf("answer", "T-0113", "retry")

    assert result.returncode == 0, result.stderr
    signal = '{"choice": "retry"}'
    assert f"workflow signal {signal} --run {LIVE_RUN} --wait implement/ask-1" in t3.calls()
