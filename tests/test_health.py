from datetime import UTC, datetime, timedelta, timezone

import pytest
from factories import FIXED_NOW, make_task

from code_factory import lifecycle
from code_factory.health import (
    BackoffFailureCountError,
    HealthVerdict,
    RunHealth,
    UnpricedModelError,
    backoff_end,
    backoff_seconds,
    day_start,
    extended_pause,
    is_over_day_budget,
    is_over_task_budget,
    pause_until,
    run_cost_usd,
    run_health,
)
from code_factory.models import (
    BackoffConfig,
    FactoryConfig,
    ModelPrice,
    RunLease,
    TokenUsage,
    UsageLimitHit,
    UsagePause,
)
from code_factory.pipeline import default_pipeline
from code_factory.status import Status

SENT = FIXED_NOW
BACKOFF = BackoffConfig(base_seconds=60, max_seconds=1800)
PRICE = ModelPrice(input=3, output=15, cache_write=3.75, cache_read=0.3)


def config_with(**changes: object) -> FactoryConfig:
    return FactoryConfig.model_validate(
        {"target": {"repo_url": "git@github.com:o/r.git"}, **changes}
    )


def lease(*, sent_at: datetime | None = SENT, heartbeat_at: datetime | None = None) -> RunLease:
    return RunLease(
        id="implement:1", run_dir="01-implement", sent_at=sent_at, heartbeat_at=heartbeat_at
    )


def usage(model: str = "m", *, input_tokens: int = 0, output_tokens: int = 0) -> TokenUsage:
    return TokenUsage(
        message_id="msg",
        model=model,
        at=FIXED_NOW,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_write_tokens=0,
        cache_read_tokens=0,
    )


def minutes(count: int, seconds: int = 0) -> timedelta:
    return timedelta(minutes=count, seconds=seconds)


@pytest.mark.parametrize(
    ("heartbeat_age", "expected"),
    [
        pytest.param(minutes(14, 59), RunHealth.HEALTHY, id="one second under the stall limit"),
        pytest.param(minutes(15), RunHealth.HEALTHY, id="exactly the stall limit is healthy"),
        pytest.param(minutes(15, 1), RunHealth.STALLED, id="one second over the stall limit"),
    ],
)
def test_stall_flips_only_when_the_heartbeat_is_strictly_older_than_the_limit(
    heartbeat_age: timedelta, expected: RunHealth
) -> None:
    config = config_with(stall_timeout_minutes=15)
    run = lease(sent_at=SENT - minutes(60), heartbeat_at=SENT)

    verdict = run_health(run, "implement", config, SENT + heartbeat_age)

    assert verdict.health is expected
    assert verdict.threshold_minutes == 15


def test_a_healthy_verdict_reports_the_observed_and_threshold_minutes() -> None:
    config = config_with(stall_timeout_minutes=15)
    run = lease(heartbeat_at=SENT)

    verdict = run_health(run, "implement", config, SENT + minutes(15))

    assert verdict == HealthVerdict(RunHealth.HEALTHY, 15, 15)


def test_a_stalled_verdict_reports_the_observed_and_threshold_minutes() -> None:
    config = config_with(stall_timeout_minutes=15)
    run = lease(heartbeat_at=SENT)

    verdict = run_health(run, "implement", config, SENT + minutes(15, 1))

    assert verdict == HealthVerdict(RunHealth.STALLED, 15, 15)


def test_without_a_heartbeat_the_stall_is_measured_from_the_send_time() -> None:
    config = config_with(stall_timeout_minutes=15)

    assert run_health(lease(), "implement", config, SENT + minutes(15)).health is RunHealth.HEALTHY
    assert (
        run_health(lease(), "implement", config, SENT + minutes(15, 1)).health is RunHealth.STALLED
    )


def test_a_lease_that_was_not_sent_yet_is_healthy() -> None:
    config = config_with(stall_timeout_minutes=15, stage_timeout_minutes={"implement": 1})

    verdict = run_health(lease(sent_at=None), "implement", config, SENT + minutes(600))

    assert verdict == HealthVerdict(RunHealth.HEALTHY, 0, None)


@pytest.mark.parametrize(
    ("age", "expected"),
    [
        pytest.param(minutes(90), RunHealth.HEALTHY, id="exactly the stage limit is healthy"),
        pytest.param(minutes(90, 1), RunHealth.TIMED_OUT, id="one second over the stage limit"),
    ],
)
def test_timeout_wins_over_a_fresh_heartbeat_once_strictly_past_the_stage_limit(
    age: timedelta, expected: RunHealth
) -> None:
    config = config_with(stall_timeout_minutes=15, stage_timeout_minutes={"implement": 90})
    now = SENT + age
    run = lease(heartbeat_at=now)

    verdict = run_health(run, "implement", config, now)

    assert verdict.health is expected


