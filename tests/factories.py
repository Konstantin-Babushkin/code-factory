from datetime import UTC, datetime

from code_factory.models import (
    FactoryConfig,
    Gate,
    RunLease,
    Stage,
    TargetConfig,
    Task,
    TaskKind,
    TaskState,
)

FIXED_NOW = datetime(2026, 11, 6, 10, 0, tzinfo=UTC)


def make_task(
    state: TaskState = TaskState.QUEUED,
    *,
    task_id: str = "T-0001",
    slug: str = "sample-task",
    title: str = "Sample task",
    kind: TaskKind = TaskKind.FEATURE,
    priority: int = 2,
    gate: Gate = Gate.HUMAN,
    created_at: datetime = FIXED_NOW,
    resume_state: TaskState | None = None,
    attempt: int = 0,
    stage_attempts: dict[Stage, int] | None = None,
    run: RunLease | None = None,
    last_error: str | None = None,
) -> Task:
    return Task(
        id=task_id,
        slug=slug,
        title=title,
        kind=kind,
        priority=priority,
        gate=gate,
        state=state,
        created_at=created_at,
        base_ref="main",
        resume_state=resume_state,
        attempt=attempt,
        stage_attempts=stage_attempts or {},
        run=run,
        last_error=last_error,
    )


def make_config(
    *,
    max_running: int = 3,
    wip_review_cap: int = 5,
    stage_caps: dict[Stage, int] | None = None,
    max_attempts_per_stage: int = 3,
    gate_default: Gate = Gate.HUMAN,
) -> FactoryConfig:
    return FactoryConfig(
        target=TargetConfig(repo_url="git@github.com:o/r.git"),
        max_running=max_running,
        wip_review_cap=wip_review_cap,
        stage_caps=stage_caps or {},
        max_attempts_per_stage=max_attempts_per_stage,
        gate_default=gate_default,
    )
