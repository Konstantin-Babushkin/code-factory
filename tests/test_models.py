from pathlib import Path

import pytest
import yaml
from factories import FIXED_NOW, make_task
from pydantic import ValidationError

from code_factory.models import (
    FactoryConfig,
    Gate,
    JournalEntry,
    RunLease,
    Stage,
    Task,
    TaskState,
)

REPO_URL = "git@github.com:o/r.git"

V0_STATES = {
    "queued",
    "aligning",
    "awaiting_approval",
    "approved",
    "implementing",
    "verifying",
    "rebasing",
    "awaiting_review",
    "blocked",
    "failed",
    "held",
    "done",
    "cancelled",
}


def valid_task_data() -> dict[str, object]:
    return {
        "id": "T-0001",
        "slug": "sample-task",
        "title": "Sample task",
        "kind": "feature",
        "priority": 2,
        "gate": "human",
        "state": "queued",
        "created_at": "2026-11-06T10:00:00Z",
        "base_ref": "main",
    }


def task_data_with(**changes: object) -> dict[str, object]:
    return {**valid_task_data(), **changes}


def config_data_with(**changes: object) -> dict[str, object]:
    return {"target": {"repo_url": REPO_URL}, **changes}


def test_valid_task_data_is_accepted() -> None:
    task = Task.model_validate(valid_task_data())

    assert task.id == "T-0001"
    assert task.state is TaskState.QUEUED


