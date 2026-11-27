import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
from cf_cmd import CF_ARGV, CF_PYTHONPATH
from shell import ProcessResult, run
from stubs import write_script

HOLDS = [
    {
        "key": "cf/hold/radar",
        "value": {
            "since": "2026-11-26T10:00:00.000Z",
            "reason": "live test failed",
            "pr": "https://x/pull/7",
            "revertPr": "https://x/pull/8",
            "runId": "r1",
        },
    }
]


def run_cf(
    tmp_path: Path, *args: str, holds: Sequence[Mapping[str, object]] | None = None
) -> tuple[ProcessResult, list[str]]:
    record = tmp_path / "t3.record"
    listing = tmp_path / "holds.json"
    listing.write_text(json.dumps(holds or []), encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_script(
        bin_dir / "t3",
        f"""echo "$*" >> {record}
case "$*" in
  "workflow store list cf/hold/ --json") cat {listing} ;;
  "workflow store list cf/") printf 'cf/next-id\\n109\\n' ;;
esac""",
    )
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "PYTHONPATH": CF_PYTHONPATH,
    }
    result = run((*CF_ARGV, *args), cwd=None, env=env, timeout=30)
    calls = record.read_text(encoding="utf-8").splitlines() if record.exists() else []
    return result, calls


def test_hold_sets_the_store_entry(tmp_path: Path) -> None:
    result, calls = run_cf(tmp_path, "hold", "radar", "live", "test", "failed")

    assert result.returncode == 0, result.stderr
    assert len(calls) == 1
    prefix = "workflow store set cf/hold/radar "
    assert calls[0].startswith(prefix)
    value = json.loads(calls[0].removeprefix(prefix))
    assert value["reason"] == "live test failed"
    assert value["pr"] is None
    assert value["revertPr"] is None
    assert value["runId"] is None
    assert value["since"].endswith("Z")


def test_unhold_deletes_the_entry_and_wakes_waiting_runs(tmp_path: Path) -> None:
    result, calls = run_cf(tmp_path, "unhold", "radar")

    assert result.returncode == 0, result.stderr
    assert calls == [
        "workflow store delete cf/hold/radar",
        "workflow signal null --workflow cf --channel cf-hold",
    ]


@pytest.mark.parametrize(
    "args",
    [("hold",), ("hold", "radar"), ("hold", "../x", "why"), ("unhold",), ("unhold", "a b")],
)
def test_hold_and_unhold_reject_bad_arguments(tmp_path: Path, args: tuple[str, ...]) -> None:
    result, calls = run_cf(tmp_path, *args)

    assert result.returncode != 0
    assert calls == []


def test_unhold_succeeds_when_the_signal_fails(tmp_path: Path) -> None:
    record = tmp_path / "record"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_script(
        bin_dir / "t3",
        f'echo "$*" >> {record}\ncase "$*" in *signal*) exit 1 ;; esac',
    )
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "PYTHONPATH": CF_PYTHONPATH,
    }

    result = run((*CF_ARGV, "unhold", "radar"), cwd=None, env=env, timeout=30)

    assert result.returncode == 0, result.stderr
    assert "radar released" in result.stdout


def test_status_lists_holds(tmp_path: Path) -> None:
    result, _ = run_cf(tmp_path, "status", holds=HOLDS)

    assert result.returncode == 0, result.stderr
    assert "cf/next-id" in result.stdout
    assert "holds:" in result.stdout
    line = next(x for x in result.stdout.splitlines() if x.strip().startswith("radar"))
    assert "live test failed" in line
    assert "revert=https://x/pull/8" in line


def test_status_without_holds(tmp_path: Path) -> None:
    result, _ = run_cf(tmp_path, "status")

    assert result.returncode == 0, result.stderr
    assert "holds: none" in result.stdout
