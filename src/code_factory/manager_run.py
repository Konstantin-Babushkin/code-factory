import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path

from pydantic import ValidationError

from code_factory import lifecycle
from code_factory.health import day_start, is_over_day_budget
from code_factory.manager import (
    PRECEDENT_LIMIT,
    Action,
    Candidate,
    CandidateKind,
    ClosedRecord,
    DecisionRecord,
    Hold,
    HumanOutcomeRecord,
    ManagerRecord,
    ManagerVerdict,
    Soul,
    VerdictKind,
    applied_turns,
    assemble_soul,
    find_candidate,
    hold_for,
    next_action,
    settle_verdict,
)
from code_factory.manager_store import (
    ManagerFileUnreadableError,
    ManagerRun,
    ManagerStore,
    StartFailure,
)
from code_factory.models import (
    FactoryConfig,
    FieldType,
    JournalEntry,
    ManagerMode,
    Organize,
    Pipeline,
    Task,
    ThreadSpec,
    ThreadState,
    session_title,
)
from code_factory.operations import Actor, Operations
from code_factory.pipeline import read_prompt
from code_factory.ports import (
    AgentIDE,
    AgentIDEError,
    AgentIDEOutcomeUnknown,
    AgentIDEUnavailable,
    SourceControl,
    SourceControlError,
    ThreadBranchTaken,
    ThreadLookupUncertain,
    ThreadNotFound,
    ThreadOnWrongBranch,
)
from code_factory.render import (
    VERDICT_COMMAND,
    ManagerPromptInputs,
    answer_blocks,
    manager_prompt,
    reject_note_blocks,
)
from code_factory.reports import report_model_for
from code_factory.stages.agent_run import TurnState, has_open_request, is_settled, turn_state
from code_factory.stages.branches import checked_session_branch
from code_factory.task_store import (
    LockHeldError,
    StoreError,
    TaskNotFoundError,
    TaskStore,
    TaskUnreadableError,
)
from code_factory.usage_pause import active_pause_until

logger = logging.getLogger(__name__)

FLOOR_PROMPT = "manager_floor.md"
DECIDE_PROMPT = "manager_decide.md"
MANAGER_LABEL = "manager"
RUN_DIR_PREFIX = "mgr-"

ERROR_THREAD_GONE = "manager thread not found"
ERROR_RUN_FAILED = "manager run failed"
ERROR_WAITING = "manager waits for input in its thread"
ERROR_TIMED_OUT = "manager run passed its timeout of {minutes} minutes"
ERROR_NO_VERDICT = "no verdict after one nudge"
NEEDS_HUMAN_REASON = "needs_human is never decided by the manager"
MOVED_ON_REASON = "recorded after the task moved on"
START_FAILED_REASON = "manager thread could not start: {error}"
START_EXHAUSTED_REASON = "manager thread could not start after {attempts} attempts: {error}"
START_RECORD_UNREADABLE_REASON = (
    "manager thread could not start; its attempt record is unreadable: {error}"
)
MAX_START_ATTEMPTS = 3
TRANSIENT_START_ERRORS = (AgentIDEUnavailable, AgentIDEOutcomeUnknown, ThreadLookupUncertain)
# A task file the prompt needs may be mid-write or briefly unreadable: retried, then escalated.
RETRIED_START_ERRORS = (*TRANSIENT_START_ERRORS, StoreError)
MISSING_START_INPUT = "{missing} is not set"
SOUL_CHANGED_REASON = "soul changed since the shadow verdict"
OPEN_QUESTION_REASON = "an open question in the agent thread; answer it there"
MAX_INLINED_FILE_CHARS = 20_000
# ponytail: polls a non-blocking flock; tick holds it ~5-10 s, so 30 s rides out one tick.
APPLY_LOCK_WAIT_SECONDS = 30
APPLY_LOCK_POLL_SECONDS = 1.0
INLINED_FILE_SUFFIX = "_text"
TRUNCATED_MARK = "[truncated at {limit} chars]"
NOT_INLINED_NOTE = "[{field} not inlined: {detail}. Escalate if the decision needs it.]"
NUDGE_TEXT = (
    "Your last turn ended without a verdict. Write the verdict JSON file, then run:\n\n{command}"
)

HUMAN_OUTCOMES = {
    lifecycle.event_kind(lifecycle.Approve()): VerdictKind.APPROVE,
    lifecycle.event_kind(lifecycle.Reject()): VerdictKind.REJECT,
}

type LogExtra = dict[str, str | int | bool | None]


