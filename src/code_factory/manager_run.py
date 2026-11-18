import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path

from code_factory import lifecycle
from code_factory.manager import (
    PRECEDENT_LIMIT,
    Action,
    Candidate,
    CandidateKind,
    DecisionRecord,
    HumanOutcomeRecord,
    ManagerRecord,
    ManagerVerdict,
    Soul,
    VerdictKind,
    applied_turns,
    assemble_soul,
    find_candidate,
    next_action,
    settle_verdict,
)
from code_factory.manager_store import SOUL_FILE, ManagerRun, ManagerStore
from code_factory.models import (
    FactoryConfig,
    JournalEntry,
    ManagerMode,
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
    SourceControl,
    SourceControlError,
    ThreadBranchTaken,
    ThreadNotFound,
    ThreadOnWrongBranch,
)
from code_factory.render import (
    VERDICT_COMMAND,
    ManagerPromptInputs,
    desk_prompt,
    manager_prompt,
    reject_note_blocks,
)
from code_factory.stages.agent_run import TurnState, is_settled, turn_state
from code_factory.stages.branches import checked_session_branch
from code_factory.task_store import LockHeldError, TaskNotFoundError, TaskStore

logger = logging.getLogger(__name__)

FLOOR_PROMPT = "manager_floor.md"
DECIDE_PROMPT = "manager_decide.md"
DESK_PROMPT = "desk.md"
DESK_TASK_ID = "T-0000"
DESK_TITLE = "0000 manager desk"
DESK_BRANCH = "cf/manager-desk"
MANAGER_LABEL = "manager"
RUN_DIR_PREFIX = "mgr-"

ERROR_THREAD_GONE = "manager thread not found"
ERROR_RUN_FAILED = "manager run failed"
ERROR_WAITING = "manager waits for input in its thread"
ERROR_TIMED_OUT = "manager run passed its timeout of {minutes} minutes"
ERROR_NO_VERDICT = "no verdict after one nudge"
NEEDS_HUMAN_REASON = "needs_human is never decided by the manager"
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


class DeskCheckoutMissingError(Exception):
    def __init__(self) -> None:
        super().__init__("the desk thread needs target.checkout; run init --checkout")


@dataclass(frozen=True)
class ManagerReport:
    started: list[str] = field(default_factory=list)
    settled: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DecisionContext:
    task: Task
    candidate: Candidate
    config: FactoryConfig
    mode: ManagerMode
    soul: Soul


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


def manager_nudge(decision_id: str) -> str:
    return NUDGE_TEXT.format(command=VERDICT_COMMAND.format(decision_id=decision_id))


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


def is_applicable(mode: ManagerMode, verdict: ManagerVerdict) -> bool:
    return mode is ManagerMode.AUTONOMOUS and verdict.verdict is not VerdictKind.ESCALATE


