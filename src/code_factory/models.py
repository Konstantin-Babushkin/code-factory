from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    model_validator,
)

from code_factory.status import FINISHED_STATUSES, PARKED_STATUSES, Status


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TaskKind(StrEnum):
    FEATURE = "feature"
    DEBT = "debt"


class Outcome(StrEnum):
    OK = "ok"
    FAIL = "fail"
    NEEDS_HUMAN = "needs_human"
    QUESTIONS = "questions"


class StageKind(StrEnum):
    AGENT = "agent"
    COMMAND = "command"
    REBASE = "rebase"
    PUBLISH_PR = "publish_pr"


class GateMode(StrEnum):
    HUMAN = "human"
    AUTO = "auto"
    NONE = "none"


class PrState(StrEnum):
    OPEN = "open"
    MERGED = "merged"
    CLOSED = "closed"
    CHANGES_REQUESTED = "changes_requested"


class CheckState(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    PENDING = "pending"
    SKIPPED = "skipped"


class PrCheck(FrozenModel):
    name: str
    state: CheckState


class FieldType(StrEnum):
    STR = "str"
    INT = "int"
    FLOAT = "float"
    BOOL = "bool"
    ENUM = "enum"
    LIST_STR = "list[str]"
    PATH = "path"


class PrRole(StrEnum):
    SUMMARY = "summary"
    NOTE = "note"
    HIDDEN = "hidden"


Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=40)]
StageName = Identifier
ArtifactName = Identifier
FieldName = Identifier
PromptName = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]*\.md$")]


class RepoPathError(ValueError):
    def __init__(self, value: str) -> None:
        super().__init__(f"not a plain repo-relative path: {value!r}")


def _repo_relative(value: str) -> str:
    path = PurePosixPath(value)
    if not value or path.is_absolute() or ".." in path.parts or value.startswith("-"):
        raise RepoPathError(value)
    return value


RepoPath = Annotated[str, AfterValidator(_repo_relative)]
FieldDefault = str | int | float | bool | list[str]


class FieldSpec(FrozenModel):
    type: FieldType
    required: bool = True
    default: FieldDefault | None = None
    values: list[str] | None = None
    minimum: float | None = None
    maximum: float | None = None
    pr: PrRole | None = None


class ProducesSpec(FrozenModel):
    name: ArtifactName
    fields: dict[FieldName, FieldSpec] = Field(default_factory=dict)


class StageSpec(FrozenModel):
    name: StageName
    kind: StageKind
    prompt: PromptName | None = None
    run: str | None = Field(default=None, min_length=1)
    consumes: list[ArtifactName] = Field(default_factory=list)
    produces: ProducesSpec | None = None
    gate: GateMode = GateMode.NONE
    gate_field: FieldName | None = None
    on_fail: StageName | None = None
    on_reject: StageName | None = None
    verifier: bool = False
    acceptance: bool = False
    declares_e2e: bool = False
    e2e: bool = False


class Pipeline(FrozenModel):
    stages: list[StageSpec] = Field(min_length=1)
    prompts: dict[StageName, str] = Field(default_factory=dict)
    gate_note: str = ""


class PipelineFile(FrozenModel):
    lifecycle: list[StageSpec] = Field(min_length=1)


class RunSession(FrozenModel):
    thread_id: str
    branch: str
    worktree: Path | None = None


class RunLease(FrozenModel):
    id: str
    run_dir: str = Field(pattern=r"^\d{2,}-[a-z][a-z0-9_]*$")
    sent_at: AwareDatetime | None = None
    heartbeat_at: AwareDatetime | None = None
    baseline_run_id: str | None = None
    agent_run_id: str | None = None
    nudged: bool = False
    rounds: int = Field(default=0, ge=0)
    session: RunSession | None = None


class RunFacts(FrozenModel):
    thread_id: str | None = None
    branch: str | None = None
    worktree: Path | None = None
    base_sha: str | None = None
    pr_url: str | None = None
    pr_state: PrState | None = None


class ResumeStatusError(ValueError):
    def __init__(self, status: Status, resume_status: Status | None) -> None:
        super().__init__(f"invalid resume_status {resume_status} for status {status}")


class StagePresenceError(ValueError):
    def __init__(self, stage: str | None, status: Status) -> None:
        super().__init__(f"stage {stage} is invalid for status {status}")


LEGACY_NULL_TASK_KEYS = ("verified_base_sha",)