def test_a_timed_out_verdict_reports_minutes_since_the_send_and_the_stage_limit() -> None:
    config = config_with(stage_timeout_minutes={"implement": 90})
    run = lease(heartbeat_at=SENT + minutes(100))

    verdict = run_health(run, "implement", config, SENT + minutes(100))

    assert verdict == HealthVerdict(RunHealth.TIMED_OUT, 100, 90)


def test_a_stage_without_a_timeout_entry_never_times_out() -> None:
    config = config_with(stall_timeout_minutes=100000, stage_timeout_minutes={"implement": 90})
    run = lease(heartbeat_at=SENT + minutes(1000))

    verdict = run_health(run, "run_checks", config, SENT + minutes(1000))

    assert verdict.health is RunHealth.HEALTHY


def test_a_heartbeat_newer_than_now_reads_as_zero_minutes() -> None:
    config = config_with(stall_timeout_minutes=15)

    verdict = run_health(lease(heartbeat_at=SENT + minutes(5)), "implement", config, SENT)

    assert verdict == HealthVerdict(RunHealth.HEALTHY, 0, 15)


@pytest.mark.parametrize(
    ("failures", "expected"),
    [(1, 60), (2, 120), (3, 240), (5, 960), (6, 1800), (20, 1800)],
)
def test_backoff_doubles_from_the_base_and_stops_at_the_max(failures: int, expected: int) -> None:
    assert backoff_seconds(BACKOFF, failures) == expected


def test_backoff_survives_a_huge_failure_count_without_float_or_overflow() -> None:
    assert backoff_seconds(BACKOFF, 5000) == 1800


@pytest.mark.parametrize("failures", [0, -1])
def test_backoff_needs_at_least_one_failure(failures: int) -> None:
    with pytest.raises(BackoffFailureCountError):
        backoff_seconds(BACKOFF, failures)


def test_backoff_end_is_now_plus_the_backoff_seconds() -> None:
    assert backoff_end(BACKOFF, 2, FIXED_NOW) == FIXED_NOW + timedelta(seconds=120)


def test_two_failed_runs_back_off_60_then_120_seconds_and_the_third_ends_failed() -> None:
    pipeline = default_pipeline()
    task = make_task(Status.QUEUED, stage="implement")
    seen_backoffs: list[int] = []

    for _ in range(3):
        task = lifecycle.transition(
            task,
            lifecycle.Dispatch(RunLease(id=lifecycle.next_run_id(task), run_dir="01-x")),
            pipeline,
        )
        assert task.run is not None
        failures = task.stage_attempts.get("implement", 0) + 1
        end = backoff_end(BACKOFF, failures, FIXED_NOW)
        task = lifecycle.transition(
            task, lifecycle.RunFailed(task.run.id, f"crash {failures}", 3, not_before=end), pipeline
        )
        if task.status is Status.QUEUED:
            assert task.not_before is not None
            seen_backoffs.append(int((task.not_before - FIXED_NOW).total_seconds()))

    assert seen_backoffs == [60, 120]
    assert (task.status, task.last_error, task.not_before) == (Status.FAILED, "crash 3", None)


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        pytest.param(
            datetime(2026, 11, 9, 23, 59, tzinfo=UTC),
            datetime(2026, 11, 9, tzinfo=UTC),
            id="late evening UTC",
        ),
        pytest.param(
            datetime(2026, 11, 9, 0, 0, tzinfo=UTC),
            datetime(2026, 11, 9, tzinfo=UTC),
            id="exactly midnight UTC",
        ),
        pytest.param(
            datetime(2026, 11, 10, 1, 30, tzinfo=timezone(timedelta(hours=3))),
            datetime(2026, 11, 9, tzinfo=UTC),
            id="non-UTC time is converted before cutting",
        ),
    ],
)
def test_day_start_is_utc_midnight(now: datetime, expected: datetime) -> None:
    assert day_start(now) == expected


def test_a_million_input_tokens_and_a_hundred_thousand_output_tokens_cost_4_dollars_50() -> None:
    usages = [usage(input_tokens=1_000_000, output_tokens=100_000)]

    assert run_cost_usd(usages, {"m": PRICE}) == 4.5


