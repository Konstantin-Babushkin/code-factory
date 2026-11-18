import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import assert_never

from code_factory import lifecycle, manager
from code_factory.dashboard import DashboardRow, UnreadableRow, render_dashboard
from code_factory.debt_feeder import DebtFeeder
from code_factory.e2e import E2eDeclaration, E2eFieldInvalid
from code_factory.health import (
    HealthVerdict,
    RunHealth,
    UnpricedModelError,
    backoff_end,
    day_start,
    extended_pause,
    is_over_day_budget,
    is_over_task_budget,
    run_cost_usd,
    run_health,
)
from code_factory.lifecycle import DispatchDecision
from code_factory.models import (
    GATE_APPROVE_LABEL,
    DaySpend,
    DiffStat,
    FactoryConfig,
    JournalEntry,
    Organize,
    Outcome,
    Pipeline,
    PrState,
    RunFacts,
    RunLease,
    StageKind,
    StageSpec,
    Task,
    ThreadOutboxEntry,
    UsageLimitHit,
    UsagePause,
)
from code_factory.pipeline import BRIEF
from code_factory.ports import (
    AgentIDE,
    AgentIDEError,
    AgentIDEOutcomeUnknown,
    AgentIDEUnavailable,
    CodeHost,
    CodeHostError,
    SourceControl,
    SourceControlError,
    ThreadNotFound,
    UsageFormatError,
)
from code_factory.process import ProcessStartError, redact, secret_values
from code_factory.render import (
    PrArtifact,
    PrBodyInputs,
    PromptInputs,
    artifact_block,
    artifact_markdown,
    produces_schema_text,
    render_pr_body,
    render_stage_message,
)
from code_factory.reports import REPORT_FILE, StageReport
from code_factory.stages.branches import checked_task_branch
from code_factory.stages.registry import (
    Finished,
    RunError,
    Running,
    StageContext,
    StageExecutor,
    StageSetupError,
    Started,
    build_executors,
)
from code_factory.task_store import (
    PROMPT_FILE,
    TASK_DIR_PATTERN,
    LoadedTasks,
    StoreError,
    TaskLoadError,
    TaskStore,
    UsagePauseUnreadableError,
)
from code_factory.thread_status import session_archive_entry, thread_outbox_entry
from code_factory.usage import CompositeUsage, UsageUnknown, run_models, run_provider
from code_factory.usage_pause import active_pause_until
from code_factory.yolo import FailChecks, MergeNow, WaitForChecks, decide_merge

logger = logging.getLogger(__name__)

TRANSIENT_ERRORS = (AgentIDEUnavailable, AgentIDEOutcomeUnknown)
PERMANENT_RUN_ERRORS = (
    AgentIDEError,
    SourceControlError,
    CodeHostError,
    ProcessStartError,
    StageSetupError,
)

FEEDBACK_FAIL = "The previous {stage} run reported fail:\n\n{block}"
FEEDBACK_ERROR = "The previous {stage} run did not finish: {error}"
STALE_TICKS = 2
THREAD_ARCHIVE_MAX_ATTEMPTS = 10
ERROR_STAGE_FAIL = "stage {stage} reported fail"
ERROR_RUN_UNHEALTHY = "run {health}: {observed} min > {threshold} min"
ERROR_PROMPT_MISSING = "prompt.md of the run is missing"
ERROR_NO_E2E_ARTIFACT = "consumes no artifact of a stage that declares e2e"
REASON_DISPATCH = "dispatch"
REASON_THREAD_APPROVE = "thread approve"
REASON_RUN_FAILED = "run failed"
REASON_CANNOT_START = "stage cannot start"
REASON_TASK_BUDGET = "task budget reached"
REASON_STEP_CRASHED = "task step failed"
REASON_USAGE_LIMIT = "usage limit"
ERROR_TASK_BUDGET = "task budget {limit:.2f} USD reached"
HINT_TASK_BUDGET = "a retry fails again until budget_usd.per_task in factory.yaml is raised"
CHANGES_REQUESTED_FEEDBACK = (
    "Reviewer requested changes on {pr_url}; read the review comments with gh and address them"
)
CHECKS_FAILED_FEEDBACK = "Checks failed on {pr_url}: {names}; fix them and re-run the checks"


@dataclass(frozen=True)
class Collaborators:
    ide: AgentIDE
    code_host_for: Callable[[Path], CodeHost]
    source_control: SourceControl
    environ: Mapping[str, str]
    usage: CompositeUsage
    gsd_version: Callable[[], str | None]
    runner_sha: str | None = None


def thread_log_extra(entry: ThreadOutboxEntry, **more: object) -> dict[str, object]:
    return {
        "task_id": entry.task_id,
        "thread_id": entry.thread_id,
        "stage": None,
        "attempt": entry.attempts + 1,
        **more,
    }


class TickRefusedError(Exception):
    pass


class GsdVersionMismatchError(TickRefusedError):
    def __init__(self, pinned: str, installed: str | None) -> None:
        super().__init__(f"gsd_version {pinned} is pinned but {installed or 'no gsd'} is installed")
        self.pinned = pinned
        self.installed = installed


class CostUnknownError(TickRefusedError):
    def __init__(self, cause: UnpricedModelError) -> None:
        super().__init__(str(cause))
        self.models = cause.models


@dataclass(frozen=True)
class RunUsage:
    cost_usd: float | None
    models: list[str] = field(default_factory=list)
    limit_hit: UsageLimitHit | None = None


def no_usage() -> RunUsage:
    return RunUsage(cost_usd=0.0)


@dataclass(frozen=True)
class SpendSnapshot:
    day_usd: float
    run_usage: dict[str, RunUsage]


@dataclass(frozen=True)
class AppliedEvent:
    task_id: str
    event: str
    position: str


@dataclass(frozen=True)
class TickReport:
    decisions: list[DispatchDecision]
    applied: list[AppliedEvent]
    errors: list[TaskLoadError]
    is_stopped: bool = False


@dataclass(frozen=True)
class Deferred:
    pass


@dataclass(frozen=True)
class CannotStart:
    error: str