class Task(FrozenModel):
    id: str = Field(pattern=r"^T-\d{4,}$")
    slug: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=40)
    title: str = Field(min_length=1)
    kind: TaskKind
    priority: int = Field(ge=1)
    stage: StageName | None
    status: Status
    created_at: AwareDatetime
    base_ref: str
    resume_status: Status | None = None
    attempt: int = Field(default=0, ge=0)
    stage_attempts: dict[StageName, int] = Field(default_factory=dict)
    branch: str | None = None
    worktree: Path | None = None
    base_sha: str | None = None
    thread_id: str | None = None
    pr_url: str | None = None
    source: str | None = None
    run: RunLease | None = None
    last_error: str | None = None
    cost_usd: float = Field(default=0.0, ge=0)
    not_before: AwareDatetime | None = None
    pr_state: PrState | None = None

    # removed by L24 D-10; old task.yaml files carry it as null
    @model_validator(mode="before")
    @classmethod
    def drop_legacy_null_keys(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        return {k: v for k, v in data.items() if not (k in LEGACY_NULL_TASK_KEYS and v is None)}

    @model_validator(mode="after")
    def check_resume_status(self) -> Self:
        is_parked = self.status in PARKED_STATUSES
        has_resume_status = self.resume_status is not None
        is_invalid_target = self.resume_status in PARKED_STATUSES | FINISHED_STATUSES
        if is_parked != has_resume_status or is_invalid_target:
            raise ResumeStatusError(self.status, self.resume_status)
        return self

    @model_validator(mode="after")
    def check_stage_presence(self) -> Self:
        is_finished = self.status in FINISHED_STATUSES
        if (self.stage is None) != is_finished:
            raise StagePresenceError(self.stage, self.status)
        return self


class TargetConfig(FrozenModel):
    repo_url: str = Field(min_length=1)
    checkout: Path | None = None
    base_ref: str = "main"
    verify_command: str = "make verify"
    e2e_command: str | None = Field(default=None, min_length=1)
    e2e_artifacts_dir: RepoPath | None = None
    base_owned_paths: list[RepoPath] = Field(default_factory=list)


class T3Config(FrozenModel):
    provider: str
    model: str


class VerifierConfig(FrozenModel):
    provider: str
    model: str


class ManagerConfigError(ValueError):
    pass


class ManagerRequiresYoloError(ManagerConfigError):
    def __init__(self) -> None:
        super().__init__("manager requires yolo: true")


class ManagerAgentMissingError(ManagerConfigError):
    def __init__(self) -> None:
        super().__init__("manager needs both provider and model, or a verifier section")


class ManagerIsImplementerError(ManagerConfigError):
    def __init__(self) -> None:
        super().__init__("manager model must differ from the implementer (t3) model")


class ManagerMode(StrEnum):
    SHADOW = "shadow"
    AUTONOMOUS = "autonomous"


class ManagerConfig(FrozenModel):
    provider: str | None = None
    model: str | None = None
    mode: ManagerMode = ManagerMode.SHADOW
    every_minutes: PositiveInt = 2
    timeout_minutes: PositiveInt = 20


class BackoffConfig(FrozenModel):
    base_seconds: int = Field(default=60, ge=0)
    max_seconds: int = Field(default=1800, ge=0)


class StatsConfig(FrozenModel):
    flag_after: PositiveInt = 3


class BudgetConfig(FrozenModel):
    per_task: float | None = Field(default=None, gt=0)
    per_day: float | None = Field(default=None, gt=0)

    def is_task_over(self, cost_usd: float) -> bool:
        return self.per_task is not None and cost_usd >= self.per_task

    def is_day_over(self, spend_usd: float) -> bool:
        return self.per_day is not None and spend_usd >= self.per_day


class UsageLimitConfig(FrozenModel):
    pause_minutes: int = Field(default=60, ge=1, le=1440)


class ModelPrice(FrozenModel):
    input: float = Field(ge=0)
    output: float = Field(ge=0)
    cache_write: float = Field(ge=0)
    cache_read: float = Field(ge=0)


class DebtPreference(StrEnum):
    SEVERITY = "severity"
    EFFORT = "effort"


class DebtFeederConfig(FrozenModel):
    enabled: bool
    source_glob: str = "docs/tech_debt/active/**/*.md"
    prefer: DebtPreference = DebtPreference.SEVERITY
    severity_label: str = Field(default="Severity:", min_length=1)
    effort_label: str = Field(default="Effort:", min_length=1)
    date_label: str = Field(default="Date:", min_length=1)
    max_waiting_at_first_stage: PositiveInt = 5


DEFAULT_MAX_SEND_ATTEMPTS = 5


class AlertsConfig(FrozenModel):
    destination: str = Field(min_length=1)
    max_send_attempts: PositiveInt = DEFAULT_MAX_SEND_ATTEMPTS


class WatchdogAction(StrEnum):
    ALERT = "alert"
    RUN_TICK = "run_tick"


class TickSilentCheck(FrozenModel):
    threshold_minutes: PositiveInt = 15
    action: WatchdogAction = WatchdogAction.ALERT


class RunStalledCheck(FrozenModel):
    action: WatchdogAction = WatchdogAction.RUN_TICK


class StuckInStateCheck(FrozenModel):
    threshold_minutes: PositiveInt = 240
    action: WatchdogAction = WatchdogAction.ALERT


class AlertCheck(FrozenModel):
    action: WatchdogAction = WatchdogAction.ALERT


class DiskLowCheck(FrozenModel):
    min_free_mb: PositiveInt = 1024
    action: WatchdogAction = WatchdogAction.ALERT


class RunnerStaleCheck(FrozenModel):
    threshold_minutes: PositiveInt = 120
    action: WatchdogAction = WatchdogAction.ALERT


class WatchdogChecks(FrozenModel):
    tick_silent: TickSilentCheck = Field(default_factory=TickSilentCheck)
    run_stalled: RunStalledCheck = Field(default_factory=RunStalledCheck)
    stuck_in_state: StuckInStateCheck = Field(default_factory=StuckInStateCheck)
    retry_loop: AlertCheck = Field(default_factory=AlertCheck)
    thread_missing: AlertCheck = Field(default_factory=AlertCheck)
    wip_over_cap: AlertCheck = Field(default_factory=AlertCheck)
    budget_breach: AlertCheck = Field(default_factory=AlertCheck)
    t3_unreachable: AlertCheck = Field(default_factory=AlertCheck)
    t3_token: AlertCheck = Field(default_factory=AlertCheck)
    disk_low: DiskLowCheck = Field(default_factory=DiskLowCheck)
    runner_stale: RunnerStaleCheck = Field(default_factory=RunnerStaleCheck)
    daemon_restarted: AlertCheck = Field(default_factory=AlertCheck)
    usage_limit_pause: AlertCheck = Field(default_factory=AlertCheck)


class WatchdogConfig(FrozenModel):
    check_every_minutes: PositiveInt = 5
    checks: WatchdogChecks = Field(default_factory=WatchdogChecks)


class TickConfig(FrozenModel):
    every_minutes: PositiveInt = 2
    timeout_minutes: PositiveInt = 30


class FactoryConfig(FrozenModel):
    target: TargetConfig
    t3: T3Config | None = None
    verifier: VerifierConfig | None = None
    debt_feeder: DebtFeederConfig | None = None
    alerts: AlertsConfig | None = None
    watchdog: WatchdogConfig = Field(default_factory=WatchdogConfig)
    tick: TickConfig = Field(default_factory=TickConfig)
    stats: StatsConfig = Field(default_factory=StatsConfig)
    yolo: bool = False
    gsd_version: str | None = None
    auto_gate_max_ambiguity: float = Field(default=0.2, ge=0, le=1)
    wip_review_cap: int = Field(default=5, ge=5, le=10)
    max_running: int = Field(default=3, ge=1)
    stage_caps: dict[StageName, PositiveInt] = Field(default_factory=dict)
    stall_timeout_minutes: int = Field(default=15, ge=1)
    stage_timeout_minutes: dict[StageName, PositiveInt] = Field(default_factory=dict)
    max_attempts_per_stage: int = Field(default=3, ge=1)
    backoff: BackoffConfig = Field(default_factory=BackoffConfig)
    budget_usd: BudgetConfig = Field(default_factory=BudgetConfig)
    usage_limit: UsageLimitConfig = Field(default_factory=UsageLimitConfig)
    prices: dict[str, ModelPrice] = Field(default_factory=dict)
    lifecycle: list[StageSpec] | None = Field(default=None, min_length=1)
    manager: ManagerConfig | None = None

    @property
    def manager_agent(self) -> AgentChoice | None:
        if self.manager is None:
            return None
        if self.manager.provider is not None and self.manager.model is not None:
            return AgentChoice(provider=self.manager.provider, model=self.manager.model)
        if self.verifier is not None:
            return AgentChoice(provider=self.verifier.provider, model=self.verifier.model)
        return None

    @model_validator(mode="after")
    def check_manager(self) -> Self:
        if self.manager is None:
            return self
        if not self.yolo:
            raise ManagerRequiresYoloError
        is_half_set = (self.manager.provider is None) != (self.manager.model is None)
        chosen = self.manager_agent
        if is_half_set or chosen is None:
            raise ManagerAgentMissingError
        if self.t3 is not None and chosen == AgentChoice(self.t3.provider, self.t3.model):
            raise ManagerIsImplementerError
        return self


class DaySpend(FrozenModel):
    day: date
    usd: float = Field(ge=0)


class DaemonRestart(FrozenModel):
    raw_at: str
    at: datetime
    exit_code: int


class FailureKind(StrEnum):
    CHECKS_FAILED = "checks_failed"
    REVIEW_REJECTED = "review_rejected"
    ACCEPTANCE_FAILED = "acceptance_failed"
    STAGE_FAILED = "stage_failed"
    HUMAN_REJECTED = "human_rejected"
    STALLED = "stalled"
    RUN_ERROR = "run_error"
    CONFLICT = "conflict"
    SETUP_FAILED = "setup_failed"
    BUDGET_EXCEEDED = "budget_exceeded"


class LandedCommit(FrozenModel):
    sha: str = Field(min_length=1)
    landed_at: AwareDatetime


class DiffStat(FrozenModel):
    files: int = Field(ge=0)
    added: int = Field(ge=0)
    removed: int = Field(ge=0)


class JournalEntry(FrozenModel):
    at: AwareDatetime
    from_stage: StageName | None
    from_status: Status | None
    to_stage: StageName | None
    to_status: Status
    reason: str
    run_id: str | None = None
    cost_usd: float | None = None
    runner_sha: str | None = None
    failure: FailureKind | None = None
    diff: DiffStat | None = None
    models: list[str] = Field(default_factory=list)
    event: str | None = None
    outcome: Outcome | None = None


class ThreadStatus(StrEnum):
    IDLE = "idle"
    BUSY = "busy"
    WAITING_FOR_ANSWER = "waiting_for_answer"
    FAILED = "failed"


class ThreadState(FrozenModel):
    thread_id: str
    status: ThreadStatus
    last_activity: AwareDatetime
    last_message: str | None
    branch: str | None
    worktree_path: Path | None
    latest_run_id: str | None
    active_run_id: str | None
    link: str | None


GATE_APPROVE_LABEL = "Approve"
GATE_REJECT_LABEL = "Reject"


class AnsweredQuestion(FrozenModel):
    options: list[str]
    answers: dict[str, str]
    completed_at: AwareDatetime


class TokenUsage(FrozenModel):
    message_id: str
    model: str
    at: AwareDatetime
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cache_write_tokens: int = Field(ge=0)
    cache_read_tokens: int = Field(ge=0)


class UsageLimitHit(FrozenModel):
    at: AwareDatetime


class UsagePause(FrozenModel):
    until: AwareDatetime
    hit_at: AwareDatetime
    task_id: str
    run_id: str


class ThreadStart(FrozenModel):
    thread_id: str
    run_id: str | None


class SendReceipt(FrozenModel):
    run_id: str


class PrRef(FrozenModel):
    url: str = Field(min_length=1)


@dataclass(frozen=True)
class AgentChoice:
    provider: str
    model: str


class Organize(StrEnum):
    SETTLE = "settle"
    MARK_UNREAD = "mark_unread"
    ARCHIVE = "archive"


@dataclass(frozen=True)
class ThreadUpdate:
    title: str
    organize: Organize | None


class ThreadOutboxEntry(FrozenModel):
    task_id: str
    thread_id: str
    title: str
    organize: Organize | None
    attempts: int = Field(default=0, ge=0)
    last_error: str | None = None
    is_session: bool = False


@dataclass(frozen=True)
class MetadataFailure:
    failed_at: datetime
    last_error: str
    attempts: int


TITLE_LIMIT = 99
FAILED_MARK = "✗"
CLIPPED_MARK = "…"


def task_number(task_id: str) -> str:
    return task_id.removeprefix("T-")


def clip_title(text: str) -> str:
    if len(text) <= TITLE_LIMIT:
        return text
    return text[: TITLE_LIMIT - len(CLIPPED_MARK)] + CLIPPED_MARK


def thread_title(task_id: str, label: str, work: str, *, is_failed: bool) -> str:
    mark = f" {FAILED_MARK}" if is_failed else ""
    return clip_title(f"{task_number(task_id)} {label}{mark} · {' '.join(work.split())}")


def session_title(task_id: str, stage: str, work: str) -> str:
    return clip_title(f"{task_number(task_id)} {stage} session · {' '.join(work.split())}")


def title_first_word(title: str) -> str:
    return title.split(" ", 1)[0]


class ThreadTitleError(ValueError):
    def __init__(self, title: str, task_id: str) -> None:
        super().__init__(
            f"thread title {title!r} must start with the task number "
            f"{task_number(task_id)!r} followed by a space or nothing"
        )
        self.title = title
        self.task_id = task_id


@dataclass(frozen=True)
class ThreadSpec:
    title: str
    worktree_base: str
    branch: str
    task_id: str
    agent: AgentChoice | None = None

    def __post_init__(self) -> None:
        if title_first_word(self.title) != task_number(self.task_id):
            raise ThreadTitleError(self.title, self.task_id)


@dataclass(frozen=True)
class Clean:
    pass


@dataclass(frozen=True)
class Conflict:
    files: tuple[str, ...]
