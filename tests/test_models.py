import json
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from factories import FIXED_NOW, make_task
from pydantic import ValidationError

from code_factory.models import (
    TITLE_LIMIT,
    AgentChoice,
    AlertsConfig,
    BudgetConfig,
    Clean,
    Conflict,
    DebtPreference,
    DiffStat,
    FactoryConfig,
    FailureKind,
    FieldSpec,
    FieldType,
    JournalEntry,
    ManagerMode,
    ModelPrice,
    PrRef,
    PrState,
    ResumeStatusError,
    RunFacts,
    RunLease,
    RunSession,
    SendReceipt,
    StageKind,
    StagePresenceError,
    StageSpec,
    T3Config,
    Task,
    ThreadSpec,
    ThreadStart,
    ThreadState,
    ThreadStatus,
    ThreadTitleError,
    TokenUsage,
    WatchdogAction,
    session_title,
    title_first_word,
)
from code_factory.status import FINISHED_STATUSES, PARKED_STATUSES, Status

REPO_URL = "git@github.com:o/r.git"


def valid_task_data() -> dict[str, object]:
    return {
        "id": "T-0001",
        "slug": "sample-task",
        "title": "Sample task",
        "kind": "feature",
        "priority": 2,
        "stage": "discuss",
        "status": "queued",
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
    assert task.stage == "discuss"
    assert task.status is Status.QUEUED


def test_a_legacy_null_verified_base_sha_is_dropped_on_load() -> None:
    data = make_task().model_dump(mode="json")
    data["verified_base_sha"] = None

    task = Task.model_validate(data)

    assert "verified_base_sha" not in task.model_dump()


def test_a_non_null_verified_base_sha_is_rejected() -> None:
    data = make_task().model_dump(mode="json")
    data["verified_base_sha"] = "abc123"

    with pytest.raises(ValidationError, match="verified_base_sha"):
        Task.model_validate(data)


def test_task_survives_yaml_round_trip() -> None:
    task = make_task(
        Status.RUNNING,
        stage="implement",
        stage_attempts={"discuss": 1, "implement": 2},
        run=RunLease(
            id="implement:3",
            run_dir="03-implement",
            sent_at=FIXED_NOW,
            heartbeat_at=FIXED_NOW,
            baseline_run_id="run-1",
            agent_run_id="run-2",
            nudged=True,
            rounds=2,
        ),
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
        pytest.param(task_data_with(status="bogus"), id="unknown status rejected"),
        pytest.param(
            task_data_with(stage="Bad Stage"), id="stage with space and capitals rejected"
        ),
        pytest.param(task_data_with(gate="human"), id="old gate key rejected"),
        pytest.param(task_data_with(state="queued"), id="old state key rejected"),
        pytest.param(task_data_with(resume_state="queued"), id="old resume_state key rejected"),
        pytest.param(task_data_with(attempt=-1), id="negative attempt rejected"),
        pytest.param(task_data_with(cost_usd=-0.5), id="negative cost rejected"),
        pytest.param(task_data_with(title=""), id="empty title rejected"),
        pytest.param(
            task_data_with(
                run={"id": "r", "run_dir": "01-discuss", "sent_at": "2026-11-06T10:00:00"}
            ),
            id="naive run.sent_at rejected",
        ),
    ],
)
def test_task_rejects_malformed_input(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Task.model_validate(data)


@pytest.mark.parametrize(
    ("status", "resume_status"),
    [
        pytest.param(Status.HELD, None, id="held without resume_status rejected"),
        pytest.param(Status.BLOCKED, None, id="blocked without resume_status rejected"),
        pytest.param(Status.QUEUED, Status.RUNNING, id="queued with resume_status rejected"),
        pytest.param(Status.DONE, Status.QUEUED, id="done with resume_status rejected"),
        pytest.param(Status.HELD, Status.HELD, id="held resuming to held rejected"),
        pytest.param(Status.HELD, Status.BLOCKED, id="held resuming to blocked rejected"),
        pytest.param(Status.HELD, Status.DONE, id="held resuming to done rejected"),
        pytest.param(Status.HELD, Status.CANCELLED, id="held resuming to cancelled rejected"),
        pytest.param(Status.BLOCKED, Status.HELD, id="blocked resuming to held rejected"),
    ],
)
def test_resume_status_invariant_rejects(status: Status, resume_status: Status | None) -> None:
    with pytest.raises(ValidationError):
        make_task(status, resume_status=resume_status)


def test_resume_status_error_message_names_both_values() -> None:
    error = ResumeStatusError(Status.HELD, None)

    assert str(error) == "invalid resume_status None for status held"


@pytest.mark.parametrize(
    ("status", "resume_status"),
    [
        pytest.param(Status.HELD, Status.RUNNING, id="held resuming to running"),
        pytest.param(Status.BLOCKED, Status.QUEUED, id="blocked resuming to queued"),
        pytest.param(Status.FAILED, None, id="failed without resume_status"),
        pytest.param(Status.WAITING, None, id="waiting without resume_status"),
    ],
)
def test_resume_status_invariant_accepts(status: Status, resume_status: Status | None) -> None:
    assert make_task(status, resume_status=resume_status).resume_status is resume_status


@pytest.mark.parametrize("status", sorted(FINISHED_STATUSES))
def test_finished_task_with_a_stage_is_rejected(status: Status) -> None:
    with pytest.raises(ValidationError):
        Task.model_validate({**make_task().model_dump(), "status": status, "stage": "discuss"})


@pytest.mark.parametrize("status", [Status.QUEUED, Status.RUNNING])
def test_active_task_without_a_stage_is_rejected(status: Status) -> None:
    with pytest.raises(ValidationError):
        Task.model_validate({**make_task().model_dump(), "status": status, "stage": None})


def test_stage_presence_error_message_names_both_values() -> None:
    error = StagePresenceError("discuss", Status.DONE)

    assert str(error) == "stage discuss is invalid for status done"


def test_minimal_config_gets_v0_defaults() -> None:
    config = FactoryConfig.model_validate({"target": {"repo_url": REPO_URL}})

    assert config.auto_gate_max_ambiguity == 0.2
    assert config.wip_review_cap == 5
    assert config.max_running == 3
    assert config.stage_caps == {}
    assert config.stall_timeout_minutes == 15
    assert config.stage_timeout_minutes == {}
    assert config.max_attempts_per_stage == 3
    assert (config.backoff.base_seconds, config.backoff.max_seconds) == (60, 1800)
    assert (config.budget_usd.per_task, config.budget_usd.per_day) == (None, None)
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
        pytest.param(config_data_with(gate_default="human"), id="gate_default rejected"),
        pytest.param(
            config_data_with(debt_feeder={"enabled": True, "source_glob": "x", "gate": "human"}),
            id="debt_feeder.gate rejected",
        ),
        pytest.param(config_data_with(stage_caps={"implement": 0}), id="stage cap 0 rejected"),
        pytest.param(config_data_with(max_running=0), id="max_running 0 rejected"),
        pytest.param(config_data_with(auto_gate_max_ambiguity=-0.1), id="ambiguity -0.1 rejected"),
        pytest.param(config_data_with(auto_gate_max_ambiguity=1.1), id="ambiguity 1.1 rejected"),
        pytest.param(config_data_with(bogus=1), id="unknown top-level key rejected"),
        pytest.param(config_data_with(max_attempts_per_stage=0), id="max_attempts 0 rejected"),
        pytest.param(config_data_with(stall_timeout_minutes=0), id="stall_timeout 0 rejected"),
        pytest.param(config_data_with(backoff={"base_seconds": -1}), id="backoff base -1 rejected"),
        pytest.param(config_data_with(backoff={"max_seconds": -1}), id="backoff max -1 rejected"),
        pytest.param(config_data_with(budget_usd={"per_task": 0}), id="per_task 0 rejected"),
        pytest.param(config_data_with(budget_usd={"per_task": -1}), id="per_task -1 rejected"),
        pytest.param(config_data_with(budget_usd={"per_day": 0}), id="per_day 0 rejected"),
        pytest.param(config_data_with(budget_usd={"per_day": -5}), id="per_day -5 rejected"),
    ],
)
def test_config_rejects_malformed_input(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        FactoryConfig.model_validate(data)


def test_config_accepts_number_bounds_at_the_edge() -> None:
    config = FactoryConfig.model_validate(
        config_data_with(
            max_attempts_per_stage=1,
            stall_timeout_minutes=1,
            backoff={"base_seconds": 0, "max_seconds": 0},
            budget_usd={"per_task": 0.01, "per_day": 0.01},
        )
    )

    assert (config.max_attempts_per_stage, config.stall_timeout_minutes) == (1, 1)
    assert (config.backoff.base_seconds, config.backoff.max_seconds) == (0, 0)
    assert (config.budget_usd.per_task, config.budget_usd.per_day) == (0.01, 0.01)


def test_usage_limit_pause_minutes_defaults_to_60() -> None:
    config = FactoryConfig.model_validate(config_data_with())

    assert config.usage_limit.pause_minutes == 60


@pytest.mark.parametrize("minutes", [0, 1441])
def test_usage_limit_pause_minutes_outside_1_to_1440_is_rejected(minutes: int) -> None:
    with pytest.raises(ValidationError):
        FactoryConfig.model_validate(config_data_with(usage_limit={"pause_minutes": minutes}))


@pytest.mark.parametrize("minutes", [1, 90, 1440])
def test_usage_limit_pause_minutes_inside_1_to_1440_is_accepted(minutes: int) -> None:
    config = FactoryConfig.model_validate(config_data_with(usage_limit={"pause_minutes": minutes}))

    assert config.usage_limit.pause_minutes == minutes


def test_config_accepts_explicit_null_budgets() -> None:
    config = FactoryConfig.model_validate(
        config_data_with(budget_usd={"per_task": None, "per_day": None})
    )

    assert (config.budget_usd.per_task, config.budget_usd.per_day) == (None, None)


def test_config_accepts_stage_cap_keyed_by_plain_name() -> None:
    config = FactoryConfig.model_validate(config_data_with(stage_caps={"implement": 2}))

    assert config.stage_caps == {"implement": 2}


def test_journal_entry_round_trips_through_json() -> None:
    entry = JournalEntry(
        at=FIXED_NOW,
        from_stage="discuss",
        from_status=Status.WAITING,
        to_stage="plan",
        to_status=Status.QUEUED,
        reason="operator approve",
    )

    assert JournalEntry.model_validate_json(entry.model_dump_json()) == entry


def test_journal_entry_round_trips_a_runner_sha() -> None:
    entry = JournalEntry(
        at=FIXED_NOW,
        from_stage=None,
        from_status=None,
        to_stage="discuss",
        to_status=Status.QUEUED,
        reason="created",
        runner_sha="0123456789abcdef0123456789abcdef01234567",
    )

    assert JournalEntry.model_validate_json(entry.model_dump_json()) == entry


def test_journal_line_written_before_runner_sha_existed_still_loads() -> None:
    line = (
        '{"at": "2026-11-06T10:00:00Z", "from_stage": null, "from_status": null,'
        ' "to_stage": "discuss", "to_status": "queued", "reason": "created",'
        ' "run_id": null, "cost_usd": null}'
    )

    assert JournalEntry.model_validate_json(line).runner_sha is None


def journal_line(**changes: object) -> str:
    fields: dict[str, object] = {
        "at": "2026-11-06T10:00:00Z",
        "from_stage": None,
        "from_status": None,
        "to_stage": "discuss",
        "to_status": "queued",
        "reason": "created",
        **changes,
    }
    return json.dumps(fields)


def test_journal_line_written_before_failure_existed_still_loads() -> None:
    assert JournalEntry.model_validate_json(journal_line()).failure is None


@pytest.mark.parametrize("kind", list(FailureKind))
def test_each_failure_kind_round_trips_through_the_journal(kind: FailureKind) -> None:
    entry = JournalEntry.model_validate_json(journal_line(failure=kind.value))

    assert entry.failure is kind
    assert JournalEntry.model_validate_json(entry.model_dump_json()) == entry


def test_journal_entry_rejects_an_unknown_failure_kind() -> None:
    with pytest.raises(ValidationError):
        JournalEntry.model_validate_json(journal_line(failure="because"))


def test_failure_kind_is_a_closed_set_of_ten() -> None:
    assert len(FailureKind) == 10


def test_journal_entry_creation_has_no_from_position() -> None:
    entry = JournalEntry(
        at=FIXED_NOW,
        from_stage=None,
        from_status=None,
        to_stage="discuss",
        to_status=Status.QUEUED,
        reason="created",
    )

    assert (entry.from_stage, entry.from_status) == (None, None)


def test_journal_entry_rejects_naive_timestamp() -> None:
    with pytest.raises(ValidationError):
        JournalEntry.model_validate(
            {
                "at": "2026-11-06T10:00:00",
                "from_stage": None,
                "from_status": None,
                "to_stage": "discuss",
                "to_status": "queued",
                "reason": "x",
            }
        )


def test_statuses_are_the_fixed_l21_set() -> None:
    assert {status.value for status in Status} == {
        "queued",
        "running",
        "waiting",
        "blocked",
        "failed",
        "held",
        "done",
        "cancelled",
    }
    assert {Status.HELD, Status.BLOCKED} == PARKED_STATUSES
    assert {Status.DONE, Status.CANCELLED} == FINISHED_STATUSES


ACTIVITY = datetime(2026, 11, 6, 4, 36, 29, tzinfo=UTC)


def thread_state_data(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "thread_id": "mcp:1",
        "status": ThreadStatus.IDLE,
        "last_activity": ACTIVITY,
        "last_message": "hello",
        "branch": "cf/T-0001",
        "worktree_path": Path("/w"),
        "latest_run_id": "run:1",
        "active_run_id": None,
        "link": "t3://thread/mcp:1",
    }
    return data | overrides


def test_thread_and_pr_vocabularies_are_closed() -> None:
    assert {m.value for m in ThreadStatus} == {"idle", "busy", "waiting_for_answer", "failed"}
    assert {m.value for m in PrState} == {"open", "merged", "closed", "changes_requested"}


def test_thread_state_builds_and_accepts_none_for_optional_fields() -> None:
    full = ThreadState.model_validate(thread_state_data())
    bare = ThreadState.model_validate(
        thread_state_data(
            last_message=None,
            branch=None,
            worktree_path=None,
            latest_run_id=None,
            active_run_id=None,
            link=None,
        )
    )

    assert full.status is ThreadStatus.IDLE
    assert bare.branch is None


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"last_activity": datetime(2026, 11, 6, 4, 36, 29)}, id="naive datetime"),
        pytest.param({"surprise": 1}, id="unknown key"),
    ],
)
def test_thread_state_rejects_bad_input(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ThreadState.model_validate(thread_state_data(**overrides))


def test_thread_state_is_frozen() -> None:
    state = ThreadState.model_validate(thread_state_data())

    with pytest.raises(ValidationError):
        state.thread_id = "other"  # type: ignore[misc]


def test_thread_spec_title_must_start_with_the_task_number() -> None:
    assert ThreadSpec("0001 discuss", "main", "cf/T-0001", "T-0001").agent is None
    ThreadSpec("0001", "main", "cf/T-0001", "T-0001")
    for title in ("00011 x", "discuss 0001", "cf/T-0001 discuss"):
        with pytest.raises(ThreadTitleError, match="task number"):
            ThreadSpec(title, "main", "cf/T-0001", "T-0001")


def test_title_first_word_is_the_first_word() -> None:
    assert title_first_word("cf/x rest of title") == "cf/x"


def test_session_title_names_the_stage_and_the_work() -> None:
    title = session_title("T-0009", "ai_review", "two  words")

    assert title == "0009 ai_review session · two words"


def test_session_title_is_clipped_to_the_title_limit() -> None:
    assert len(session_title("T-0009", "ai_review", "word " * 50)) == TITLE_LIMIT


def test_agent_choice_is_frozen() -> None:
    choice = AgentChoice("claudeAgent", "claude-sonnet-5-5")

    with pytest.raises(FrozenInstanceError):
        choice.model = "other"  # type: ignore[misc]


def test_result_types_build_and_validate() -> None:
    assert ThreadStart(thread_id="mcp:1", run_id=None).run_id is None
    assert SendReceipt(run_id="run:1").run_id == "run:1"
    with pytest.raises(ValidationError):
        PrRef(url="")
    assert Conflict(files=("a.txt",)).files == ("a.txt",)
    assert Clean() == Clean()
    with pytest.raises(FrozenInstanceError):
        Conflict(files=()).files = ("x",)  # type: ignore[misc]


def test_t3_config_holds_provider_and_model_together() -> None:
    config = T3Config.model_validate({"provider": "claudeAgent", "model": "m"})

    assert (config.provider, config.model) == ("claudeAgent", "m")
    for bad in (
        {"project_id": "p", "provider": "claudeAgent", "model": "m"},
        {"provider": "claudeAgent"},
    ):
        with pytest.raises(ValidationError):
            T3Config.model_validate(bad)


def test_factory_config_t3_block_is_optional() -> None:
    assert FactoryConfig.model_validate({"target": {"repo_url": REPO_URL}}).t3 is None


def test_alerts_config_takes_a_destination_and_an_attempt_bound_and_nothing_else() -> None:
    config = AlertsConfig.model_validate({"destination": "-1001234"})
    assert config.destination == "-1001234"
    assert config.max_send_attempts == 5
    assert (
        AlertsConfig.model_validate({"destination": "x", "max_send_attempts": 2}).max_send_attempts
        == 2
    )
    for bad in (
        {"telegram_chat_id": "-1001234"},
        {"destination": "x", "bot_token": "y"},
        {"destination": ""},
        {"destination": "x", "max_send_attempts": 0},
    ):
        with pytest.raises(ValidationError):
            AlertsConfig.model_validate(bad)


def test_run_lease_defaults_describe_a_lease_that_was_not_sent_yet() -> None:
    lease = RunLease(id="x:1", run_dir="01-discuss")

    assert lease.sent_at is None
    assert lease.heartbeat_at is None
    assert lease.baseline_run_id is None
    assert lease.agent_run_id is None
    assert lease.nudged is False
    assert lease.rounds == 0


@pytest.mark.parametrize("run_dir", ["discuss", "1-discuss", "01-Discuss", "01-", "../01-discuss"])
def test_run_lease_rejects_a_malformed_run_dir(run_dir: str) -> None:
    with pytest.raises(ValidationError):
        RunLease(id="x:1", run_dir=run_dir)


def test_run_lease_rejects_negative_rounds() -> None:
    with pytest.raises(ValidationError):
        RunLease(id="x:1", run_dir="01-discuss", rounds=-1)


def test_run_facts_start_empty() -> None:
    assert RunFacts().model_dump() == {
        "thread_id": None,
        "branch": None,
        "worktree": None,
        "base_sha": None,
        "pr_url": None,
        "pr_state": None,
    }


def test_task_backoff_end_defaults_to_none_and_must_be_timezone_aware() -> None:
    assert Task.model_validate(valid_task_data()).not_before is None

    aware = Task.model_validate(task_data_with(not_before="2026-11-06T10:01:00Z"))
    assert aware.not_before == datetime(2026, 11, 6, 10, 1, tzinfo=UTC)

    with pytest.raises(ValidationError):
        Task.model_validate(task_data_with(not_before="2026-11-06T10:01:00"))


PRICE_DATA = {"input": 3, "output": 15, "cache_write": 3.75, "cache_read": 0.3}


def test_config_prices_default_to_empty() -> None:
    assert FactoryConfig.model_validate(config_data_with()).prices == {}


def test_config_accepts_a_price_table_keyed_by_model_id() -> None:
    config = FactoryConfig.model_validate(
        config_data_with(prices={"claude-sonnet-5-5": PRICE_DATA})
    )

    assert config.prices == {
        "claude-sonnet-5-5": ModelPrice(input=3, output=15, cache_write=3.75, cache_read=0.3)
    }


@pytest.mark.parametrize(
    "price",
    [
        pytest.param({**PRICE_DATA, "input": -1}, id="negative price"),
        pytest.param({**PRICE_DATA, "bogus": 1}, id="unknown price key"),
        pytest.param({"input": 3, "output": 15, "cache_write": 3.75}, id="missing price class"),
    ],
)
def test_config_rejects_a_malformed_price(price: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        FactoryConfig.model_validate(config_data_with(prices={"m": price}))


def token_usage_data(**changes: object) -> dict[str, object]:
    return {
        "message_id": "msg-1",
        "model": "m",
        "at": "2026-11-09T10:00:00Z",
        "input_tokens": 1,
        "output_tokens": 2,
        "cache_write_tokens": 3,
        "cache_read_tokens": 4,
        **changes,
    }


def test_token_usage_builds_from_valid_data() -> None:
    usage = TokenUsage.model_validate(token_usage_data())

    assert (usage.input_tokens, usage.cache_read_tokens) == (1, 4)
    assert usage.at == datetime(2026, 11, 9, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"input_tokens": -1}, id="negative input"),
        pytest.param({"output_tokens": -1}, id="negative output"),
        pytest.param({"cache_write_tokens": -1}, id="negative cache write"),
        pytest.param({"cache_read_tokens": -1}, id="negative cache read"),
        pytest.param({"at": "2026-11-09T10:00:00"}, id="naive timestamp"),
    ],
)
def test_token_usage_rejects_bad_input(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        TokenUsage.model_validate(token_usage_data(**changes))


def test_field_spec_accepts_numeric_bounds() -> None:
    spec = FieldSpec.model_validate({"type": "float", "minimum": 0, "maximum": 1.5})

    assert (spec.minimum, spec.maximum) == (0.0, 1.5)
    assert spec.type is FieldType.FLOAT


def test_field_spec_bounds_default_to_none() -> None:
    spec = FieldSpec(type=FieldType.INT)

    assert (spec.minimum, spec.maximum) == (None, None)


def test_field_spec_rejects_an_unknown_key() -> None:
    with pytest.raises(ValidationError, match="min"):
        FieldSpec.model_validate({"type": "int", "min": 0})


def test_stage_spec_verifier_flag_defaults_off_and_can_be_set() -> None:
    plain = StageSpec(name="v", kind=StageKind.AGENT, prompt="v.md")
    flagged = StageSpec(name="v", kind=StageKind.AGENT, prompt="v.md", verifier=True)

    assert plain.verifier is False
    assert flagged.verifier is True


def test_run_lease_with_a_session_survives_yaml_round_trip() -> None:
    session = RunSession(thread_id="t", branch="cf/T-0001-x-05-ai_review")
    task = make_task(
        Status.RUNNING,
        run=RunLease(id="a:1", run_dir="05-ai_review", session=session),
    )

    text = yaml.safe_dump(task.model_dump(mode="json"), sort_keys=False)

    assert Task.model_validate(yaml.safe_load(text)) == task


def test_run_lease_without_a_session_still_validates() -> None:
    lease = RunLease.model_validate({"id": "a:1", "run_dir": "05-ai_review"})

    assert lease.session is None


def test_run_session_worktree_is_optional_and_rejects_unknown_keys() -> None:
    assert RunSession(thread_id="t", branch="b").worktree is None
    with pytest.raises(ValidationError):
        RunSession.model_validate({"thread_id": "t", "branch": "b", "bogus": 1})


def watchdog_config_of(watchdog: dict[str, object] | None = None) -> FactoryConfig:
    data: dict[str, object] = {"target": {"repo_url": REPO_URL}}
    if watchdog is not None:
        data["watchdog"] = watchdog
    return FactoryConfig.model_validate(data)


def test_config_without_a_watchdog_block_gets_the_l19_defaults() -> None:
    watchdog = watchdog_config_of().watchdog
    checks = watchdog.checks

    assert watchdog.check_every_minutes == 5
    assert (checks.tick_silent.threshold_minutes, checks.tick_silent.action) == (
        15,
        WatchdogAction.ALERT,
    )
    assert checks.run_stalled.action is WatchdogAction.RUN_TICK
    assert (checks.stuck_in_state.threshold_minutes, checks.stuck_in_state.action) == (
        240,
        WatchdogAction.ALERT,
    )
    for alert_only in (
        checks.retry_loop,
        checks.thread_missing,
        checks.wip_over_cap,
        checks.budget_breach,
        checks.t3_unreachable,
        checks.usage_limit_pause,
    ):
        assert alert_only.action is WatchdogAction.ALERT
    assert (checks.disk_low.min_free_mb, checks.disk_low.action) == (1024, WatchdogAction.ALERT)
    assert (checks.runner_stale.threshold_minutes, checks.runner_stale.action) == (
        120,
        WatchdogAction.ALERT,
    )


def test_a_partial_check_override_keeps_the_other_defaults() -> None:
    watchdog = watchdog_config_of({"checks": {"tick_silent": {"threshold_minutes": 30}}})

    assert watchdog.watchdog.checks.tick_silent.threshold_minutes == 30
    assert watchdog.watchdog.checks.tick_silent.action is WatchdogAction.ALERT
    assert watchdog.watchdog.checks.stuck_in_state.threshold_minutes == 240


def test_run_stalled_has_no_threshold_key() -> None:
    with pytest.raises(ValidationError):
        watchdog_config_of({"checks": {"run_stalled": {"threshold_minutes": 15}}})


def test_watchdog_actions_are_a_closed_set_without_retry_task() -> None:
    assert {action.value for action in WatchdogAction} == {"alert", "run_tick"}
    with pytest.raises(ValidationError):
        watchdog_config_of({"checks": {"tick_silent": {"action": "retry_task"}}})


def test_config_without_a_tick_block_gets_the_defaults() -> None:
    tick = watchdog_config_of().tick

    assert (tick.every_minutes, tick.timeout_minutes) == (2, 30)


def test_a_tick_block_overrides_one_key_and_keeps_the_other_default() -> None:
    data = {"target": {"repo_url": "git@github.com:o/r.git"}, "tick": {"timeout_minutes": 45}}

    tick = FactoryConfig.model_validate(data).tick

    assert (tick.every_minutes, tick.timeout_minutes) == (2, 45)


@pytest.mark.parametrize("key", ["every_minutes", "timeout_minutes"])
def test_a_tick_block_rejects_a_zero_minute_value(key: str) -> None:
    data = {"target": {"repo_url": "git@github.com:o/r.git"}, "tick": {key: 0}}

    with pytest.raises(ValidationError):
        FactoryConfig.model_validate(data)


def test_an_enabled_debt_feeder_gets_the_backlog_glob_severity_preference_and_labels() -> None:
    data = {"target": {"repo_url": "git@github.com:o/r.git"}, "debt_feeder": {"enabled": True}}

    feeder = FactoryConfig.model_validate(data).debt_feeder

    assert feeder is not None
    assert (
        feeder.source_glob,
        feeder.prefer,
        feeder.severity_label,
        feeder.effort_label,
        feeder.date_label,
    ) == ("docs/tech_debt/active/**/*.md", DebtPreference.SEVERITY, "Severity:", "Effort:", "Date:")


@pytest.mark.parametrize("key", ["severity_label", "effort_label", "date_label"])
def test_a_debt_feeder_label_cannot_be_empty(key: str) -> None:
    data = {
        "target": {"repo_url": "git@github.com:o/r.git"},
        "debt_feeder": {"enabled": True, key: ""},
    }

    with pytest.raises(ValidationError):
        FactoryConfig.model_validate(data)


def test_a_task_file_without_a_source_key_loads_with_no_source() -> None:
    raw = make_task().model_dump(mode="json")
    del raw["source"]

    assert Task.model_validate(raw).source is None


def test_journal_line_written_before_diff_and_models_existed_still_loads() -> None:
    entry = JournalEntry.model_validate_json(journal_line())

    assert (entry.diff, entry.models) == (None, [])


def test_journal_entry_round_trips_a_diff_and_models() -> None:
    entry = JournalEntry.model_validate_json(
        journal_line(diff={"files": 2, "added": 10, "removed": 3}, models=["m1", "m2"])
    )

    assert entry.diff == DiffStat(files=2, added=10, removed=3)
    assert JournalEntry.model_validate_json(entry.model_dump_json()) == entry


@pytest.mark.parametrize("field", ["files", "added", "removed"])
def test_diff_stat_refuses_a_negative_count(field: str) -> None:
    counts = {"files": 1, "added": 1, "removed": 1, field: -1}

    with pytest.raises(ValidationError):
        DiffStat.model_validate(counts)


def test_config_without_a_stats_block_flags_a_failure_seen_in_three_tasks() -> None:
    assert watchdog_config_of().stats.flag_after == 3


def test_a_stats_block_sets_the_flag_threshold() -> None:
    data = {"target": {"repo_url": "git@github.com:o/r.git"}, "stats": {"flag_after": 5}}

    assert FactoryConfig.model_validate(data).stats.flag_after == 5


@pytest.mark.parametrize(
    "stats",
    [
        pytest.param({"flag_after": 0}, id="zero"),
        pytest.param({"flag_after": -1}, id="negative"),
        pytest.param({"flag_after": "often"}, id="not an integer"),
        pytest.param({"flag_after": 2.5}, id="fraction"),
        pytest.param({"flag_before": 3}, id="unknown key"),
    ],
)
def test_a_stats_block_rejects_a_bad_threshold(stats: dict[str, object]) -> None:
    data = {"target": {"repo_url": "git@github.com:o/r.git"}, "stats": stats}

    with pytest.raises(ValidationError):
        FactoryConfig.model_validate(data)


def target_with(base_owned_paths: list[str]) -> FactoryConfig:
    return FactoryConfig.model_validate(
        {"target": {"repo_url": REPO_URL, "base_owned_paths": base_owned_paths}}
    )


def test_base_owned_paths_default_to_none() -> None:
    config = FactoryConfig.model_validate({"target": {"repo_url": REPO_URL}})

    assert config.target.base_owned_paths == []


def test_base_owned_paths_accept_a_repo_relative_path() -> None:
    config = target_with([".planning/STATE.md"])

    assert config.target.base_owned_paths == [".planning/STATE.md"]


@pytest.mark.parametrize("path", ["", "/etc/passwd", "../outside.md", "a/../../b", "-p"])
def test_base_owned_paths_reject_a_path_outside_the_repo(path: str) -> None:
    with pytest.raises(ValidationError, match="repo-relative"):
        target_with([path])


@pytest.mark.parametrize(("cost", "expected"), [(15.0, True), (15.5, True), (14.999999, False)])
def test_budget_config_task_is_over_at_the_limit_not_below_it(cost: float, expected: bool) -> None:
    assert BudgetConfig(per_task=15.0).is_task_over(cost) is expected


def test_budget_config_task_is_never_over_without_a_cap() -> None:
    assert BudgetConfig().is_task_over(1e9) is False


@pytest.mark.parametrize(("spend", "expected"), [(100.0, True), (100.5, True), (99.99, False)])
def test_budget_config_day_is_over_at_the_limit_not_below_it(spend: float, expected: bool) -> None:
    assert BudgetConfig(per_day=100.0).is_day_over(spend) is expected


def test_budget_config_day_is_never_over_without_a_cap() -> None:
    assert BudgetConfig().is_day_over(1e9) is False


IMPLEMENTER = {"provider": "claudeAgent", "model": "impl"}
OTHER = {"provider": "codex", "model": "checker"}


def test_manager_requires_yolo() -> None:
    with pytest.raises(ValidationError, match="yolo"):
        FactoryConfig.model_validate(config_data_with(manager={**OTHER}))


def test_manager_needs_an_explicit_model_or_a_verifier() -> None:
    with pytest.raises(ValidationError, match="verifier"):
        FactoryConfig.model_validate(config_data_with(yolo=True, manager={}))


def test_manager_model_must_differ_from_the_implementer() -> None:
    with pytest.raises(ValidationError, match="differ"):
        FactoryConfig.model_validate(
            config_data_with(yolo=True, t3=IMPLEMENTER, manager={**IMPLEMENTER})
        )


def test_manager_defaults_to_the_verifier_pair() -> None:
    config = FactoryConfig.model_validate(
        config_data_with(yolo=True, t3=IMPLEMENTER, verifier=OTHER, manager={})
    )

    assert config.manager_agent == AgentChoice(provider="codex", model="checker")


def test_manager_explicit_pair_wins_over_the_verifier() -> None:
    config = FactoryConfig.model_validate(
        config_data_with(
            yolo=True,
            t3=IMPLEMENTER,
            verifier=OTHER,
            manager={"provider": "claudeAgent", "model": "boss"},
        )
    )

    assert config.manager_agent == AgentChoice(provider="claudeAgent", model="boss")


def test_manager_agent_is_none_without_a_manager() -> None:
    assert FactoryConfig.model_validate(config_data_with()).manager_agent is None


def test_manager_mode_defaults_to_shadow() -> None:
    config = FactoryConfig.model_validate(config_data_with(yolo=True, manager={**OTHER}))

    assert config.manager is not None
    assert config.manager.mode is ManagerMode.SHADOW
    assert (config.manager.every_minutes, config.manager.timeout_minutes) == (2, 20)