def human_outcome(journal: Sequence[JournalEntry], journal_len: int) -> VerdictKind | None:
    if len(journal) <= journal_len:
        return None
    entry = journal[journal_len]
    if entry.event is None or entry.reason.startswith(f"{Actor.MANAGER.value} "):
        return None
    return HUMAN_OUTCOMES.get(entry.event)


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
    ) -> None:
        self.store = store
        self.manager_store = manager_store
        self.operations = operations
        self.ide = ide
        self.source_control = source_control
        self.now = now

    def advance(self, config: FactoryConfig) -> ManagerReport:
        report = ManagerReport()
        if config.manager is None:
            return report
        soul = self._soul()
        self._record_human_outcomes()
        loaded = self.store.load_tasks()
        for task in loaded.tasks:
            self._advance_isolated(task, loaded.pipelines[task.id], config, soul, report)
        return report

    def _soul(self) -> Soul:
        global_soul = self.manager_store.read_global_soul()
        floor = shipped_prompt(FLOOR_PROMPT, ())
        return assemble_soul(floor, global_soul, self.manager_store.read_project_soul())

    def _advance_isolated(
        self,
        task: Task,
        pipeline: Pipeline,
        config: FactoryConfig,
        soul: Soul,
        report: ManagerReport,
    ) -> None:
        # One broken task must not stop the manager deciding the others.
        try:
            self._advance_task(task, pipeline, config, soul, report)
        except AssertionError:
            raise
        except Exception as error:
            logger.exception(
                "manager task failed",
                extra={"task_id": task.id, "reason": type(error).__name__},
            )

    def _advance_task(
        self,
        task: Task,
        pipeline: Pipeline,
        config: FactoryConfig,
        soul: Soul,
        report: ManagerReport,
    ) -> None:
        assert config.manager is not None, "advance returns early without a manager section"
        candidate = find_candidate(task, pipeline, self.store.read_journal(task.id))
        if candidate is None:
            return
        work = DecisionContext(task, candidate, config, config.manager.mode, soul)
        records = self.manager_store.read_records()
        match next_action(records, candidate, work.mode):
            case Action.NONE:
                return
            case Action.APPLY_STORED:
                self._apply_stored(work, records, report)
            case Action.RUN:
                self._run(work, report)

    def _run(self, work: DecisionContext, report: ManagerReport) -> None:
        if work.candidate.kind is CandidateKind.NEEDS_HUMAN:
            escalated = SettledVerdict(
                escalation(NEEDS_HUMAN_REASON), NEEDS_HUMAN_REASON, None, work.soul.hash
            )
            self._conclude(work, escalated)
            report.settled.append(work.candidate.decision_id)
            return
        run = self.manager_store.read_run(work.candidate.decision_id)
        if run is None:
            self._start(work, report)
        else:
            self._poll(work, run, report)

    def _start(self, work: DecisionContext, report: ManagerReport) -> None:
        decision_id = work.candidate.decision_id
        checkout = work.config.target.checkout
        task_branch = work.task.branch
        if task_branch is None or checkout is None:
            missing = "task branch" if task_branch is None else "target.checkout"
            logger.warning("manager run skipped", extra={**_log_extra(work), "reason": missing})
            report.skipped.append(decision_id)
            return
        branch = manager_branch(task_branch, work.candidate.journal_len)
        thread_id, agent_run_id = self._open_thread(work, checkout, branch)
        self.manager_store.write_run(
            ManagerRun(
                decision_id=decision_id,
                task_id=work.task.id,
                stage=work.candidate.stage,
                kind=work.candidate.kind,
                branch=branch,
                thread_id=thread_id,
                agent_run_id=agent_run_id,
                started_at=self.now(),
            )
        )
        report.started.append(decision_id)

    def _open_thread(
        self, work: DecisionContext, checkout: Path, branch: str
    ) -> tuple[str, str | None]:
        assert work.task.branch is not None, "_start skips a task without a branch"
        found = self.ide.find_thread(checkout, branch, work.task.id)
        if found is not None:
            return self._adopt(work, found, branch)
        spec = ThreadSpec(
            title=session_title(work.task.id, MANAGER_LABEL, work.task.title),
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
        )
        return manager_prompt(shipped_prompt(DECIDE_PROMPT, self.store.template_dirs), inputs)

    def _artifacts(self, task_id: str) -> dict[str, str]:
        artifacts = {"brief": self.store.read_brief(task_id)}
        artifacts.update(self.store.read_all_artifacts(task_id))
        questions = self.store.read_questions(task_id)
        if questions is not None:
            artifacts["questions"] = questions
        return artifacts

    def _precedents(self) -> list[str]:
        tasks = self.store.load_tasks().tasks
        newest_first = sorted(tasks, key=lambda task: (task.created_at, task.id), reverse=True)
        precedents: list[str] = []
        for task in newest_first:
            precedents.extend(reversed(reject_note_blocks(self.store.read_brief(task.id))))
            answers = self.store.read_answers(task.id)
            if answers is not None and answers.strip():
                precedents.append(answers.strip())
            if len(precedents) >= PRECEDENT_LIMIT:
                break
        return precedents[:PRECEDENT_LIMIT]

    def _poll(self, work: DecisionContext, run: ManagerRun, report: ManagerReport) -> None:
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
                self._nudge(work, run)
            case PollStepKind.FAIL:
                assert step.failure is not None, "a failed poll step carries its reason"
                self._fail(work, run, state.worktree_path, step.failure, report)

    def _nudge(self, work: DecisionContext, run: ManagerRun) -> None:
        receipt = self.ide.send(run.thread_id, manager_nudge(work.candidate.decision_id))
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
        settled = self._settle(work, stored.verdict, stored.thread_id, stored.soul_hash)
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
        outcome = ApplyOutcome.NOT_APPLIED
        if is_applicable(work.mode, settled.verdict):
            outcome = self._apply(work, settled.verdict)
        if outcome is ApplyOutcome.LOCKED:
            return False
        self._append_decision(work, settled, is_applied=outcome is ApplyOutcome.APPLIED)
        return True

    def _apply(self, work: DecisionContext, verdict: ManagerVerdict) -> ApplyOutcome:
        extra = {**_log_extra(work), "verdict": verdict.verdict.value}
        try:
            self._call_operation(work.task.id, verdict)
        except LockHeldError:
            logger.info("manager apply deferred: tick holds the lock", extra=extra)
            return ApplyOutcome.LOCKED
        except lifecycle.IllegalTransitionError:
            logger.warning("manager apply refused: the task moved on", extra=extra)
            return ApplyOutcome.REFUSED
        logger.info("manager verdict applied", extra=extra)
        return ApplyOutcome.APPLIED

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
            return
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
        decided = {
            record.decision_id for record in records if isinstance(record, HumanOutcomeRecord)
        }
        pending = {
            record.decision_id: record
            for record in records
            if isinstance(record, DecisionRecord)
            and record.mode is ManagerMode.SHADOW
            and record.decision_id not in decided
        }
        for record in pending.values():
            try:
                journal = self.store.read_journal(record.task_id)
            except TaskNotFoundError:
                logger.warning(
                    "manager human outcome skipped: task is gone",
                    extra={"task_id": record.task_id, "decision_id": record.decision_id},
                )
                continue
            outcome = human_outcome(journal, record.journal_len)
            if outcome is None:
                continue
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