def test_task_survives_yaml_round_trip() -> None:
    task = make_task(
        TaskState.IMPLEMENTING,
        stage_attempts={Stage.ALIGN: 1, Stage.IMPLEMENT: 2},
        run=RunLease(id="03-implement", sent_at=FIXED_NOW, heartbeat_at=FIXED_NOW),
    ).model_copy(update={"worktree": Path("/abs/wt"), "base_sha": "1e10000"})

    text = yaml.safe_dump(task.model_dump(mode="json"), sort_keys=False)
    restored = Task.model_validate(yaml.safe_load(text))

    assert restored == task


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(task_data_with(bogus=1), id="unknown key rejected"),
        pytest.param(
            {k: v for k, v in valid_task_data().items() if k != "title"},
            id="missing title rejected",
        ),
        pytest.param(task_data_with(id="T-7"), id="id T-7 rejected"),
        pytest.param(task_data_with(slug="Bad Slug"), id="slug with space and capitals rejected"),
        pytest.param(task_data_with(slug="a" * 41), id="slug over 40 chars rejected"),
        pytest.param(task_data_with(priority=0), id="priority 0 rejected"),
        pytest.param(
            task_data_with(created_at="2026-11-06T10:00:00"), id="naive created_at rejected"
        ),
        pytest.param(task_data_with(state="bogus"), id="unknown state rejected"),
        pytest.param(task_data_with(attempt=-1), id="negative attempt rejected"),
        pytest.param(task_data_with(cost_usd=-0.5), id="negative cost rejected"),
        pytest.param(task_data_with(title=""), id="empty title rejected"),
        pytest.param(
            task_data_with(run={"id": "r", "sent_at": "2026-11-06T10:00:00"}),
            id="naive run.sent_at rejected",
        ),
    ],
)
def test_task_rejects_malformed_input(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Task.model_validate(data)


def test_task_states_match_v0_section_6() -> None:
    assert {state.value for state in TaskState} == V0_STATES


@pytest.mark.parametrize(
    ("state", "resume_state"),
    [
        pytest.param(TaskState.HELD, None, id="held without resume_state rejected"),
        pytest.param(TaskState.BLOCKED, None, id="blocked without resume_state rejected"),
        pytest.param(TaskState.QUEUED, TaskState.IMPLEMENTING, id="queued with resume_state"),
        pytest.param(TaskState.DONE, TaskState.QUEUED, id="done with resume_state rejected"),
        pytest.param(TaskState.HELD, TaskState.HELD, id="held resuming to held rejected"),
        pytest.param(TaskState.HELD, TaskState.BLOCKED, id="held resuming to blocked rejected"),
        pytest.param(TaskState.HELD, TaskState.DONE, id="held resuming to done rejected"),
        pytest.param(TaskState.HELD, TaskState.CANCELLED, id="held resuming to cancelled rejected"),
        pytest.param(TaskState.BLOCKED, TaskState.HELD, id="blocked resuming to held rejected"),
    ],
)
def test_resume_state_invariant_rejects(state: TaskState, resume_state: TaskState | None) -> None:
    with pytest.raises(ValidationError):
        make_task(state, resume_state=resume_state)


@pytest.mark.parametrize(
    ("state", "resume_state"),
    [
        pytest.param(TaskState.HELD, TaskState.IMPLEMENTING, id="held resuming to implementing"),
        pytest.param(TaskState.BLOCKED, TaskState.ALIGNING, id="blocked resuming to aligning"),
        pytest.param(TaskState.FAILED, None, id="failed without resume_state"),
        pytest.param(TaskState.AWAITING_REVIEW, None, id="awaiting_review without resume_state"),
    ],
)
def test_resume_state_invariant_accepts(state: TaskState, resume_state: TaskState | None) -> None:
    assert make_task(state, resume_state=resume_state).resume_state is resume_state


def test_minimal_config_gets_v0_defaults() -> None:
    config = FactoryConfig.model_validate({"target": {"repo_url": REPO_URL}})

    assert config.gate_default is Gate.HUMAN
    assert config.auto_gate_max_ambiguity == 0.2
    assert config.wip_review_cap == 5
    assert config.max_running == 3
    assert config.stage_caps == {}
    assert config.stall_timeout_minutes == 15
    assert config.stage_timeout_minutes == {Stage.ALIGN: 20, Stage.IMPLEMENT: 90, Stage.VERIFY: 30}
    assert config.max_attempts_per_stage == 3
    assert (config.backoff.base_seconds, config.backoff.max_seconds) == (60, 1800)
    assert (config.budget_usd.per_task, config.budget_usd.per_day) == (15, 100)
    assert config.target.base_ref == "main"
    assert config.target.verify_command == "make verify"
    assert config.t3 is None
    assert config.verifier is None
    assert config.debt_feeder is None
    assert config.alerts is None
    assert config.gsd_version is None


@pytest.mark.parametrize("cap", [5, 10])
def test_wip_review_cap_inside_5_to_10_accepted(cap: int) -> None:
    assert FactoryConfig.model_validate(config_data_with(wip_review_cap=cap)).wip_review_cap == cap


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(config_data_with(wip_review_cap=4), id="wip_review_cap 4 rejected"),
        pytest.param(config_data_with(wip_review_cap=11), id="wip_review_cap 11 rejected"),
        pytest.param({}, id="missing target rejected"),
        pytest.param({"target": {"repo_url": ""}}, id="empty repo_url rejected"),
        pytest.param(config_data_with(stage_caps={"deploy": 1}), id="unknown stage key"),
        pytest.param(config_data_with(stage_caps={"implement": 0}), id="stage cap 0 rejected"),
        pytest.param(config_data_with(max_running=0), id="max_running 0 rejected"),
        pytest.param(config_data_with(auto_gate_max_ambiguity=-0.1), id="ambiguity -0.1 rejected"),
        pytest.param(config_data_with(auto_gate_max_ambiguity=1.1), id="ambiguity 1.1 rejected"),
        pytest.param(config_data_with(bogus=1), id="unknown top-level key rejected"),
    ],
)
def test_config_rejects_malformed_input(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        FactoryConfig.model_validate(data)


def test_config_accepts_stage_cap_for_known_stage() -> None:
    config = FactoryConfig.model_validate(config_data_with(stage_caps={"implement": 2}))

    assert config.stage_caps == {Stage.IMPLEMENT: 2}


def test_journal_entry_round_trips_through_json() -> None:
    entry = JournalEntry(
        at=FIXED_NOW, from_state=TaskState.QUEUED, to_state=TaskState.ALIGNING, reason="slot free"
    )

    assert JournalEntry.model_validate_json(entry.model_dump_json()) == entry


def test_journal_entry_creation_has_no_from_state() -> None:
    entry = JournalEntry(at=FIXED_NOW, from_state=None, to_state=TaskState.QUEUED, reason="created")

    assert entry.from_state is None


def test_journal_entry_rejects_naive_timestamp() -> None:
    with pytest.raises(ValidationError):
        JournalEntry.model_validate(
            {"at": "2026-11-06T10:00:00", "from_state": None, "to_state": "queued", "reason": "x"}
        )
