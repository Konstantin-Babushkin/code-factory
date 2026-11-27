import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
import update_state
from shell import run
from stubs import write_script
from update_state import (
    MalformedT3Output,
    PauseRecord,
    WorkflowRun,
    busy_line,
    parse_pause_records,
    parse_runs,
    pause_line,
)

MODULE = Path(update_state.__file__)
NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
OWN = "factory-update"


def workflow_run(
    status: str, detail: str = "", workflow: str = "cf", run_id: str = "r1"
) -> WorkflowRun:
    return WorkflowRun(run_id=run_id, workflow=workflow, status=status, detail=detail)


def pause_record(until: str, reason: str | None) -> PauseRecord:
    return PauseRecord(
        until_text=until,
        until=datetime.fromisoformat(until.replace("Z", "+00:00")),
        reason=reason,
    )


@pytest.mark.parametrize(
    ("runs", "expected"),
    [
        pytest.param([], "quiet", id="no runs"),
        pytest.param([workflow_run("running")], "busy: r1", id="running code step"),
        pytest.param(
            [workflow_run("waiting", "agent implement")], "busy: r1", id="waiting on an agent turn"
        ),
        pytest.param([workflow_run("waiting", "person")], "quiet", id="waiting on a person"),
        pytest.param([workflow_run("waiting", "pr 12")], "quiet", id="waiting on a pr"),
        pytest.param([workflow_run("waiting")], "quiet", id="waiting without detail"),
        pytest.param([workflow_run("waiting", "agentless")], "quiet", id="detail only looks like"),
        pytest.param([workflow_run("completed")], "quiet", id="finished run"),
        pytest.param(
            [workflow_run("running", workflow="cf-watch")], "quiet", id="other workflow ignored"
        ),
        pytest.param(
            [
                workflow_run("running", run_id="a"),
                workflow_run("waiting", "person", run_id="b"),
                workflow_run("waiting", "agent verify", run_id="c"),
                workflow_run("running", workflow="cf-debt", run_id="d"),
            ],
            "busy: a c",
            id="busy ids in input order",
        ),
    ],
)
def test_busy_line(runs: list[WorkflowRun], expected: str) -> None:
    assert busy_line(runs) == expected


@pytest.mark.parametrize(
    ("records", "expected"),
    [
        pytest.param([], "none", id="no pause"),
        pytest.param([pause_record("2026-11-27T11:00:00Z", OWN)], "none", id="expired"),
        pytest.param([pause_record("2026-11-27T12:00:00Z", OWN)], "none", id="expires right now"),
        pytest.param(
            [pause_record("2026-11-27T13:00:00Z", OWN)],
            "ours 2026-11-27T13:00:00Z",
            id="live and ours, expiry verbatim",
        ),
        pytest.param([pause_record("2026-11-27T13:00:00Z", "usage")], "other", id="live, other"),
        pytest.param([pause_record("2026-11-27T13:00:00Z", None)], "other", id="live, no reason"),
        pytest.param(
            [
                pause_record("2026-11-27T13:00:00Z", "usage"),
                pause_record("2026-11-27T11:00:00Z", OWN),
            ],
            "other",
            id="expired ours does not hide a live other",
        ),
    ],
)
def test_pause_line(records: list[PauseRecord], expected: str) -> None:
    assert pause_line(records, OWN, NOW) == expected


def test_parse_runs_reads_t3_fields() -> None:
    raw = json.dumps(
        [
            {"runId": "a", "workflow": "cf", "status": "waiting", "detail": "agent spec"},
            {"runId": "b", "workflow": "cf", "status": "running", "detail": None},
            {"runId": "c", "workflow": "cf", "status": "running"},
        ]
    )

    assert parse_runs(raw) == [
        workflow_run("waiting", "agent spec", run_id="a"),
        workflow_run("running", run_id="b"),
        workflow_run("running", run_id="c"),
    ]


def test_parse_pause_records_ignores_other_keys() -> None:
    raw = json.dumps(
        [
            {"key": "cf/other", "value": "not an object"},
            {"key": "cf/pause", "value": {"until": "2026-11-27T13:00:00Z", "reason": OWN}},
        ]
    )

    assert parse_pause_records(raw) == [pause_record("2026-11-27T13:00:00Z", OWN)]


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param('{"runId": "a"}', id="not a list"),
        pytest.param('["x"]', id="row not an object"),
        pytest.param('[{"workflow": "cf", "status": "running"}]', id="missing run id"),
        pytest.param('[{"runId": 1, "workflow": "cf", "status": "running"}]', id="id not text"),
    ],
)
def test_parse_runs_rejects_malformed_output(raw: str) -> None:
    with pytest.raises(MalformedT3Output):
        parse_runs(raw)


@pytest.mark.parametrize(
    "value",
    [
        pytest.param('"x"', id="value not an object"),
        pytest.param("{}", id="missing until"),
        pytest.param('{"until": "2026-11-27T13:00:00"}', id="until without timezone"),
        pytest.param('{"until": "2026-11-27T13:00:00Z", "reason": 5}', id="reason not text"),
    ],
)
def test_parse_pause_records_rejects_malformed_output(value: str) -> None:
    raw = f'[{{"key": "cf/pause", "value": {value}}}]'

    with pytest.raises((MalformedT3Output, ValueError)):
        parse_pause_records(raw)


@pytest.fixture
def t3_env(tmp_path: Path) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_script(bin_dir / "t3", f'cat "{tmp_path / "t3.out"}"; exit "${{FAKE_T3_RC:-0}}"')
    return {"PATH": f"{bin_dir}:{os.environ['PATH']}", "T3_OUT": str(tmp_path / "t3.out")}


def run_command(
    env: dict[str, str], command: list[str], t3_output: str, t3_rc: int = 0
) -> tuple[int, str]:
    Path(env["T3_OUT"]).write_text(t3_output, encoding="utf-8")
    result = run(
        (sys.executable, str(MODULE), *command),
        cwd=None,
        env={**env, "FAKE_T3_RC": str(t3_rc)},
        timeout=30,
    )
    return result.returncode, result.stdout


def test_busy_runs_command_prints_the_decision_line(t3_env: dict[str, str]) -> None:
    runs = [{"runId": "a", "workflow": "cf", "status": "running", "detail": None}]

    code, out = run_command(t3_env, ["busy-runs"], json.dumps(runs))

    assert (code, out) == (0, "busy: a\n")


def test_pause_state_command_prints_the_decision_line(t3_env: dict[str, str]) -> None:
    row = {"key": "cf/pause", "value": {"until": "2999-01-01T00:00:00Z", "reason": OWN}}

    code, out = run_command(t3_env, ["pause-state", OWN], json.dumps([row]))

    assert (code, out) == (0, "ours 2999-01-01T00:00:00Z\n")


@pytest.mark.parametrize("command", [["busy-runs"], ["pause-state", OWN]])
@pytest.mark.parametrize(
    ("t3_output", "t3_rc"),
    [
        pytest.param("not json", 0, id="malformed json"),
        pytest.param('{"a": 1}', 0, id="wrong shape"),
        pytest.param("[]", 1, id="t3 exits non-zero"),
    ],
)
def test_commands_fail_closed(
    t3_env: dict[str, str], command: list[str], t3_output: str, t3_rc: int
) -> None:
    code, out = run_command(t3_env, command, t3_output, t3_rc)

    assert code != 0
    assert out == ""


def test_pause_state_without_a_reason_is_a_usage_error(t3_env: dict[str, str]) -> None:
    code, out = run_command(t3_env, ["pause-state"], "[]")

    assert code != 0
    assert out == ""