def ensure_desk_thread(
    config: FactoryConfig, manager_store: ManagerStore, ide: AgentIDE, tasks_dir: Path
) -> str:
    stored = manager_store.read_desk_thread()
    if stored is not None:
        return stored
    checkout = config.target.checkout
    if checkout is None:
        raise DeskCheckoutMissingError
    thread_id = ide.find_thread(checkout, DESK_BRANCH, DESK_TASK_ID)
    if thread_id is None:
        thread_id = _start_desk_thread(config, ide, checkout, tasks_dir)
    manager_store.write_desk_thread(thread_id)
    logger.info("manager desk thread stored", extra={"thread_id": thread_id})
    return thread_id


def _start_desk_thread(
    config: FactoryConfig, ide: AgentIDE, checkout: Path, tasks_dir: Path
) -> str:
    message = desk_prompt(shipped_prompt(DESK_PROMPT, ()), tasks_dir, tasks_dir / SOUL_FILE)
    spec = ThreadSpec(
        title=DESK_TITLE,
        worktree_base=config.target.base_ref,
        branch=DESK_BRANCH,
        task_id=DESK_TASK_ID,
        agent=config.manager_agent,
    )
    try:
        started = ide.start_thread(checkout, message, spec)
    except ThreadBranchTaken as taken:
        return taken.thread_id
    logger.info("manager desk thread started", extra={"thread_id": started.thread_id})
    return started.thread_id
