from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from code_factory.models import (
    BackoffConfig,
    FactoryConfig,
    ModelPrice,
    RunLease,
    TokenUsage,
    UsageLimitHit,
    UsagePause,
)

TOKENS_PER_PRICE_UNIT = 1_000_000
COST_DECIMALS = 6


class RunHealth(StrEnum):
    HEALTHY = "healthy"
    STALLED = "stalled"
    TIMED_OUT = "timed_out"


@dataclass(frozen=True)
class HealthVerdict:
    health: RunHealth
    observed_minutes: int
    threshold_minutes: int | None


class BackoffFailureCountError(ValueError):
    def __init__(self, failures: int) -> None:
        super().__init__(f"backoff needs at least one failure, got {failures}")
        self.failures = failures


class UnpricedModelError(ValueError):
    def __init__(self, models: tuple[str, ...]) -> None:
        super().__init__(f"no price in factory.yaml prices for model(s): {', '.join(models)}")
        self.models = models


def whole_minutes(age: timedelta) -> int:
    return max(0, int(age.total_seconds() // 60))


def run_health(run: RunLease, stage: str, config: FactoryConfig, now: datetime) -> HealthVerdict:
    if run.sent_at is None:
        return HealthVerdict(RunHealth.HEALTHY, 0, None)
    since_sent = now - run.sent_at
    stage_limit = config.stage_timeout_minutes.get(stage)
    if stage_limit is not None and since_sent > timedelta(minutes=stage_limit):
        return HealthVerdict(RunHealth.TIMED_OUT, whole_minutes(since_sent), stage_limit)
    silence = now - (run.heartbeat_at or run.sent_at)
    stall_limit = config.stall_timeout_minutes
    is_stalled = silence > timedelta(minutes=stall_limit)
    health = RunHealth.STALLED if is_stalled else RunHealth.HEALTHY
    return HealthVerdict(health, whole_minutes(silence), stall_limit)


def backoff_seconds(backoff: BackoffConfig, failures: int) -> int:
    if failures < 1:
        raise BackoffFailureCountError(failures)
    return min(backoff.max_seconds, backoff.base_seconds * (1 << (failures - 1)))


def backoff_end(backoff: BackoffConfig, failures: int, now: datetime) -> datetime:
    return now + timedelta(seconds=backoff_seconds(backoff, failures))


def day_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def _usage_cost_usd(usage: TokenUsage, price: ModelPrice) -> float:
    token_cost = (
        usage.input_tokens * price.input
        + usage.output_tokens * price.output
        + usage.cache_write_tokens * price.cache_write
        + usage.cache_read_tokens * price.cache_read
    )
    return token_cost / TOKENS_PER_PRICE_UNIT


def run_cost_usd(usages: Sequence[TokenUsage], prices: Mapping[str, ModelPrice]) -> float:
    unpriced = sorted({usage.model for usage in usages if usage.model not in prices})
    if unpriced:
        raise UnpricedModelError(tuple(unpriced))
    return round(sum(_usage_cost_usd(u, prices[u.model]) for u in usages), COST_DECIMALS)


def is_over_task_budget(cost_usd: float, config: FactoryConfig) -> bool:
    return config.budget_usd.is_task_over(cost_usd)


def is_over_day_budget(spend_usd: float, config: FactoryConfig) -> bool:
    return config.budget_usd.is_day_over(spend_usd)


def extended_pause(
    existing: UsagePause | None, hit: UsageLimitHit, task_id: str, run_id: str, minutes: int
) -> UsagePause:
    until = hit.at + timedelta(minutes=minutes)
    if existing is not None and existing.until >= until:
        return existing
    return UsagePause(until=until, hit_at=hit.at, task_id=task_id, run_id=run_id)


def pause_until(pause: UsagePause | None, now: datetime) -> datetime | None:
    if pause is not None and now < pause.until:
        return pause.until
    return None