class PromptMissingError(Exception):
    def __init__(self, name: str) -> None:
        super().__init__(f"shipped prompt {name} is missing; reinstall code-factory")
        self.name = name


@dataclass(frozen=True)
class ManagerReport:
    started: list[str] = field(default_factory=list)
    settled: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AdvanceContext:
    config: FactoryConfig
    soul: Soul
    hold: Hold


@dataclass(frozen=True)
class DecisionContext:
    task: Task
    candidate: Candidate
    config: FactoryConfig
    mode: ManagerMode
    soul: Soul
    is_current: bool = True


@dataclass(frozen=True)
class SettledVerdict:
    verdict: ManagerVerdict
    forced_reason: str | None
    thread_id: str | None
    soul_hash: str


class ApplyOutcome(StrEnum):
    APPLIED = "applied"
    NOT_APPLIED = "not_applied"
    REFUSED = "refused"
    LOCKED = "locked"
    THREAD_UNREADABLE = "thread_unreadable"


RETRIED_APPLY_OUTCOMES = frozenset({ApplyOutcome.LOCKED, ApplyOutcome.THREAD_UNREADABLE})


class PollStepKind(StrEnum):
    WAIT = "wait"
    SETTLE = "settle"
    NUDGE = "nudge"
    FAIL = "fail"


@dataclass(frozen=True)
class PollStep:
    kind: PollStepKind
    failure: str | None = None


def manager_branch(task_branch: str, journal_len: int) -> str:
    return f"{task_branch}-{RUN_DIR_PREFIX}{journal_len}"


def manager_nudge(tasks_dir: Path, decision_id: str) -> str:
    command = VERDICT_COMMAND.format(tasks_dir=tasks_dir, decision_id=decision_id)
    return NUDGE_TEXT.format(command=command)


