import json
import logging
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import pytest
from redaction import assert_secret_absent
from test_e2e_pipeline import Scene, make_scene, run_to_review_gate

from code_factory.cli import JsonLogFormatter
from code_factory.models import PrState
from code_factory.status import Status

SECRET = "SECRET-OBS-1"
BRIEF_MARKER = "BRIEF-MARKER-7"
REPORT_MARKER = "REPORT-MARKER-3"
VERIFY_MARKER = "VERIFY-MARKER-5"
BRIEF = f"# Retry cap\n\n{BRIEF_MARKER} use the token {SECRET} to log in\n"
AGENT_STAGES = frozenset({"discuss", "plan", "implement", "ai_review", "acceptance_run"})
OBSERVED_LOGGERS = ("code_factory.tick", "code_factory.stages")
OUTBOX_FLUSH_EVENTS = frozenset(
    {
        "thread archived",
        "thread already gone",
        "thread archive abandoned",
        "thread status update failed",
    }
)
Line = dict[str, object]


@dataclass(frozen=True)
class ObservedRun:
    scene: Scene
    records: list[logging.LogRecord]
    lines: list[Line]


def is_observed(record: logging.LogRecord) -> bool:
    return record.name.startswith(OBSERVED_LOGGERS)


def parse(record: logging.LogRecord) -> Line:
    payload: Line = json.loads(JsonLogFormatter().format(record))
    return payload


@pytest.fixture
def observed(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> ObservedRun:
    scene = make_scene(
        tmp_path,
        capsys,
        monkeypatch,
        verify_command=f"echo {VERIFY_MARKER}",
        extra_environ={"CF_SMOKE_TOKEN": SECRET},
    )
    at_review = run_to_review_gate(
        scene, tmp_path, brief=BRIEF, implement_summary=f"{REPORT_MARKER} cap is configurable"
    )
    assert at_review.pr_url is not None
    scene.host.states[at_review.pr_url] = deque([PrState.MERGED])
    scene.tick()
    assert scene.task().status is Status.DONE
    records = [record for record in caplog.records if is_observed(record)]
    return ObservedRun(scene, records, [parse(record) for record in records])


def lines_with_task(run: ObservedRun) -> list[Line]:
    return [line for line in run.lines if "task_id" in line]


def test_the_run_is_long_enough_to_mean_something(observed: ObservedRun) -> None:
    events = {line["event"] for line in lines_with_task(observed)}

    assert {
        "dispatch decision",
        "task transition",
        "stage dispatched",
        "command started",
        "command finished",
        "pr created",
        "pr state changed",
        "worktree and branch removed",
    } <= events


def test_every_task_line_names_its_stage_and_attempt(observed: ObservedRun) -> None:
    missing = {
        (str(line["event"]), tuple(sorted({"stage", "attempt"} - line.keys())))
        for line in lines_with_task(observed)
        if not {"stage", "attempt"} <= line.keys()
    }

    assert missing == set()


def test_every_line_inside_a_run_carries_the_lease_key(observed: ObservedRun) -> None:
    open_leases: dict[str, object] = {}
    wrong: set[tuple[str, object]] = set()
    for line in lines_with_task(observed):
        if line["event"] in OUTBOX_FLUSH_EVENTS:
            continue
        task_id = str(line["task_id"])
        is_dispatch = line["event"] == "task transition" and line["reason"] == "dispatch"
        if is_dispatch:
            open_leases[task_id] = line.get("run_id")
        if task_id in open_leases and line.get("run_id") != open_leases[task_id]:
            wrong.add((str(line["event"]), line.get("run_id")))
        is_run_end = (
            line["event"] == "task transition"
            and line["from_status"] == "running"
            and line["to_status"] != "running"
        )
        if is_run_end:
            open_leases.pop(task_id, None)

    assert wrong == set()
    assert open_leases == {}


def test_agent_dispatch_and_finish_lines_carry_the_thread_and_run_ends_carry_the_cost(
    observed: ObservedRun,
) -> None:
    dispatched = [
        line
        for line in observed.lines
        if line["event"] == "stage dispatched" and line["stage"] in AGENT_STAGES
    ]
    agent_ends = [
        line
        for line in observed.lines
        if line["event"] == "task transition"
        and line["from_stage"] in AGENT_STAGES
        and line["from_status"] == "running"
    ]
    run_ends = [
        line
        for line in observed.lines
        if line["event"] == "task transition" and line.get("outcome") is not None
    ]

    assert len(dispatched) == len(agent_ends) == 5
    assert [line.get("thread_id") for line in dispatched] == [
        "thread-1",
        "thread-1",
        "thread-1",
        "thread-2",
        "thread-3",
    ]
    assert [line.get("thread_id") for line in agent_ends] == [
        "thread-1",
        "thread-1",
        "thread-1",
        "thread-2",
        "thread-3",
    ]
    assert len(run_ends) == 8
    assert all(isinstance(line.get("cost_usd"), float) for line in run_ends)
    assert sum(float(str(line["cost_usd"])) for line in run_ends) > 0


def test_no_secret_reaches_a_log_record_or_a_task_file_except_the_operators_own_brief(
    observed: ObservedRun,
) -> None:
    store = observed.scene.store
    assert_secret_absent(SECRET, records=observed.records)
    brief = next(store.tasks_dir.glob("T-0001-*/brief.md"))
    assert SECRET in brief.read_text(encoding="utf-8")
    for path in sorted(store.tasks_dir.rglob("*")):
        if path.is_file() and path != brief:
            assert_secret_absent(SECRET, texts=[path.read_bytes().decode("utf-8", "replace")])
    prompt = next(store.tasks_dir.glob("T-0001-*/runs/01-discuss/prompt.md"))
    assert "use the token *** to log in" in prompt.read_text(encoding="utf-8")


def test_prompts_reports_and_command_output_stay_out_of_the_logs(observed: ObservedRun) -> None:
    for marker in (BRIEF_MARKER, REPORT_MARKER, VERIFY_MARKER):
        assert_secret_absent(marker, records=observed.records)
        assert_secret_absent(marker, texts=[json.dumps(line) for line in observed.lines])

    store = observed.scene.store
    review = next(store.tasks_dir.glob("T-0001-*/review.md")).read_text(encoding="utf-8")
    assert REPORT_MARKER in review
    assert VERIFY_MARKER in review