def numeric_value(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def gate_value_of(stage: StageSpec, sources: Sequence[Mapping[str, object]]) -> float | None:
    if stage.gate_field is None:
        return None
    for fields in sources:
        value = numeric_value(fields.get(stage.gate_field))
        if value is not None:
            return value
    return None


def parse_artifact(text: str) -> Mapping[str, object] | None:
    data: object = json.loads(text)
    if not isinstance(data, dict):
        return None
    return {str(name): value for name, value in data.items()}


def report_fields(report: StageReport) -> Mapping[str, object]:
    return report.model_dump(mode="json")


def failure_feedback(stage: str, fields: Mapping[str, object]) -> str:
    return FEEDBACK_FAIL.format(stage=stage, block=artifact_block(fields))


def unhealthy_error(verdict: HealthVerdict) -> str:
    return ERROR_RUN_UNHEALTHY.format(
        health=verdict.health.value,
        observed=verdict.observed_minutes,
        threshold=verdict.threshold_minutes,
    )


def is_retry_scheduled(after_failure: Task) -> bool:
    return after_failure.not_before is not None


def known_cost(cost_usd: float | None) -> float:
    return 0.0 if cost_usd is None else cost_usd


def event_cost(event: lifecycle.Event) -> float | None:
    match event:
        case (
            lifecycle.StageDone()
            | lifecycle.RunFailed()
            | lifecycle.BudgetExceeded()
            | lifecycle.UsageLimited()
        ):
            return event.cost_usd
        case _:
            return None


def thread_of(task: Task, lease: RunLease | None) -> str | None:
    if lease is not None and lease.session is not None:
        return lease.session.thread_id
    return task.thread_id


def pr_reason(event: lifecycle.Event) -> str:
    match event:
        case lifecycle.Approve():
            return "pr merged"
        case lifecycle.Cancel():
            return "pr closed"
        case lifecycle.Reject():
            return "pr changes requested"
        case lifecycle.ChecksFailed():
            return "pr checks failed"
        case _:
            return "pr observed"


class Tick:
    def __init__(
        self, store: TaskStore, collaborators: Collaborators, now: Callable[[], datetime]
    ) -> None:
        self.store = store
        self.now = now
        self.secrets = secret_values(collaborators.environ)
        self.gsd_version = collaborators.gsd_version
        self.runner_sha = collaborators.runner_sha
        self.usage = collaborators.usage
        self.code_host_for = collaborators.code_host_for
        self.source_control = collaborators.source_control
        self.ide = collaborators.ide
        self.feeder = DebtFeeder(store, collaborators.source_control, now)
        self.executors = build_executors(
            ide=collaborators.ide,
            code_host_for=collaborators.code_host_for,
            source_control=collaborators.source_control,
            environ=collaborators.environ,
        )

    def run(self) -> TickReport:
        if self.store.is_stopped():
            return self._stopped()
        config = self.store.load_config()
        self._check_gsd_pin(config)
        with self.store.tick_lock():
            report = self._run_locked(config)
        self.store.write_last_tick_at(self.now())
        return report

    def _stopped(self) -> TickReport:
        logger.info("tick stopped", extra={"reason": "STOP present"})
        self.store.write_last_tick_at(self.now())
        return TickReport(decisions=[], applied=[], errors=[], is_stopped=True)

    def _check_gsd_pin(self, config: FactoryConfig) -> None:
        pinned = config.gsd_version
        if pinned is None:
            return
        installed = self.gsd_version()
        if installed == pinned:
            return
        refusal = GsdVersionMismatchError(pinned, installed)
        logger.error("tick refused", extra={"reason": str(refusal)})
        raise refusal

    def _run_locked(self, config: FactoryConfig) -> TickReport:
        report = self._reconcile_and_dispatch(config)
        self._flush_thread_updates()
        self._write_dashboard(config)
        return report

    def _write_dashboard(self, config: FactoryConfig) -> None:
        # The page is a view, not task state (L30, L03): no failure here may stop the tick.
        try:
            self.store.write_dashboard(self._dashboard_html(config))
        except AssertionError:
            raise
        except Exception as error:
            logger.exception(
                "dashboard write failed", extra={"reason": f"{type(error).__name__}: {error}"}
            )

    def _dashboard_html(self, config: FactoryConfig) -> str:
        loaded = self.store.load_tasks()
        rows = [
            DashboardRow(
                task=task,
                gate_kind=lifecycle.waiting_gate_kind(task, loaded.pipelines[task.id]),
                entered_at=self._entered_at(task),
            )
            for task in loaded.tasks
        ]
        unreadable = [UnreadableRow(error.path.name, error.message) for error in loaded.errors]
        stale_after = STALE_TICKS * timedelta(minutes=config.tick.every_minutes)
        return render_dashboard(rows, unreadable, self.now(), stale_after)

    def _entered_at(self, task: Task) -> datetime:
        try:
            journal = self.store.read_journal(task.id)
        except StoreError as error:
            logger.warning(
                "dashboard journal unreadable", extra={"task_id": task.id, "reason": str(error)}
            )
            return task.created_at
        return journal[-1].at if journal else task.created_at

    def _reconcile_and_dispatch(self, config: FactoryConfig) -> TickReport:
        applied: list[AppliedEvent] = []
        before = self.store.load_tasks()
        self._log_unreadable(before.errors)
        spend = self._spend_snapshot(before, config)
        self.store.write_day_spend(DaySpend(day=day_start(self.now()).date(), usd=spend.day_usd))
        for task in before.tasks:
            if lifecycle.has_run_in_flight(task):
                run_usage = spend.run_usage.get(task.id) or no_usage()
                pipeline = before.pipelines[task.id]
                applied.extend(
                    self._isolated(
                        task,
                        pipeline,
                        config,
                        "reconcile",
                        partial(self._reconcile, task, pipeline, config, run_usage),
                    )
                )
        loaded = self.store.load_tasks()
        gated = [
            *self._check_publish_gates(loaded, config),
            *self._check_thread_gates(loaded, config),
        ]
        applied.extend(gated)
        if gated:
            loaded = self.store.load_tasks()
        if self.store.is_stopped():
            logger.info("dispatch skipped: STOP present")
            return TickReport(decisions=[], applied=applied, errors=loaded.errors)
        paused_until = active_pause_until(self.store, config.usage_limit.pause_minutes, self.now())
        if paused_until is not None:
            logger.info(
                "dispatch skipped: usage limit pause", extra={"until": paused_until.isoformat()}
            )
        is_draining = self.store.is_draining()
        if is_draining:
            logger.info("feed skipped: DRAIN present")
        elif self._feed(loaded, config) is not None:
            loaded = self.store.load_tasks()
        is_day_over_budget = is_over_day_budget(spend.day_usd, config)
        if is_day_over_budget:
            logger.warning("daily budget reached", extra={"cost_usd": spend.day_usd})
        decisions = lifecycle.decide_dispatches(
            loaded.tasks,
            loaded.pipelines,
            config,
            now=self.now(),
            is_day_over_budget=is_day_over_budget,
            is_draining=is_draining,
            is_usage_paused=paused_until is not None,
        )
        by_id = {task.id: task for task in loaded.tasks}
        for decision in decisions:
            task = by_id[decision.task_id]
            logger.info(
                "dispatch decision",
                extra={
                    "task_id": task.id,
                    "decision": "dispatch" if decision.stage else "skip",
                    "stage": decision.stage,
                    "reason": decision.reason.value,
                    "attempt": task.attempt,
                    "run_id": task.run.id if task.run else None,
                },
            )
            applied.extend(
                self._isolated(
                    task,
                    loaded.pipelines[task.id],
                    config,
                    "dispatch",
                    partial(
                        self._act_on_decision, task, loaded.pipelines[task.id], config, decision
                    ),
                )
            )
        return TickReport(decisions=decisions, applied=applied, errors=loaded.errors)

    def _feed(self, loaded: LoadedTasks, config: FactoryConfig) -> Task | None:
        try:
            return self.feeder.feed(loaded, config)
        except AssertionError:
            raise
        except Exception as error:
            logger.exception(
                "debt feed failed", extra={"reason": f"{type(error).__name__}: {error}"}
            )
            return None

    def _act_on_decision(
        self, task: Task, pipeline: Pipeline, config: FactoryConfig, decision: DispatchDecision
    ) -> list[AppliedEvent]:
        if decision.reason is lifecycle.DecisionReason.TASK_BUDGET:
            return self._fail_over_budget(task, pipeline, config, no_usage())
        if decision.stage is not None:
            return self._dispatch(task, pipeline, config)
        return []

    def _isolated(
        self,
        task: Task,
        pipeline: Pipeline,
        config: FactoryConfig,
        step: str,
        call: Callable[[], list[AppliedEvent]],
    ) -> list[AppliedEvent]:
        try:
            return call()
        except AssertionError:
            raise
        except Exception as error:
            reason = f"{step}: {type(error).__name__}: {error}"
            logger.exception(
                "task step failed",
                extra={
                    "task_id": task.id,
                    "stage": task.stage,
                    "attempt": task.attempt,
                    "reason": reason,
                },
            )
            return self._record_crash(task, pipeline, config, reason)

    def _record_crash(
        self, task: Task, pipeline: Pipeline, config: FactoryConfig, reason: str
    ) -> list[AppliedEvent]:
        try:
            return self._fail_crashed_run(task, pipeline, config, reason)
        except AssertionError:
            raise
        except Exception as error:
            logger.exception(
                "task step failure not recorded",
                extra={
                    "task_id": task.id,
                    "stage": task.stage,
                    "attempt": task.attempt,
                    "reason": f"{type(error).__name__}: {error}",
                },
            )
            return []

    def _fail_crashed_run(
        self, task: Task, pipeline: Pipeline, config: FactoryConfig, reason: str
    ) -> list[AppliedEvent]:
        # the transition is built from the reloaded task, so progress the step already saved
        # is kept; the pre-step snapshot could be stale
        fresh = self.store.load_task(task.id)
        lease = lifecycle.crashed_run(task, fresh)
        if lease is None:
            logger.info(
                "task step failure not counted",
                extra={
                    "task_id": task.id,
                    "stage": fresh.stage,
                    "attempt": fresh.attempt,
                    "reason": "no live run of this step",
                },
            )
            return []
        assert fresh.stage is not None, "a running task always has a stage (L22)"
        stage = lifecycle.stage_spec(pipeline, fresh.stage)
        run_dir = self.store.run_dir_path(fresh.id, lease.run_dir)
        ctx = StageContext(fresh, stage, lease, run_dir, "", config, self.now())
        error = redact(reason, self.secrets)
        return self._apply_failure(ctx, pipeline, error, REASON_STEP_CRASHED)

    def _spend_snapshot(self, loaded: LoadedTasks, config: FactoryConfig) -> SpendSnapshot:
        try:
            run_usage = {
                task.id: self._run_usage(task, loaded.pipelines[task.id], config)
                for task in loaded.tasks
                if lifecycle.has_run_in_flight(task)
            }
            day_usages = self.usage.usage_since(day_start(self.now()))
            return SpendSnapshot(run_cost_usd(day_usages, config.prices), run_usage)
        except UnpricedModelError as error:
            logger.exception("tick refused", extra={"reason": str(error)})
            raise CostUnknownError(error) from error
        except UsageFormatError as error:
            logger.exception("tick refused", extra={"reason": str(error)})
            raise

    def _run_usage(self, task: Task, pipeline: Pipeline, config: FactoryConfig) -> RunUsage:
        run = task.run
        assert run is not None, "a run in flight has a lease"
        assert task.stage is not None, "a running task always has a stage (L22)"
        if run.sent_at is None:
            return no_usage()
        stage = lifecycle.stage_spec(pipeline, task.stage)
        run_dir = self.store.run_dir_path(task.id, run.run_dir)
        ctx = StageContext(task, stage, run, run_dir, "", config, self.now())
        workdir = self.executors[stage.kind].workdir(ctx)
        if workdir is None:
            return no_usage()
        provider = run_provider(stage, config)
        limit_hit = self._last_limit_hit(stage, provider, workdir, run.sent_at)
        usages = self.usage.usage_for(provider, workdir, run.sent_at)
        if isinstance(usages, UsageUnknown):
            logger.warning(
                "run cost unknown",
                extra={
                    **self._log_extra(ctx),
                    "reason": f"no usage reader for provider {usages.provider}",
                },
            )
            return RunUsage(
                cost_usd=None, models=run_models(usages, stage, config), limit_hit=limit_hit
            )
        return RunUsage(
            run_cost_usd(usages, config.prices), run_models(usages, stage, config), limit_hit
        )

    def _last_limit_hit(
        self, stage: StageSpec, provider: str | None, workdir: Path, since: datetime
    ) -> UsageLimitHit | None:
        if stage.kind is not StageKind.AGENT:
            return None
        hits = self.usage.limit_hits_for(provider, workdir, since)
        return hits[-1] if hits else None

    def _fail_over_budget(
        self, task: Task, pipeline: Pipeline, config: FactoryConfig, usage: RunUsage
    ) -> list[AppliedEvent]:
        event = lifecycle.BudgetExceeded(
            error=ERROR_TASK_BUDGET.format(limit=config.budget_usd.per_task),
            cost_usd=usage.cost_usd,
        )
        logger.warning(
            "task budget reached",
            extra={
                "task_id": task.id,
                "stage": task.stage,
                "attempt": task.attempt,
                "cost_usd": round(task.cost_usd + known_cost(usage.cost_usd), 6),
                "reason": HINT_TASK_BUDGET,
            },
        )
        failed = self._apply(task, pipeline, event, REASON_TASK_BUDGET, models=usage.models)
        return [self._applied(failed, event)]

    def _log_unreadable(self, errors: list[TaskLoadError]) -> None:
        for error in errors:
            match = TASK_DIR_PATTERN.match(error.path.name)
            logger.error(
                "task unreadable",
                extra={"task_id": match.group(1) if match else None, "reason": error.message},
            )

    def _check_publish_gates(
        self, loaded: LoadedTasks, config: FactoryConfig
    ) -> list[AppliedEvent]:
        applied: list[AppliedEvent] = []
        for task in loaded.tasks:
            pipeline = loaded.pipelines[task.id]
            if lifecycle.waiting_at_pr_gate(task, pipeline):
                applied.extend(
                    self._isolated(
                        task,
                        pipeline,
                        config,
                        "pr gate",
                        partial(self._check_publish_gate, task, pipeline, config),
                    )
                )
        return applied

    def _check_publish_gate(
        self, task: Task, pipeline: Pipeline, config: FactoryConfig
    ) -> list[AppliedEvent]:
        checkout, pr_url = config.target.checkout, task.pr_url
        assert pr_url is not None, "a task at the pr gate has a pr url"
        extra = {
            "task_id": task.id,
            "stage": task.stage,
            "attempt": task.attempt,
            "pr_url": pr_url,
        }
        if checkout is None:
            logger.warning(
                "pr state not checked", extra={**extra, "reason": "target.checkout is not set"}
            )
            return []
        try:
            host = self.code_host_for(checkout)
            state = host.pr_state(pr_url)
            event = lifecycle.pr_event(task, state)
            if event is None and config.yolo and state is PrState.OPEN:
                event = self._settle_open_pr(task, config, host, extra)
        except CodeHostError as error:
            logger.warning("pr state unavailable", extra={**extra, "reason": str(error)})
            return []
        if event is None:
            return []
        if not isinstance(event, lifecycle.ChecksFailed):
            logger.info("pr state changed", extra={**extra, "pr_state": state.value})
        after = lifecycle.transition(task, event, pipeline)
        if isinstance(event, lifecycle.Reject | lifecycle.ChecksFailed) and not lifecycle.is_failed(
            after
        ):
            assert after.stage is not None, "a requeued task is queued at a stage"
            self._write_pr_feedback(task, after.stage, event, pr_url)
        is_final_merge = isinstance(event, lifecycle.Approve) and lifecycle.is_finished(after)
        if is_final_merge and not self._clean_up(task, checkout):
            return []
        committed = self._commit(task, after, event, pr_reason(event), pipeline)
        return [self._applied(committed, event)]

    def _settle_open_pr(
        self,
        task: Task,
        config: FactoryConfig,
        host: CodeHost,
        extra: Mapping[str, object],
    ) -> lifecycle.ChecksFailed | None:
        assert task.stage is not None, "a task at the pr gate has a stage"
        assert task.pr_url is not None, "a task at the pr gate has a pr url"
        host.mark_ready(task.pr_url)
        since = lifecycle.waiting_since(self.store.read_journal(task.id), task.stage)
        if since is None:
            logger.warning(
                "yolo settle time unknown", extra={**extra, "reason": "no waiting entry in journal"}
            )
            waited = timedelta(0)
        else:
            waited = self.now() - since
        decision = decide_merge(host.pr_checks(task.pr_url), waited)
        match decision:
            case MergeNow():
                try:
                    host.merge_pr(task.pr_url)
                except CodeHostError as error:
                    logger.warning("yolo merge failed", extra={**extra, "reason": str(error)})
                    return None
                logger.info("yolo merge", extra=extra)
                return None
            case WaitForChecks():
                logger.debug("yolo waits for checks", extra=extra)
                return None
            case FailChecks(names=names):
                feedback = CHECKS_FAILED_FEEDBACK.format(pr_url=task.pr_url, names=", ".join(names))
                logger.warning("yolo checks failed", extra={**extra, "reason": feedback})
                return lifecycle.ChecksFailed(
                    error=feedback, max_attempts=config.max_attempts_per_stage
                )
            case _:
                assert_never(decision)

    def _write_pr_feedback(
        self,
        task: Task,
        stage: str,
        event: lifecycle.Reject | lifecycle.ChecksFailed,
        pr_url: str,
    ) -> None:
        match event:
            case lifecycle.Reject():
                self.store.write_feedback(
                    task.id, stage, CHANGES_REQUESTED_FEEDBACK.format(pr_url=pr_url)
                )
            case lifecycle.ChecksFailed(error=error):
                self.store.write_feedback(task.id, stage, error)
            case _:
                assert_never(event)

    def _check_thread_gates(self, loaded: LoadedTasks, config: FactoryConfig) -> list[AppliedEvent]:
        applied: list[AppliedEvent] = []
        for task in loaded.tasks:
            pipeline = loaded.pipelines[task.id]
            if lifecycle.waiting_at_thread_gate(task, pipeline):
                applied.extend(
                    self._isolated(
                        task,
                        pipeline,
                        config,
                        "thread gate",
                        partial(self._check_thread_gate, task, pipeline),
                    )
                )
        return applied

    def _check_thread_gate(self, task: Task, pipeline: Pipeline) -> list[AppliedEvent]:
        assert task.stage is not None, "checked by the caller"
        assert task.thread_id is not None, "checked by the caller"
        extra = {"task_id": task.id, "stage": task.stage, "attempt": task.attempt}
        since = lifecycle.gate_window_start(self.store.read_journal(task.id), task.stage)
        if since is None:
            logger.warning("thread gate not checked", extra={**extra, "reason": "no run start"})
            return []
        try:
            questions = self.ide.answered_questions(task.thread_id)
        except AgentIDEError as error:
            logger.warning("thread gate unavailable", extra={**extra, "reason": str(error)})
            return []
        if lifecycle.clicked_gate_label(questions, since) != GATE_APPROVE_LABEL:
            return []
        logger.info("gate approved from thread", extra=extra)
        event = lifecycle.Approve()
        after = lifecycle.transition(task, event, pipeline)
        committed = self._commit(task, after, event, REASON_THREAD_APPROVE, pipeline)
        return [self._applied(committed, event)]

    def _clean_up(self, task: Task, checkout: Path) -> bool:
        extra = {
            "task_id": task.id,
            "stage": task.stage,
            "attempt": task.attempt,
            "branch": task.branch,
        }
        if task.worktree is None or task.branch is None:
            logger.warning("cleanup skipped: worktree or branch unknown", extra=extra)
            return True
        try:
            checked_task_branch(task, task.branch)
            self.source_control.clean_up(checkout, task.worktree, task.branch)
        except SourceControlError as error:
            logger.exception("cleanup failed", extra={**extra, "reason": str(error)})
            return False
        logger.info("worktree and branch removed", extra=extra)
        return True

    def _reconcile(
        self, task: Task, pipeline: Pipeline, config: FactoryConfig, usage: RunUsage
    ) -> list[AppliedEvent]:
        run = task.run
        assert run is not None, "reconcile needs a lease (D-01)"
        assert task.stage is not None, "a running task always has a stage (L22)"
        stage = lifecycle.stage_spec(pipeline, task.stage)
        executor = self.executors[stage.kind]
        run_dir = self.store.run_dir_path(task.id, run.run_dir)
        if run.sent_at is None:
            return self._reattach(task, pipeline, stage, executor, config)
        ctx = StageContext(task, stage, run, run_dir, "", config, self.now())
        if usage.limit_hit is not None and not (run_dir / REPORT_FILE).is_file():
            return self._pause_for_limit(ctx, pipeline, executor, usage)
        result = self._attempt(ctx, lambda: executor.poll(ctx))
        match result:
            case Deferred():
                return []
            case Running(run=lease, facts=facts):
                progressed = self._save_progress(task, pipeline, lease, facts)
                running = replace(ctx, task=progressed, run=lease)
                if is_over_task_budget(progressed.cost_usd + known_cost(usage.cost_usd), config):
                    executor.cancel(running)
                    return self._fail_over_budget(progressed, pipeline, config, usage)
                return self._check_health(running, pipeline, executor, usage)
            case Finished(report=report, facts=facts):
                progressed = self._save_progress(task, pipeline, run, facts)
                return self._apply_finished(replace(ctx, task=progressed), pipeline, report, usage)
            case RunError(error=error):
                return self._apply_failure(ctx, pipeline, error, usage=usage)
            case _:
                assert_never(result)

    def _pause_for_limit(
        self, ctx: StageContext, pipeline: Pipeline, executor: StageExecutor, usage: RunUsage
    ) -> list[AppliedEvent]:
        hit = usage.limit_hit
        assert hit is not None, "a limit pause needs a hit"
        # the pause is written before the task moves, so a crash in between re-detects the hit
        # and requeues once: the next tick extends to the same end
        pause = extended_pause(
            self._existing_pause(),
            hit,
            ctx.task.id,
            ctx.run.id,
            ctx.config.usage_limit.pause_minutes,
        )
        self.store.write_usage_pause(pause)
        logger.warning(
            "usage limit hit",
            extra={
                **self._log_extra(ctx),
                "hit_at": hit.at.isoformat(),
                "until": pause.until.isoformat(),
            },
        )
        self._attempt(ctx, lambda: executor.cancel(ctx))
        event = lifecycle.UsageLimited(ctx.run.id, not_before=pause.until, cost_usd=usage.cost_usd)
        new = self._apply(ctx.task, pipeline, event, REASON_USAGE_LIMIT, models=usage.models)
        return [self._applied(new, event)]

    def _existing_pause(self) -> UsagePause | None:
        try:
            return self.store.read_usage_pause()
        except UsagePauseUnreadableError as error:
            logger.warning(
                "usage pause unreadable",
                extra={"path": str(error.path), "reason": error.detail},
            )
            return None

    def _reattach(
        self,
        task: Task,
        pipeline: Pipeline,
        stage: StageSpec,
        executor: StageExecutor,
        config: FactoryConfig,
    ) -> list[AppliedEvent]:
        run = task.run
        assert run is not None, "reattach needs a lease (D-01)"
        run_dir = self.store.run_dir_path(task.id, run.run_dir)
        message = self.store.read_run_file(task.id, run.run_dir, PROMPT_FILE)
        ctx = StageContext(task, stage, run, run_dir, message or "", config, self.now())
        if message is None:
            return self._apply_failure(ctx, pipeline, ERROR_PROMPT_MISSING)
        try:
            ctx = replace(ctx, e2e=self._e2e_declaration(task, pipeline, stage))
        except StageSetupError as error:
            return self._apply_failure(ctx, pipeline, str(error))
        logger.info("run re-attached", extra=self._log_extra(ctx))
        return self._start(ctx, pipeline, executor)

    def _dispatch(
        self, task: Task, pipeline: Pipeline, config: FactoryConfig
    ) -> list[AppliedEvent]:
        assert task.stage is not None, "a dispatchable task always has a stage (L22)"
        stage = lifecycle.stage_spec(pipeline, task.stage)
        executor = self.executors[stage.kind]
        prepared = self._prepare(task, pipeline, stage, executor, config)
        match prepared:
            case Deferred():
                return []
            case CannotStart(error=error):
                return self._fail_setup(task, pipeline, stage, config, error)
            case StageContext() as ctx:
                event = lifecycle.Dispatch(ctx.run)
                dispatched = self._apply(task, pipeline, event, REASON_DISPATCH)
                started = self._start(replace(ctx, task=dispatched), pipeline, executor)
                return [self._applied(dispatched, event), *started]
            case _:
                assert_never(prepared)

    def _prepare(
        self,
        task: Task,
        pipeline: Pipeline,
        stage: StageSpec,
        executor: StageExecutor,
        config: FactoryConfig,
    ) -> StageContext | CannotStart | Deferred:
        try:
            message = self._render(task, pipeline, stage, config)
            e2e = self._e2e_declaration(task, pipeline, stage)
        except StageSetupError as error:
            return CannotStart(str(error))
        run_dir_name = self.store.create_run_dir(task.id, stage.name)
        lease = RunLease(id=lifecycle.next_run_id(task), run_dir=run_dir_name)
        run_dir = self.store.run_dir_path(task.id, run_dir_name)
        ctx = StageContext(task, stage, lease, run_dir, message, config, self.now(), e2e)
        try:
            intent = executor.prepare(ctx)
        except TRANSIENT_ERRORS as error:
            self.store.remove_empty_run_dir(task.id, run_dir_name)
            logger.warning(
                "ide unavailable; dispatch retried next tick",
                extra={
                    "task_id": task.id,
                    "stage": stage.name,
                    "attempt": task.attempt,
                    "reason": str(error),
                },
            )
            return Deferred()
        except PERMANENT_RUN_ERRORS as error:
            self.store.remove_empty_run_dir(task.id, run_dir_name)
            return CannotStart(str(error))
        except Exception:
            self.store.remove_empty_run_dir(task.id, run_dir_name)
            raise
        lease = lease.model_copy(update={"baseline_run_id": intent.baseline_run_id})
        self.store.write_run_file(task.id, lease.run_dir, PROMPT_FILE, message)
        if stage.kind is StageKind.PUBLISH_PR:
            self.store.write_review(task.id, message)
        return replace(ctx, run=lease)

    def _fail_setup(
        self, task: Task, pipeline: Pipeline, stage: StageSpec, config: FactoryConfig, error: str
    ) -> list[AppliedEvent]:
        logger.warning(
            REASON_CANNOT_START,
            extra={
                "task_id": task.id,
                "stage": stage.name,
                "attempt": task.attempt,
                "reason": error,
            },
        )
        event = lifecycle.SetupFailed(
            error=error,
            max_attempts=config.max_attempts_per_stage,
            not_before=self._backoff_end(task, stage.name, config),
        )
        failed = self._apply(task, pipeline, event, REASON_CANNOT_START)
        return [self._applied(failed, event)]

    def _render(
        self, task: Task, pipeline: Pipeline, stage: StageSpec, config: FactoryConfig
    ) -> str:
        match stage.kind:
            case StageKind.AGENT:
                text = self._render_agent_message(task, pipeline, stage, config)
            case StageKind.PUBLISH_PR:
                text = self._render_pr_body(task, pipeline, stage)
            case StageKind.COMMAND | StageKind.REBASE:
                return ""
            case _:
                assert_never(stage.kind)
        return redact(text, self.secrets)

    def _render_agent_message(
        self, task: Task, pipeline: Pipeline, stage: StageSpec, config: FactoryConfig
    ) -> str:
        inputs = PromptInputs(
            task_id=task.id,
            artifacts=self._consumed(task, stage),
            feedback=self.store.read_feedback(task.id, stage.name),
            produces_schema=produces_schema_text(stage),
        )
        try:
            return render_stage_message(
                stage,
                pipeline.prompts[stage.name],
                inputs,
                pipeline.gate_note,
                asks_human=not manager.is_autonomous(config),
            )
        except KeyError as error:
            raise StageSetupError(stage.name, f"prompt input {error} is unavailable") from error

    def _render_pr_body(self, task: Task, pipeline: Pipeline, stage: StageSpec) -> str:
        consumed = [
            self._pr_artifact(task, pipeline, stage, name)
            for name in stage.consumes
            if name != BRIEF
        ]
        artifacts = {artifact.name: artifact_markdown(artifact) for artifact in consumed}
        if BRIEF in stage.consumes:
            artifacts[BRIEF] = self.store.read_brief(task.id)
        inputs = PrBodyInputs(
            task_id=task.id,
            artifacts=artifacts,
            cost_usd=task.cost_usd,
            runs=lifecycle.count_started_runs(self.store.read_journal(task.id)),
            consumed=consumed,
            has_gates=any(candidate.on_fail is not None for candidate in pipeline.stages),
            debt_source=task.source,
        )
        try:
            return render_pr_body(pipeline.prompts[stage.name], inputs)
        except KeyError as error:
            raise StageSetupError(stage.name, f"template input {error} is unavailable") from error

    def _pr_artifact(
        self, task: Task, pipeline: Pipeline, stage: StageSpec, name: str
    ) -> PrArtifact:
        fields = self._artifact_fields(task, stage, name)
        if fields is None:
            raise StageSetupError(stage.name, f"consumed artifact {name} is missing")
        producer = next(
            (c for c in pipeline.stages if c.produces is not None and c.produces.name == name),
            None,
        )
        specs = {} if producer is None or producer.produces is None else producer.produces.fields
        roles = {field: spec.pr for field, spec in specs.items() if spec.pr is not None}
        kind = StageKind.AGENT if producer is None else producer.kind
        return PrArtifact(name=name, kind=kind, fields=fields, roles=roles)

    def _consumed(self, task: Task, stage: StageSpec) -> dict[str, str]:
        return {name: self._consumed_text(task, stage, name) for name in stage.consumes}

    def _consumed_text(self, task: Task, stage: StageSpec, name: str) -> str:
        if name == BRIEF:
            return self.store.read_brief(task.id)
        fields = self._artifact_fields(task, stage, name)
        if fields is None:
            raise StageSetupError(stage.name, f"consumed artifact {name} is missing")
        return artifact_block(fields)

    def _e2e_declaration(
        self, task: Task, pipeline: Pipeline, stage: StageSpec
    ) -> E2eDeclaration | None:
        if not stage.e2e:
            return None
        declaring = {
            candidate.produces.name
            for candidate in pipeline.stages
            if candidate.declares_e2e and candidate.produces is not None
        }
        name = next((consumed for consumed in stage.consumes if consumed in declaring), None)
        if name is None:
            raise StageSetupError(stage.name, ERROR_NO_E2E_ARTIFACT)
        fields = self._artifact_fields(task, stage, name)
        if fields is None:
            raise StageSetupError(stage.name, f"consumed artifact {name} is missing")
        try:
            return E2eDeclaration.from_fields(fields)
        except E2eFieldInvalid as error:
            raise StageSetupError(stage.name, f"consumed artifact {name}: {error}") from error

    def _artifact_fields(
        self, task: Task, stage: StageSpec, name: str
    ) -> Mapping[str, object] | None:
        text = self.store.read_artifact(task.id, name)
        if text is None:
            return None
        try:
            fields = parse_artifact(text)
        except json.JSONDecodeError as error:
            raise StageSetupError(stage.name, f"consumed artifact {name} is not JSON") from error
        if fields is None:
            raise StageSetupError(stage.name, f"consumed artifact {name} is not an object")
        return fields

    def _gate_value(
        self, task: Task, stage: StageSpec, fields: Mapping[str, object]
    ) -> float | None:
        if stage.gate_field is None:
            return None
        sources = [fields]
        for name in stage.consumes:
            consumed = None if name == BRIEF else self._artifact_fields(task, stage, name)
            if consumed is not None:
                sources.append(consumed)
        return gate_value_of(stage, sources)

    def _attempt[T](self, ctx: StageContext, call: Callable[[], T]) -> T | Deferred | RunError:
        try:
            return call()
        except TRANSIENT_ERRORS as error:
            logger.warning(
                "ide unavailable; retried next tick",
                extra={**self._log_extra(ctx), "reason": str(error)},
            )
            return Deferred()
        except PERMANENT_RUN_ERRORS as error:
            logger.warning("run error", extra={**self._log_extra(ctx), "reason": str(error)})
            return RunError(str(error))

    def _start(
        self, ctx: StageContext, pipeline: Pipeline, executor: StageExecutor
    ) -> list[AppliedEvent]:
        started = self._attempt(ctx, lambda: executor.start(ctx))
        match started:
            case Deferred():
                return []
            case RunError(error=error):
                return self._apply_failure(ctx, pipeline, error)
            case Started(run=run, facts=facts):
                sent = (
                    run
                    if run.sent_at is not None
                    else run.model_copy(update={"sent_at": self.now()})
                )
                self._save_progress(ctx.task, pipeline, sent, facts)
                logger.info(
                    "stage dispatched",
                    extra={
                        **self._log_extra(ctx),
                        "thread_id": facts.thread_id or thread_of(ctx.task, sent),
                        "agent_run_id": sent.agent_run_id,
                    },
                )
                return []
            case _:
                assert_never(started)

    def _check_health(
        self,
        ctx: StageContext,
        pipeline: Pipeline,
        executor: StageExecutor,
        usage: RunUsage,
    ) -> list[AppliedEvent]:
        verdict = run_health(ctx.run, ctx.stage.name, ctx.config, ctx.now)
        if verdict.health is RunHealth.HEALTHY:
            return []
        logger.warning(
            "run unhealthy",
            extra={
                **self._log_extra(ctx),
                "health": verdict.health.value,
                "observed_minutes": verdict.observed_minutes,
                "threshold_minutes": verdict.threshold_minutes,
            },
        )
        executor.cancel(ctx)
        return self._apply_failure(
            ctx,
            pipeline,
            unhealthy_error(verdict),
            f"run {verdict.health.value}",
            usage,
            is_stalled=True,
        )

    def _apply_finished(
        self, ctx: StageContext, pipeline: Pipeline, report: StageReport, usage: RunUsage
    ) -> list[AppliedEvent]:
        task, stage, config = ctx.task, ctx.stage, ctx.config
        fields = report_fields(report)
        is_fail = report.outcome is Outcome.FAIL
        event = lifecycle.StageDone(
            run_id=ctx.run.id,
            outcome=report.outcome,
            max_attempts=config.max_attempts_per_stage,
            max_ambiguity=config.auto_gate_max_ambiguity,
            gate_value=self._gate_value(task, stage, fields),
            error=ERROR_STAGE_FAIL.format(stage=stage.name) if is_fail else None,
            not_before=self._retry_not_before(ctx) if is_fail else None,
            cost_usd=usage.cost_usd,
        )
        after = lifecycle.transition(task, event, pipeline)
        self._write_outputs(task, stage, report, fields, after)
        committed = self._commit(
            task,
            after,
            event,
            f"stage done {report.outcome.value}",
            pipeline,
            models=usage.models,
            diff=self._published_diff(task) if stage.kind is StageKind.PUBLISH_PR else None,
        )
        return [self._applied(committed, event)]

    def _write_outputs(
        self,
        task: Task,
        stage: StageSpec,
        report: StageReport,
        fields: Mapping[str, object],
        after: Task,
    ) -> None:
        if report.questions:
            self.store.write_questions(task.id, report.questions)
        if report.outcome is Outcome.OK:
            if stage.produces is not None:
                self.store.write_artifact(
                    task.id, stage.produces.name, report.model_dump_json(indent=2)
                )
            self.store.clear_feedback(task.id, stage.name)
        elif report.outcome is Outcome.FAIL and is_retry_scheduled(after):
            target = stage.on_fail or stage.name
            self.store.write_feedback(task.id, target, failure_feedback(stage.name, fields))

    def _apply_failure(
        self,
        ctx: StageContext,
        pipeline: Pipeline,
        error: str,
        reason: str = REASON_RUN_FAILED,
        usage: RunUsage | None = None,
        is_stalled: bool = False,
    ) -> list[AppliedEvent]:
        task, stage, config = ctx.task, ctx.stage, ctx.config
        usage = usage or no_usage()
        event = lifecycle.RunFailed(
            run_id=ctx.run.id,
            error=error,
            max_attempts=config.max_attempts_per_stage,
            not_before=self._retry_not_before(ctx),
            cost_usd=usage.cost_usd,
            is_stalled=is_stalled,
        )
        after = lifecycle.transition(task, event, pipeline)
        if is_retry_scheduled(after):
            self.store.write_feedback(
                task.id, stage.name, FEEDBACK_ERROR.format(stage=stage.name, error=error)
            )
        committed = self._commit(task, after, event, reason, pipeline, models=usage.models)
        return [self._applied(committed, event)]

    def _retry_not_before(self, ctx: StageContext) -> datetime:
        return self._backoff_end(ctx.task, ctx.stage.name, ctx.config)

    def _backoff_end(self, task: Task, stage_name: str, config: FactoryConfig) -> datetime:
        failures = task.stage_attempts.get(stage_name, 0) + 1
        return backoff_end(config.backoff, failures, self.now())

    def _published_diff(self, task: Task) -> DiffStat | None:
        extra = {"task_id": task.id, "stage": task.stage, "attempt": task.attempt}
        if task.worktree is None or task.base_sha is None:
            logger.warning(
                "diff not recorded", extra={**extra, "reason": "base sha or worktree unknown"}
            )
            return None
        try:
            return self.source_control.diff_stat(task.worktree, task.base_sha)
        except SourceControlError as error:
            logger.warning("diff not recorded", extra={**extra, "reason": str(error)})
            return None

    def _apply(
        self,
        task: Task,
        pipeline: Pipeline,
        event: lifecycle.Event,
        reason: str,
        models: list[str] | None = None,
    ) -> Task:
        return self._commit(
            task, lifecycle.transition(task, event, pipeline), event, reason, pipeline, models
        )

    def _commit(
        self,
        task: Task,
        new: Task,
        event: lifecycle.Event,
        reason: str,
        pipeline: Pipeline,
        models: list[str] | None = None,
        diff: DiffStat | None = None,
    ) -> Task:
        lease = task.run or new.run
        stage = None if task.stage is None else lifecycle.stage_spec(pipeline, task.stage)
        entry = JournalEntry(
            at=self.now(),
            from_stage=task.stage,
            from_status=task.status,
            to_stage=new.stage,
            to_status=new.status,
            reason=reason,
            run_id=lease.id if lease else None,
            cost_usd=event_cost(event),
            runner_sha=self.runner_sha,
            failure=lifecycle.failure_kind(event, stage),
            diff=diff,
            models=models or [],
            event=lifecycle.event_kind(event),
            outcome=event.outcome if isinstance(event, lifecycle.StageDone) else None,
        )
        self.store.save_transition(new, entry)
        self._queue_thread_update(task, new, event, stage)
        logger.info(
            "task transition",
            extra={
                "task_id": new.id,
                "stage": task.stage,
                "thread_id": thread_of(new if new.thread_id else task, lease),
                "from_stage": task.stage,
                "from_status": task.status.value,
                "to_stage": new.stage,
                "to_status": new.status.value,
                "reason": reason,
                "attempt": new.attempt,
                "run_id": entry.run_id,
                "outcome": event.outcome.value if isinstance(event, lifecycle.StageDone) else None,
                "cost_usd": entry.cost_usd,
                "runner_sha": entry.runner_sha,
                "failure": entry.failure.value if entry.failure else None,
                "models": entry.models,
                "not_before": new.not_before.isoformat() if new.not_before else None,
            },
        )
        return new

    def _queue_thread_update(
        self, task: Task, new: Task, event: lifecycle.Event, stage: StageSpec | None
    ) -> None:
        entry = thread_outbox_entry(task, new, event, stage)
        if entry is not None:
            try:
                self._send_replaced_organize(entry)
                self.store.queue_thread_update(entry)
            except OSError as error:
                logger.warning(
                    "thread update not queued",
                    extra={
                        "task_id": entry.task_id,
                        "thread_id": entry.thread_id,
                        "reason": str(error),
                    },
                )
        self._queue_session_archive(task, new)

    def _queue_session_archive(self, task: Task, new: Task) -> None:
        entry = session_archive_entry(task, new)
        if entry is None:
            return
        try:
            self.store.queue_thread_update(entry)
        except OSError as error:
            logger.warning(
                "thread update not queued",
                extra={
                    "task_id": entry.task_id,
                    "thread_id": entry.thread_id,
                    "reason": str(error),
                },
            )
            return
        logger.info(
            "session thread archive queued",
            extra={
                "task_id": entry.task_id,
                "thread_id": entry.thread_id,
                "stage": task.stage,
                "attempt": task.attempt,
                "run_id": task.run.id if task.run else None,
            },
        )

    def _flush_thread_updates(self) -> None:
        try:
            entries = self.store.thread_updates()
        except OSError as error:
            logger.warning(
                "thread status update failed", extra={"action": "list", "reason": str(error)}
            )
            return
        for entry in entries:
            self._flush_thread_update(entry)

    def _send_replaced_organize(self, entry: ThreadOutboxEntry) -> None:
        # A settle or mark_unread replaced by a plain rename would be lost; send it now,
        # before the next stage's message, as the per-transition hook did (L29).
        if entry.organize is not None:
            return
        pending = self.store.thread_update(entry.task_id)
        if pending is not None and pending.organize in (Organize.SETTLE, Organize.MARK_UNREAD):
            self._flush_thread_update(pending)

    def _flush_thread_update(self, entry: ThreadOutboxEntry) -> None:
        try:
            self._send_thread_update(entry)
        except AssertionError:
            raise
        except Exception as error:
            reason = f"{type(error).__name__}: {error}"
            logger.warning(
                "thread status update failed",
                extra=thread_log_extra(entry, action="flush", reason=reason),
            )

    def _send_thread_update(self, entry: ThreadOutboxEntry) -> None:
        self._thread_call(
            entry, "rename", partial(self.ide.rename_thread, entry.thread_id, entry.title)
        )
        organize = entry.organize
        if organize is None:
            self.store.drop_thread_update(entry)
            return
        failure = self._thread_call(
            entry, organize.value, partial(self.ide.organize_thread, entry.thread_id, organize)
        )
        if organize is not Organize.ARCHIVE:
            self.store.drop_thread_update(entry)
        elif failure is None:
            self.store.drop_thread_update(entry)
            logger.info("thread archived", extra=thread_log_extra(entry))
        else:
            self._keep_or_abandon_archive(entry, failure)

    def _thread_call(
        self, entry: ThreadOutboxEntry, action: str, call: Callable[[], None]
    ) -> str | None:
        try:
            call()
        except (AgentIDEError, OSError) as error:
            if isinstance(error, ThreadNotFound) and action == Organize.ARCHIVE.value:
                logger.info("thread already gone", extra=thread_log_extra(entry, action=action))
                return None
            reason = redact(str(error), self.secrets)
            logger.warning(
                "thread status update failed",
                extra=thread_log_extra(entry, action=action, reason=reason),
            )
            return reason
        return None

    def _keep_or_abandon_archive(self, entry: ThreadOutboxEntry, reason: str) -> None:
        attempts = entry.attempts + 1
        if attempts >= THREAD_ARCHIVE_MAX_ATTEMPTS:
            self.store.drop_thread_update(entry)
            logger.warning("thread archive abandoned", extra=thread_log_extra(entry, reason=reason))
            return
        self.store.save_thread_update(
            entry.model_copy(update={"attempts": attempts, "last_error": reason})
        )

    def _applied(self, new: Task, event: lifecycle.Event) -> AppliedEvent:
        position = lifecycle.describe_position(new.stage, new.status)
        return AppliedEvent(new.id, lifecycle.event_kind(event), position)

    def _save_progress(
        self, task: Task, pipeline: Pipeline, run: RunLease, facts: RunFacts
    ) -> Task:
        progressed = lifecycle.transition(task, lifecycle.RunProgress(run.id, run, facts), pipeline)
        if progressed != task:
            self.store.save_task(progressed)
            logger.info("run progress saved", extra=self._log_extra_of(task, run.id))
        return progressed

    def _log_extra(self, ctx: StageContext) -> dict[str, str | int | None]:
        return {
            "task_id": ctx.task.id,
            "stage": ctx.stage.name,
            "attempt": ctx.task.attempt,
            "run_id": ctx.run.id,
        }

    def _log_extra_of(self, task: Task, run_id: str) -> dict[str, str | int | None]:
        return {"task_id": task.id, "stage": task.stage, "attempt": task.attempt, "run_id": run_id}