def test_every_token_class_is_priced_on_its_own_rate() -> None:
    mixed = TokenUsage(
        message_id="msg",
        model="m",
        at=FIXED_NOW,
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        cache_write_tokens=1_000_000,
        cache_read_tokens=1_000_000,
    )

    assert run_cost_usd([mixed], {"m": PRICE}) == 22.05


def test_tiny_costs_are_summed_and_rounded_to_six_decimals() -> None:
    usages = [usage(output_tokens=1), usage(output_tokens=1)]

    assert run_cost_usd(usages, {"m": PRICE}) == 0.00003


def test_no_usage_costs_nothing() -> None:
    assert run_cost_usd([], {}) == 0.0


def test_an_unpriced_model_is_refused_naming_it() -> None:
    with pytest.raises(UnpricedModelError) as raised:
        run_cost_usd([usage("x", output_tokens=1)], {"m": PRICE})

    assert raised.value.models == ("x",)
    assert str(raised.value) == "no price in factory.yaml prices for model(s): x"


def test_every_unpriced_model_is_listed_once_in_sorted_order() -> None:
    usages = [usage("z"), usage("a"), usage("z"), usage("m")]

    with pytest.raises(UnpricedModelError) as raised:
        run_cost_usd(usages, {"m": PRICE})

    assert raised.value.models == ("a", "z")


@pytest.mark.parametrize(
    ("cost", "expected"),
    [(14.999999, False), (15.0, True), (15.000001, True)],
)
def test_task_budget_is_over_at_the_limit_not_below_it(cost: float, expected: bool) -> None:
    assert is_over_task_budget(cost, config_with(budget_usd={"per_task": 15})) is expected


def test_task_budget_is_never_over_when_no_task_cap_is_set() -> None:
    assert is_over_task_budget(1_000_000.0, config_with()) is False


@pytest.mark.parametrize(("spend", "expected"), [(99.99, False), (100.0, True), (100.01, True)])
def test_day_budget_is_over_at_the_limit_not_below_it(spend: float, expected: bool) -> None:
    assert is_over_day_budget(spend, config_with(budget_usd={"per_day": 100})) is expected


def test_day_budget_is_never_over_when_no_daily_cap_is_set() -> None:
    assert is_over_day_budget(1_000_000.0, config_with()) is False


HIT_AT = FIXED_NOW
PAUSE_MINUTES = 60


def pause_ending(
    until: datetime, task_id: str = "T-0009", run_id: str = "implement:9"
) -> UsagePause:
    return UsagePause(
        until=until, hit_at=until - timedelta(minutes=60), task_id=task_id, run_id=run_id
    )


@pytest.mark.parametrize(
    ("existing", "expected_until", "expected_task"),
    [
        pytest.param(None, HIT_AT + timedelta(minutes=60), "T-0001", id="no pause yet"),
        pytest.param(
            pause_ending(HIT_AT + timedelta(minutes=120)),
            HIT_AT + timedelta(minutes=120),
            "T-0009",
            id="later existing pause is kept",
        ),
        pytest.param(
            pause_ending(HIT_AT + timedelta(minutes=60)),
            HIT_AT + timedelta(minutes=60),
            "T-0009",
            id="equal existing pause is kept",
        ),
        pytest.param(
            pause_ending(HIT_AT + timedelta(minutes=30)),
            HIT_AT + timedelta(minutes=60),
            "T-0001",
            id="earlier existing pause is extended",
        ),
    ],
)
def test_usage_limit_pause_extends_never_shrinks(
    existing: UsagePause | None, expected_until: datetime, expected_task: str
) -> None:
    pause = extended_pause(existing, UsageLimitHit(at=HIT_AT), "T-0001", "implement:1", 60)

    assert (pause.until, pause.task_id) == (expected_until, expected_task)
    if existing is None or existing.until < expected_until:
        assert (pause.hit_at, pause.run_id) == (HIT_AT, "implement:1")
    else:
        assert pause is existing


def test_pause_until_is_active_strictly_before_the_end() -> None:
    pause = pause_ending(FIXED_NOW)

    assert pause_until(pause, FIXED_NOW - timedelta(seconds=1)) == FIXED_NOW
    assert pause_until(pause, FIXED_NOW) is None
    assert pause_until(pause, FIXED_NOW + timedelta(seconds=1)) is None


def test_pause_until_without_a_pause_is_none() -> None:
    assert pause_until(None, FIXED_NOW) is None