def poll_step(
    run: ManagerRun, state: ThreadState, has_verdict: bool, now: datetime, timeout: timedelta
) -> PollStep:
    if has_verdict and is_settled(state):
        return PollStep(PollStepKind.SETTLE)
    if now - run.started_at > timeout:
        minutes = int(timeout.total_seconds() // 60)
        return PollStep(PollStepKind.FAIL, ERROR_TIMED_OUT.format(minutes=minutes))
    agent_run_id = run.agent_run_id or state.latest_run_id
    if agent_run_id is None:
        return PollStep(PollStepKind.WAIT)
    match turn_state(state, agent_run_id):
        case TurnState.NOT_STARTED | TurnState.BUSY:
            return PollStep(PollStepKind.WAIT)
        case TurnState.FAILED:
            return PollStep(PollStepKind.FAIL, ERROR_RUN_FAILED)
        case TurnState.WAITING:
            return PollStep(PollStepKind.FAIL, ERROR_WAITING)
        case TurnState.FINISHED:
            if run.nudged:
                return PollStep(PollStepKind.FAIL, ERROR_NO_VERDICT)
            return PollStep(PollStepKind.NUDGE)


def is_applicable(work: DecisionContext, verdict: ManagerVerdict) -> bool:
    return (
        work.is_current
        and work.mode is ManagerMode.AUTONOMOUS
        and verdict.verdict is not VerdictKind.ESCALATE
    )


def open_question_escalation(settled: SettledVerdict) -> SettledVerdict:
    said = settled.verdict
    reason = f"{OPEN_QUESTION_REASON}; manager said {said.verdict}: {said.reason}"
    return replace(settled, verdict=escalation(reason), forced_reason=OPEN_QUESTION_REASON)


def is_start_exhausted(attempts: int) -> bool:
    return attempts >= MAX_START_ATTEMPTS


def moved_on(forced_reason: str | None) -> str:
    return MOVED_ON_REASON if forced_reason is None else f"{forced_reason}; {MOVED_ON_REASON}"


def has_decision(records: Sequence[ManagerRecord], decision_id: str) -> bool:
    return any(
        isinstance(record, DecisionRecord) and record.decision_id == decision_id
        for record in records
    )


def was_at_gate(journal: Sequence[JournalEntry], journal_len: int) -> bool:
    return 0 < journal_len <= len(journal) and lifecycle.enters_waiting(journal[journal_len - 1])


def human_outcome(
    journal: Sequence[JournalEntry], journal_len: int, stage: str
) -> VerdictKind | None:
    # Only a gate decision can get an approve or reject, and only within its own gate visit.
    if not was_at_gate(journal, journal_len):
        return None
    for entry in journal[journal_len:]:
        outcome = HUMAN_OUTCOMES.get(entry.event or "")
        if outcome is not None and entry.from_stage == stage:
            return None if entry.reason.startswith(f"{Actor.MANAGER.value} ") else outcome
        if not lifecycle.stays_at_gate(entry, stage):
            return None
    return None


@dataclass(frozen=True)
class Closure:
    reason: str


TASK_GONE = Closure("task directory gone")
TASK_FINISHED_REASON = "task {status}"


def decision_resolution(
    journal: Sequence[JournalEntry], journal_len: int, stage: str, task: Task
) -> VerdictKind | Closure | None:
    outcome = human_outcome(journal, journal_len, stage)
    if outcome is not None:
        return outcome
    if lifecycle.is_finished(task):
        return Closure(TASK_FINISHED_REASON.format(status=task.status.value))
    return None


def escalation(reason: str) -> ManagerVerdict:
    return ManagerVerdict(verdict=VerdictKind.ESCALATE, reason=reason)


def latest_decision(records: Sequence[ManagerRecord], decision_id: str) -> DecisionRecord:
    matching = [
        record
        for record in records
        if isinstance(record, DecisionRecord) and record.decision_id == decision_id
    ]
    assert matching, "APPLY_STORED is only chosen with a stored decision"
    return matching[-1]


def shipped_prompt(name: str, template_dirs: Sequence[Path]) -> str:
    text = read_prompt(name, template_dirs)
    if text is None:
        raise PromptMissingError(name)
    return text


def capped(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n{TRUNCATED_MARK.format(limit=limit)}"


def reported_paths(pipeline: Pipeline, artifacts: Mapping[str, str]) -> dict[str, Path]:
    paths: dict[str, Path] = {}
    for stage in pipeline.stages:
        produces = stage.produces
        if produces is None or produces.name not in artifacts:
            continue
        names = [name for name, spec in produces.fields.items() if spec.type is FieldType.PATH]
        try:
            report = report_model_for(stage).model_validate_json(artifacts[produces.name])
        except ValidationError:
            continue
        for name in names:
            value: Path | None = getattr(report, name)
            if value is not None:
                paths[name] = value
    return paths


def _log_extra(work: DecisionContext) -> LogExtra:
    return {
        "task_id": work.task.id,
        "decision_id": work.candidate.decision_id,
        "stage": work.candidate.stage,
        "kind": work.candidate.kind.value,
        "mode": work.mode.value,
        "attempt": work.task.attempt,
    }


class ManagerRunner:
    def __init__(
        self,
        store: TaskStore,
        manager_store: ManagerStore,
        operations: Operations,
        ide: AgentIDE,
        source_control: SourceControl,
        now: Callable[[], datetime],
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.store = store
        self.manager_store = manager_store
        self.operations = operations
        self.ide = ide
        self.source_control = source_control
        self.now = now
        self.sleep = sleep

    def advance(self, config: FactoryConfig) -> ManagerReport:
        report = ManagerReport()
        if config.manager is None:
            return report
        hold = self._hold(config)
        if hold is Hold.STOPPED:
            logger.info("manager stopped", extra={"reason": "STOP present"})
            return report
        context = AdvanceContext(config, self._soul(), hold)
        self._record_human_outcomes()
        for decision_id in self.manager_store.list_run_ids():
            self._sweep_isolated(decision_id, context, report)
        loaded = self.store.load_tasks()
        for task in loaded.tasks:
            self._advance_isolated(task, loaded.pipelines[task.id], context, report)
        return report

    def _hold(self, config: FactoryConfig) -> Hold:
        is_stopped = self.store.is_stopped()
        pause_end = active_pause_until(self.store, config.usage_limit.pause_minutes, self.now())
        is_day_over_budget = is_over_day_budget(self._day_spend_usd(), config)
        hold = hold_for(is_stopped, pause_end is not None, is_day_over_budget)
        if hold is Hold.NEW_RUNS_PAUSED:
            reason = "usage limit pause" if pause_end is not None else "daily budget reached"
            logger.info("manager new runs skipped", extra={"reason": reason})
        return hold

    def _day_spend_usd(self) -> float:
        try:
            spend = self.store.read_day_spend()
        except TaskUnreadableError as error:
            logger.warning("day spend unreadable", extra={"reason": error.detail})
            return 0.0
        if spend is None or spend.day != day_start(self.now()).date():
            return 0.0
        return spend.usd

    def _soul(self) -> Soul:
        global_soul = self.manager_store.read_global_soul()
        floor = shipped_prompt(FLOOR_PROMPT, ())
        return assemble_soul(floor, global_soul, self.manager_store.read_project_soul())

    def _advance_isolated(
        self,
        task: Task,
        pipeline: Pipeline,
        context: AdvanceContext,
        report: ManagerReport,
    ) -> None:
        # One broken task must not stop the manager deciding the others.
        try:
            self._advance_task(task, pipeline, context, report)
        except AssertionError:
            raise
        except Exception as error:
            logger.exception(
                "manager task failed",
                extra={"task_id": task.id, "reason": type(error).__name__},
            )

    def _sweep_isolated(
        self, decision_id: str, context: AdvanceContext, report: ManagerReport
    ) -> None:
        # One broken run must not stop the sweep of the others.
        try:
            self._sweep_run(decision_id, context, report)
        except AssertionError:
            raise
        except Exception as error:
            logger.exception(
                "manager run sweep failed",
                extra={"decision_id": decision_id, "reason": type(error).__name__},
            )

    def _sweep_run(self, decision_id: str, context: AdvanceContext, report: ManagerReport) -> None:
        run = self.manager_store.read_run(decision_id)
        assert run is not None, "list_run_ids names only directories holding a run record"
        if run.is_released:
            return
        work = self._run_context(run, context.config, context.soul)
        if has_decision(self.manager_store.read_records(), decision_id):
            self._release(work, run, self._worktree_of(run))
            return
        self._poll(work, run, context.hold, report)

    def _run_context(self, run: ManagerRun, config: FactoryConfig, soul: Soul) -> DecisionContext:
        assert config.manager is not None, "advance returns early without a manager section"
        pinned = self.store.load_pinned(run.task_id)
        journal = self.store.read_journal(run.task_id)
        current = find_candidate(pinned.task, pinned.pipeline, journal)
        candidate = Candidate(
            task_id=run.task_id, stage=run.stage, kind=run.kind, journal_len=run.journal_len
        )
        is_current = current is not None and current.decision_id == run.decision_id
        return DecisionContext(
            pinned.task, candidate, config, config.manager.mode, soul, is_current
        )

    def _worktree_of(self, run: ManagerRun) -> Path | None:
        try:
            return self.ide.show(run.thread_id).worktree_path
        except ThreadNotFound:
            return None

    def _advance_task(
        self,
        task: Task,
        pipeline: Pipeline,
        context: AdvanceContext,
        report: ManagerReport,
    ) -> None:
        config = context.config
        assert config.manager is not None, "advance returns early without a manager section"
        candidate = find_candidate(task, pipeline, self.store.read_journal(task.id))
        if candidate is None:
            return
        work = DecisionContext(task, candidate, config, config.manager.mode, context.soul)
        records = self.manager_store.read_records()
        match next_action(records, candidate, work.mode):
            case Action.NONE:
                return
            case Action.APPLY_STORED:
                self._apply_stored(work, records, report)
            case Action.RUN:
                self._run(work, context.hold, report)

    def _run(self, work: DecisionContext, hold: Hold, report: ManagerReport) -> None:
        if work.candidate.kind is CandidateKind.NEEDS_HUMAN:
            self._escalate_now(work, NEEDS_HUMAN_REASON, report)
            return
        if hold is Hold.NEW_RUNS_PAUSED:
            return
        if self.manager_store.read_run(work.candidate.decision_id) is None:
            self._start(work, report)

    def _escalate_now(self, work: DecisionContext, reason: str, report: ManagerReport) -> None:
        self._conclude(work, SettledVerdict(escalation(reason), reason, None, work.soul.hash))
        report.settled.append(work.candidate.decision_id)

    def _start(self, work: DecisionContext, report: ManagerReport) -> None:
        decision_id = work.candidate.decision_id
        checkout = work.config.target.checkout
        task_branch = work.task.branch
        if task_branch is None or checkout is None:
            missing = "task branch" if task_branch is None else "target.checkout"
            logger.warning(
                "manager thread start refused", extra={**_log_extra(work), "reason": missing}
            )
            error = MISSING_START_INPUT.format(missing=missing)
            self._escalate_now(work, START_FAILED_REASON.format(error=error), report)
            return
        branch = manager_branch(task_branch, work.candidate.journal_len)
        try:
            thread_id, agent_run_id = self._open_thread(work, checkout, branch)
        except RETRIED_START_ERRORS as error:
            self._start_failed(work, error, report)
            return
        except (AgentIDEError, PromptMissingError) as error:
            logger.warning(
                "manager thread start refused",
                extra={**_log_extra(work), "reason": type(error).__name__},
            )
            self._escalate_now(work, START_FAILED_REASON.format(error=error), report)
            return
        self.manager_store.write_run(
            ManagerRun(
                decision_id=decision_id,
                task_id=work.task.id,
                stage=work.candidate.stage,
                kind=work.candidate.kind,
                journal_len=work.candidate.journal_len,
                branch=branch,
                thread_id=thread_id,
                agent_run_id=agent_run_id,
                started_at=self.now(),
            )
        )
        report.started.append(decision_id)

    def _start_failed(
        self, work: DecisionContext, error: AgentIDEError | StoreError, report: ManagerReport
    ) -> None:
        decision_id = work.candidate.decision_id
        try:
            previous = self.manager_store.read_start_failure(decision_id)
        except ManagerFileUnreadableError as unreadable:
            # Without a readable count the retries are unbounded: escalate as if exhausted.
            logger.warning(
                "manager start record unreadable; escalating",
                extra={
                    **_log_extra(work),
                    "path": str(unreadable.path),
                    "reason": unreadable.detail,
                },
            )
            reason = START_RECORD_UNREADABLE_REASON.format(error=unreadable)
            self._escalate_now(work, reason, report)
            return
        attempts = (previous.attempts if previous else 0) + 1
        failure = StartFailure(attempts=attempts, last_error=str(error), at=self.now())
        self.manager_store.write_start_failure(decision_id, failure)
        extra = {**_log_extra(work), "count": attempts, "reason": type(error).__name__}
        if not is_start_exhausted(attempts):
            logger.warning("manager thread start failed; retry next advance", extra=extra)
            report.skipped.append(decision_id)
            return
        logger.warning("manager thread start failed; attempts exhausted", extra=extra)
        reason = START_EXHAUSTED_REASON.format(attempts=attempts, error=error)
        self._escalate_now(work, reason, report)

    def _open_thread(
        self, work: DecisionContext, checkout: Path, branch: str
    ) -> tuple[str, str | None]:
        assert work.task.branch is not None, "_start escalates a task without a branch"
        found = self.ide.find_thread(checkout, branch, work.task.id)
        if found is not None:
            return self._adopt(work, found, branch)
        spec = ThreadSpec(
            title=session_title(
                work.task.id,
                f"{MANAGER_LABEL} {work.candidate.stage} {work.candidate.kind.value}",
                work.task.title,
            ),
            worktree_base=work.task.branch,
            branch=branch,
            task_id=work.task.id,
            agent=work.config.manager_agent,
        )
        try:
            started = self.ide.start_thread(checkout, self._prompt(work), spec)
        except ThreadBranchTaken as taken:
            return self._adopt(work, taken.thread_id, branch)
        logger.info(
            "manager thread started",
            extra={**_log_extra(work), "thread_id": started.thread_id, "branch": branch},
        )
        return started.thread_id, started.run_id

    def _adopt(self, work: DecisionContext, thread_id: str, branch: str) -> tuple[str, str | None]:
        state = self.ide.show(thread_id)
        if state.branch != branch:
            raise ThreadOnWrongBranch(thread_id, state.branch, branch)
        logger.info(
            "manager thread adopted",
            extra={**_log_extra(work), "thread_id": thread_id, "branch": branch},
        )
        return thread_id, state.latest_run_id

    def _prompt(self, work: DecisionContext) -> str:
        inputs = ManagerPromptInputs(
            decision_id=work.candidate.decision_id,
            task_id=work.task.id,
            stage=work.candidate.stage,
            kind=work.candidate.kind,
            soul=work.soul.text,
            artifacts=self._artifacts(work.task.id),
            precedents=self._precedents(),
            tasks_dir=self.store.tasks_dir.absolute(),
        )
        return manager_prompt(shipped_prompt(DECIDE_PROMPT, self.store.template_dirs), inputs)

    def _artifacts(self, task_id: str) -> dict[str, str]:
        artifacts = {"brief": self.store.read_brief(task_id)}
        stage_artifacts = self.store.read_all_artifacts(task_id)
        artifacts.update(stage_artifacts)
        pipeline = self.store.load_pinned(task_id).pipeline
        for name, path in reported_paths(pipeline, stage_artifacts).items():
            artifacts[f"{name}{INLINED_FILE_SUFFIX}"] = self._inlined_file(task_id, name, path)
        questions = self.store.read_questions(task_id)
        if questions is not None:
            artifacts["questions"] = questions
        return artifacts

    def _inlined_file(self, task_id: str, name: str, path: Path) -> str:
        try:
            text = self.store.read_file_in_task(task_id, path)
        except TaskUnreadableError as error:
            logger.warning(
                "manager file not inlined",
                extra={"task_id": task_id, "source": name, "reason": error.detail},
            )
            return NOT_INLINED_NOTE.format(field=name, detail=error.detail)
        return capped(text, MAX_INLINED_FILE_CHARS)

    def _precedents(self) -> list[str]:
        tasks = self.store.load_tasks().tasks
        newest_first = sorted(tasks, key=lambda task: (task.created_at, task.id), reverse=True)
        precedents: list[str] = []
        for task in newest_first:
            precedents.extend(reversed(reject_note_blocks(self.store.read_brief(task.id))))
            precedents.extend(reversed(answer_blocks(self.store.read_answers(task.id) or "")))
            if len(precedents) >= PRECEDENT_LIMIT:
                break
        return precedents[:PRECEDENT_LIMIT]

    def _poll(
        self, work: DecisionContext, run: ManagerRun, hold: Hold, report: ManagerReport
    ) -> None:
        try:
            state = self.ide.show(run.thread_id)
        except ThreadNotFound:
            self._fail(work, run, None, ERROR_THREAD_GONE, report)
            return
        verdict = self.manager_store.read_verdict(work.candidate.decision_id)
        assert work.config.manager is not None, "advance returns early without a manager section"
        timeout = timedelta(minutes=work.config.manager.timeout_minutes)
        step = poll_step(run, state, verdict is not None, self.now(), timeout)
        match step.kind:
            case PollStepKind.WAIT:
                return
            case PollStepKind.SETTLE:
                assert verdict is not None, "poll_step settles only with a verdict"
                self._settle_run(work, run, state, verdict, report)
            case PollStepKind.NUDGE:
                if hold is Hold.NEW_RUNS_PAUSED:
                    logger.info(
                        "manager nudge skipped",
                        extra={**_log_extra(work), "reason": "new runs paused"},
                    )
                    return
                self._nudge(work, run)
            case PollStepKind.FAIL:
                assert step.failure is not None, "a failed poll step carries its reason"
                self._fail(work, run, state.worktree_path, step.failure, report)

    def _nudge(self, work: DecisionContext, run: ManagerRun) -> None:
        nudge = manager_nudge(self.store.tasks_dir.absolute(), work.candidate.decision_id)
        receipt = self.ide.send(run.thread_id, nudge)
        self.manager_store.write_run(
            run.model_copy(update={"agent_run_id": receipt.run_id, "nudged": True})
        )
        logger.info(
            "manager nudge sent",
            extra={**_log_extra(work), "thread_id": run.thread_id, "agent_run_id": receipt.run_id},
        )

    def _settle_run(
        self,
        work: DecisionContext,
        run: ManagerRun,
        state: ThreadState,
        verdict: ManagerVerdict,
        report: ManagerReport,
    ) -> None:
        settled = self._settle(work, verdict, run.thread_id, work.soul.hash)
        if not self._conclude(work, settled):
            report.skipped.append(work.candidate.decision_id)
            return
        self._release(work, run, state.worktree_path)
        report.settled.append(work.candidate.decision_id)

    def _fail(
        self,
        work: DecisionContext,
        run: ManagerRun,
        worktree: Path | None,
        failure: str,
        report: ManagerReport,
    ) -> None:
        logger.warning(
            "manager run failed",
            extra={**_log_extra(work), "thread_id": run.thread_id, "reason": failure},
        )
        self._conclude(
            work, SettledVerdict(escalation(failure), failure, run.thread_id, work.soul.hash)
        )
        self._release(work, run, worktree)
        report.settled.append(work.candidate.decision_id)

    def _apply_stored(
        self, work: DecisionContext, records: Sequence[ManagerRecord], report: ManagerReport
    ) -> None:
        stored = latest_decision(records, work.candidate.decision_id)
        if stored.soul_hash == work.soul.hash:
            settled = self._settle(work, stored.verdict, stored.thread_id, stored.soul_hash)
        else:
            logger.warning(
                "manager stored verdict not applied",
                extra={**_log_extra(work), "reason": SOUL_CHANGED_REASON},
            )
            settled = SettledVerdict(
                escalation(SOUL_CHANGED_REASON),
                SOUL_CHANGED_REASON,
                stored.thread_id,
                work.soul.hash,
            )
        if self._conclude(work, settled):
            report.settled.append(work.candidate.decision_id)
        else:
            report.skipped.append(work.candidate.decision_id)

    def _settle(
        self,
        work: DecisionContext,
        verdict: ManagerVerdict,
        thread_id: str | None,
        soul_hash: str,
    ) -> SettledVerdict:
        turns = applied_turns(self.manager_store.read_records(), work.task.id, work.candidate.stage)
        settled, forced_reason = settle_verdict(verdict, work.candidate, turns)
        return SettledVerdict(settled, forced_reason, thread_id, soul_hash)

    def _conclude(self, work: DecisionContext, settled: SettledVerdict) -> bool:
        if not work.is_current:
            settled = replace(settled, forced_reason=moved_on(settled.forced_reason))
        outcome = ApplyOutcome.NOT_APPLIED
        if is_applicable(work, settled.verdict):
            settled, outcome = self._apply_unless_asked(work, settled)
        if outcome in RETRIED_APPLY_OUTCOMES:
            return False
        self._append_decision(work, settled, is_applied=outcome is ApplyOutcome.APPLIED)
        return True

    def _apply_unless_asked(
        self, work: DecisionContext, settled: SettledVerdict
    ) -> tuple[SettledVerdict, ApplyOutcome]:
        extra = {**_log_extra(work), "thread_id": work.task.thread_id}
        try:
            is_asking = self._is_agent_asking(work.task)
        except AgentIDEError as error:
            logger.warning(
                "manager apply deferred: agent thread unreadable",
                extra={**extra, "reason": type(error).__name__},
            )
            return settled, ApplyOutcome.THREAD_UNREADABLE
        if is_asking:
            logger.warning(
                "manager apply refused: open question in the agent thread",
                extra={**extra, "verdict": settled.verdict.verdict.value},
            )
            return open_question_escalation(settled), ApplyOutcome.NOT_APPLIED
        return settled, self._apply(work, settled.verdict)

    def _is_agent_asking(self, task: Task) -> bool:
        if task.thread_id is None:
            return False
        try:
            state = self.ide.show(task.thread_id)
        except ThreadNotFound:
            return False
        return has_open_request(state)

    def _apply(self, work: DecisionContext, verdict: ManagerVerdict) -> ApplyOutcome:
        extra = {**_log_extra(work), "verdict": verdict.verdict.value}
        try:
            self._call_operation_when_unlocked(work.task.id, verdict, extra)
        except LockHeldError:
            logger.info("manager apply deferred: tick holds the lock", extra=extra)
            return ApplyOutcome.LOCKED
        except lifecycle.IllegalTransitionError:
            logger.warning("manager apply refused: the task moved on", extra=extra)
            return ApplyOutcome.REFUSED
        logger.info("manager verdict applied", extra=extra)
        return ApplyOutcome.APPLIED

    def _call_operation_when_unlocked(
        self, task_id: str, verdict: ManagerVerdict, extra: LogExtra
    ) -> None:
        polls = int(APPLY_LOCK_WAIT_SECONDS / APPLY_LOCK_POLL_SECONDS)
        for waited_polls in range(polls):
            try:
                self._call_operation(task_id, verdict)
            except LockHeldError:
                self.sleep(APPLY_LOCK_POLL_SECONDS)
                continue
            if waited_polls:
                logger.info(
                    "manager apply waited for the lock", extra={**extra, "count": waited_polls}
                )
            return
        self._call_operation(task_id, verdict)

    def _call_operation(self, task_id: str, verdict: ManagerVerdict) -> None:
        assert verdict.verdict is not VerdictKind.ESCALATE, "an escalation is never applied"
        match verdict.verdict:
            case VerdictKind.APPROVE:
                self.operations.approve(task_id, actor=Actor.MANAGER)
            case VerdictKind.REJECT:
                assert verdict.reject_notes is not None, "ManagerVerdict requires reject_notes"
                self.operations.reject(
                    task_id, verdict.reject_notes, needs_respec=False, actor=Actor.MANAGER
                )
            case VerdictKind.ANSWER:
                assert verdict.answer_text is not None, "ManagerVerdict requires answer_text"
                self.operations.answer(task_id, verdict.answer_text, actor=Actor.MANAGER)

    def _append_decision(
        self, work: DecisionContext, settled: SettledVerdict, is_applied: bool
    ) -> None:
        self.manager_store.append_record(
            DecisionRecord(
                kind="decision",
                decision_id=work.candidate.decision_id,
                task_id=work.task.id,
                stage=work.candidate.stage,
                journal_len=work.candidate.journal_len,
                mode=work.mode,
                verdict=settled.verdict,
                soul_hash=settled.soul_hash,
                thread_id=settled.thread_id,
                is_applied=is_applied,
                forced_reason=settled.forced_reason,
                at=self.now(),
            )
        )
        logger.info(
            "manager decision recorded",
            extra={
                **_log_extra(work),
                "verdict": settled.verdict.verdict.value,
                "is_applied": is_applied,
                "forced_reason": settled.forced_reason,
                "thread_id": settled.thread_id,
            },
        )

    def _release(self, work: DecisionContext, run: ManagerRun, worktree: Path | None) -> None:
        extra = {**_log_extra(work), "branch": run.branch, "path": str(worktree)}
        checkout = work.config.target.checkout
        if checkout is None or worktree is None:
            logger.warning("manager worktree left behind", extra=extra)
        else:
            self._remove_worktree(work, run, checkout, worktree)
        self._archive_thread(work, run)
        # Released even when the removal failed: one attempt, then log, never a zombie retry.
        self.manager_store.write_run(run.model_copy(update={"is_released": True}))

    def _archive_thread(self, work: DecisionContext, run: ManagerRun) -> None:
        extra = {**_log_extra(work), "thread_id": run.thread_id}
        try:
            self.ide.organize_thread(run.thread_id, Organize.ARCHIVE)
        except ThreadNotFound:
            logger.info("manager thread already gone", extra=extra)
        except AgentIDEError as error:
            logger.warning(
                "manager thread left open", extra={**extra, "reason": type(error).__name__}
            )
        else:
            logger.info("manager thread archived", extra=extra)

    def _remove_worktree(
        self, work: DecisionContext, run: ManagerRun, checkout: Path, worktree: Path
    ) -> None:
        extra = {**_log_extra(work), "branch": run.branch, "path": str(worktree)}
        try:
            run_dir = f"{RUN_DIR_PREFIX}{work.candidate.journal_len}"
            checked_session_branch(work.task, run_dir, run.branch)
            self.source_control.clean_up(checkout, worktree, run.branch)
        except SourceControlError as error:
            logger.warning("manager worktree left behind", extra={**extra, "reason": str(error)})
            return
        logger.info("manager worktree removed", extra=extra)

    def _record_human_outcomes(self) -> None:
        records = self.manager_store.read_records()
        resolved = {
            record.decision_id
            for record in records
            if isinstance(record, HumanOutcomeRecord | ClosedRecord)
        }
        pending = {
            record.decision_id: record
            for record in records
            if isinstance(record, DecisionRecord)
            and record.mode is ManagerMode.SHADOW
            and record.decision_id not in resolved
        }
        for record in pending.values():
            self._record_outcome_isolated(record)

    def _record_outcome_isolated(self, record: DecisionRecord) -> None:
        # One unreadable task must not stop outcomes, or decisions, for the others.
        try:
            self._record_outcome(record)
        except AssertionError:
            raise
        except Exception as error:
            logger.exception(
                "manager human outcome failed",
                extra={
                    "task_id": record.task_id,
                    "decision_id": record.decision_id,
                    "reason": type(error).__name__,
                },
            )

    def _record_outcome(self, record: DecisionRecord) -> None:
        try:
            # Task first: once it reads finished, the journal read after holds every click.
            task = self.store.load_task(record.task_id)
            journal = self.store.read_journal(record.task_id)
        except TaskNotFoundError:
            self._append_closed(record, TASK_GONE)
            return
        resolution = decision_resolution(journal, record.journal_len, record.stage, task)
        if isinstance(resolution, VerdictKind):
            self._append_outcome(record, resolution)
        elif isinstance(resolution, Closure):
            self._append_closed(record, resolution)

    def _append_outcome(self, record: DecisionRecord, outcome: VerdictKind) -> None:
        self.manager_store.append_record(
            HumanOutcomeRecord(
                kind="human_outcome",
                decision_id=record.decision_id,
                outcome=outcome,
                at=self.now(),
            )
        )
        logger.info(
            "manager human outcome recorded",
            extra={
                "task_id": record.task_id,
                "decision_id": record.decision_id,
                "stage": record.stage,
                "verdict": record.verdict.verdict.value,
                "outcome": outcome.value,
            },
        )

    def _append_closed(self, record: DecisionRecord, closure: Closure) -> None:
        self.manager_store.append_record(
            ClosedRecord(
                kind="closed", decision_id=record.decision_id, reason=closure.reason, at=self.now()
            )
        )
        logger.info(
            "manager decision closed without a human outcome",
            extra={
                "task_id": record.task_id,
                "decision_id": record.decision_id,
                "stage": record.stage,
                "verdict": record.verdict.verdict.value,
                "reason": closure.reason,
            },
        )
