from enum import StrEnum
from pathlib import Path
from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, PositiveInt, model_validator


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TaskState(StrEnum):
    QUEUED = "queued"
    ALIGNING = "aligning"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    IMPLEMENTING = "implementing"
    VERIFYING = "verifying"
    REBASING = "rebasing"
    AWAITING_REVIEW = "awaiting_review"
    BLOCKED = "blocked"
    FAILED = "failed"
    HELD = "held"
    DONE = "done"
    CANCELLED = "cancelled"


class TaskKind(StrEnum):
    FEATURE = "feature"
    DEBT = "debt"


class Gate(StrEnum):
    HUMAN = "human"
    AUTO = "auto"


class Stage(StrEnum):
    ALIGN = "align"
    IMPLEMENT = "implement"
    VERIFY = "verify"


class RunLease(FrozenModel):
    id: str
    sent_at: AwareDatetime
    heartbeat_at: AwareDatetime | None = None


INVALID_RESUME_TARGETS = frozenset(
    {TaskState.HELD, TaskState.BLOCKED, TaskState.DONE, TaskState.CANCELLED}
)
PARKED_STATES = frozenset({TaskState.HELD, TaskState.BLOCKED})


class ResumeStateError(ValueError):
    def __init__(self, state: TaskState, resume_state: TaskState | None) -> None:
        super().__init__(f"invalid resume_state {resume_state} for state {state} (D-04)")


class Task(FrozenModel):
    id: str = Field(pattern=r"^T-\d{4,}$")
    slug: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=40)
    title: str = Field(min_length=1)
    kind: TaskKind
    priority: int = Field(ge=1)
    gate: Gate
    state: TaskState
    created_at: AwareDatetime
    base_ref: str
    resume_state: TaskState | None = None
    attempt: int = Field(default=0, ge=0)
    stage_attempts: dict[Stage, int] = Field(default_factory=dict)
    branch: str | None = None
    worktree: Path | None = None
    base_sha: str | None = None
    verified_base_sha: str | None = None
    thread_id: str | None = None
    pr_url: str | None = None
    run: RunLease | None = None
    last_error: str | None = None
    cost_usd: float = Field(default=0.0, ge=0)

    @model_validator(mode="after")
    def check_resume_state(self) -> Self:
        is_parked = self.state in PARKED_STATES
        has_resume_state = self.resume_state is not None
        if is_parked != has_resume_state or self.resume_state in INVALID_RESUME_TARGETS:
            raise ResumeStateError(self.state, self.resume_state)
        return self


class TargetConfig(FrozenModel):
    repo_url: str = Field(min_length=1)
    checkout: Path | None = None
    base_ref: str = "main"
    verify_command: str = "make verify"


class T3Config(FrozenModel):
    project_id: str
    provider: str
    model: str


class VerifierConfig(FrozenModel):
    provider: str
    model: str


class BackoffConfig(FrozenModel):
    base_seconds: int = 60
    max_seconds: int = 1800


class BudgetConfig(FrozenModel):
    per_task: float = 15.0
    per_day: float = 100.0


class DebtFeederConfig(FrozenModel):
    enabled: bool
    source_glob: str
    gate: Gate


class AlertsConfig(FrozenModel):
    telegram_chat_id: str


def default_stage_timeouts() -> dict[Stage, int]:
    return {Stage.ALIGN: 20, Stage.IMPLEMENT: 90, Stage.VERIFY: 30}


class FactoryConfig(FrozenModel):
    target: TargetConfig
    t3: T3Config | None = None
    verifier: VerifierConfig | None = None
    debt_feeder: DebtFeederConfig | None = None
    alerts: AlertsConfig | None = None
    gsd_version: str | None = None
    gate_default: Gate = Gate.HUMAN
    auto_gate_max_ambiguity: float = Field(default=0.2, ge=0, le=1)
    wip_review_cap: int = Field(default=5, ge=5, le=10)
    max_running: int = Field(default=3, ge=1)
    stage_caps: dict[Stage, PositiveInt] = Field(default_factory=dict)
    stall_timeout_minutes: int = 15
    stage_timeout_minutes: dict[Stage, int] = Field(default_factory=default_stage_timeouts)
    max_attempts_per_stage: int = 3
    backoff: BackoffConfig = Field(default_factory=BackoffConfig)
    budget_usd: BudgetConfig = Field(default_factory=BudgetConfig)


class JournalEntry(FrozenModel):
    at: AwareDatetime
    from_state: TaskState | None
    to_state: TaskState
    reason: str
    run_id: str | None = None
