import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from pydantic import ValidationError

from code_factory import init_defaults, lifecycle, stats
from code_factory.health import day_start, is_over_day_budget
from code_factory.lifecycle import DispatchDecision
from code_factory.models import (
    GATE_APPROVE_LABEL,
    GATE_REJECT_LABEL,
    FactoryConfig,
    FieldType,
    GateMode,
    JournalEntry,
    Outcome,
    Pipeline,
    StageKind,
    StageSpec,
    TargetConfig,
    Task,
    TaskKind,
)
from code_factory.pipeline import PipelineError, resolve_pipeline, unknown_config_stage_keys
from code_factory.ports import AgentIDE
from code_factory.reports import (
    REPORT_FILE,
    StageReport,
    gate_note_of,
    gate_note_problem,
    report_model_for,
)
from code_factory.scoring import TaskHistory, replay_fixture
from code_factory.stats import StatsReport
from code_factory.status import Status
from code_factory.task_store import (
    ARTIFACTS_DIR,
    StoreError,
    TaskArtifacts,
    TaskLoadError,
    TaskNotFoundError,
    TaskStore,
    TaskUnreadableError,
)
from code_factory.thread_status import session_archive_entry, thread_outbox_entry
from code_factory.usage_pause import active_pause_until

logger = logging.getLogger(__name__)

DEFAULT_PRIORITY = 2
MAX_SLUG_LENGTH = 40
FALLBACK_SLUG = "task"
MAX_REPORT_BYTES = 1_000_000
MAX_COPY_BYTES = 10_000_000
NO_E2E_COMMAND_WARNING = (
    "target.e2e_command is unset; a task that declares e2e tests cannot pass run_e2e, "
    "so every spec must waive its e2e test until it is set"
)

NON_SLUG_RUN = re.compile(r"[^a-z0-9]+")
NON_FILE_NAME_CHAR = re.compile(r"[^A-Za-z0-9._-]")


class InvalidInputError(Exception):
    pass


class InvalidTitleError(InvalidInputError):
    def __init__(self, title: str) -> None:
        super().__init__(f"title {title!r} needs at least one letter or digit")
        self.title = title


class InvalidInitInputError(InvalidInputError):
    def __init__(self, error: ValidationError) -> None:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in detail['loc'])}: {detail['msg']}"
            for detail in error.errors()
        )
        super().__init__(f"invalid init input: {problems}")


class EmptyNotesError(InvalidInputError):
    def __init__(self) -> None:
        super().__init__("reject needs non-empty --notes")


class EmptyAnswerError(InvalidInputError):
    def __init__(self) -> None:
        super().__init__("answer needs a non-empty --file")


class GateDecision(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class Actor(StrEnum):
    OPERATOR = "operator"
    MANAGER = "manager"


REJECT_NOTES_HEADINGS = {
    Actor.OPERATOR: "## Reject notes",
    Actor.MANAGER: "## Manager reject notes",
}
ANSWERS_HEADINGS = {Actor.OPERATOR: "## Answers", Actor.MANAGER: "## Manager answers"}

GATE_LABELS = {GateDecision.APPROVE: GATE_APPROVE_LABEL, GateDecision.REJECT: GATE_REJECT_LABEL}


class GateUnavailableError(InvalidInputError):
    def __init__(self, task_id: str, detail: str) -> None:
        super().__init__(f"task {task_id} cannot be decided from its thread: {detail}")
        self.task_id = task_id


class GateNotConfirmedError(InvalidInputError):
    def __init__(self, task_id: str) -> None:
        super().__init__(
            f"task {task_id} has no answered {GATE_APPROVE_LABEL}/{GATE_REJECT_LABEL} button "
            "question since the stage finished; ask the human with those buttons first"
        )
        self.task_id = task_id


class GateMismatchError(InvalidInputError):
    def __init__(self, task_id: str, clicked: str, requested: str) -> None:
        super().__init__(
            f"task {task_id}: the human chose {clicked!r} but {requested!r} was requested"
        )
        self.task_id = task_id


class TaskNotFinishedError(InvalidInputError):
    def __init__(self, task_id: str, position: str) -> None:
        super().__init__(
            f"task {task_id} is not finished ({position}); export needs a finished task"
        )
        self.task_id = task_id


class ReportRejected(InvalidInputError):
    def __init__(self, stage: str, detail: str) -> None:
        super().__init__(f"report for {stage} rejected: {detail}")
        self.stage = stage
        self.detail = detail


@dataclass(frozen=True)
class StatusReport:
    tasks: list[Task]
    pipelines: dict[str, Pipeline]
    errors: list[TaskLoadError]
    last_tick_at: datetime | None = None
    usage_pause_until: datetime | None = None


@dataclass(frozen=True)
class StateChange:
    task: Task
    from_stage: str | None
    from_status: Status


@dataclass(frozen=True)
class TaskDetails:
    task: Task
    artifacts: TaskArtifacts
    journal: list[JournalEntry]


@dataclass(frozen=True)
class PipelineCheck:
    pipeline: Pipeline
    is_override: bool
    warnings: list[str]


@dataclass(frozen=True)
class TickPlan:
    decisions: list[DispatchDecision]
    errors: list[TaskLoadError]
    is_stopped: bool = False


@dataclass(frozen=True)
class InitResult:
    path: Path


def slug_from_title(title: str) -> str:
    dashed = NON_SLUG_RUN.sub("-", title.lower()).strip("-")
    slug = dashed[:MAX_SLUG_LENGTH].strip("-")
    if slug:
        return slug
    if any(char.isalnum() for char in title):
        return FALLBACK_SLUG
    raise InvalidTitleError(title)


def utc_stamp(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%d %H:%M")


def parse_report(spec: StageSpec, stage: str, file: Path) -> StageReport:
    try:
        if file.stat().st_size > MAX_REPORT_BYTES:
            raise ReportRejected(stage, f"{file} is too large (over {MAX_REPORT_BYTES} bytes)")
        return report_model_for(spec).model_validate_json(file.read_text(encoding="utf-8"))
    except OSError as error:
        raise ReportRejected(stage, f"cannot read {file}: {error.strerror}") from error
    except UnicodeDecodeError as error:
        raise ReportRejected(stage, f"{file} is not valid UTF-8") from error
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in problem['loc'])}: {problem['msg']}"
            if problem["loc"]
            else problem["msg"]
            for problem in error.errors()
        )
        raise ReportRejected(stage, problems) from error


def reported_files(
    spec: StageSpec, report: StageReport, worktrees: Sequence[Path]
) -> dict[str, Path]:
    path_fields = [
        name
        for name, field in (spec.produces.fields if spec.produces else {}).items()
        if field.type is FieldType.PATH
    ]
    if not path_fields:
        return {}
    if not worktrees:
        raise ReportRejected(spec.name, "the task has no worktree to take path fields from")
    roots = [worktree.resolve() for worktree in worktrees]
    files: dict[str, Path] = {}
    for name in path_fields:
        value: Path | None = getattr(report, name)
        if value is not None:
            files[name] = checked_source(spec.name, name, value, roots)
    return files


def checked_source(stage: str, field: str, value: Path, worktree_roots: Sequence[Path]) -> Path:
    resolved = (Path.cwd() / value).resolve()
    if not any(resolved.is_relative_to(root) for root in worktree_roots):
        raise ReportRejected(stage, f"{field}: {value} is outside the task worktree")
    if not resolved.exists():
        raise ReportRejected(stage, f"{field}: {value} not found")
    if not resolved.is_file():
        raise ReportRejected(stage, f"{field}: {value} is not a regular file")
    if resolved.stat().st_size > MAX_COPY_BYTES:
        raise ReportRejected(stage, f"{field}: {value} is too large (over {MAX_COPY_BYTES} bytes)")
    return resolved


def report_worktrees(task: Task) -> list[Path]:
    session = task.run.session if task.run else None
    candidates = [task.worktree, session.worktree if session else None]
    return [worktree for worktree in candidates if worktree is not None]


class Operations:
    def __init__(self, store: TaskStore, now: Callable[[], datetime], ide: AgentIDE) -> None:
        self.store = store
        self.now = now
        self.ide = ide

    def init(self, repo_url: str, checkout: Path) -> InitResult:
        try:
            config = FactoryConfig(
                target=TargetConfig(repo_url=repo_url, checkout=checkout),
                t3=init_defaults.IMPLEMENTER,
                verifier=init_defaults.VERIFIER,
                prices=init_defaults.PRICES,
            )
        except ValidationError as error:
            logger.warning(
                "init refused: invalid input", extra={"reason": f"{len(error.errors())} problems"}
            )
            raise InvalidInitInputError(error) from error
        self.ide.ensure_project(checkout)
        logger.info("agent ide project ensured")
        path = self.store.initialize(config)
        logger.info(
            "init seeded default agents and prices", extra={"models": sorted(config.prices)}
        )
        return InitResult(path=path)

    def add(
        self,
        title: str,
        brief: str | None = None,
        priority: int = DEFAULT_PRIORITY,
    ) -> Task:
        config = self.store.load_config()
        try:
            pipeline = resolve_pipeline(config, self.store.template_dirs)
        except PipelineError as error:
            logger.warning(
                "task not created: pipeline invalid",
                extra={"reason": f"{len(error.problems)} problems"},
            )
            raise
        position = lifecycle.initial_position(pipeline)
        created_at = self.now()
        slug = slug_from_title(title)
        entry = JournalEntry(
            at=created_at,
            from_stage=None,
            from_status=None,
            to_stage=position.stage,
            to_status=position.status,
            reason="created",
        )
        with self.store.tick_lock():
            task = Task(
                id=self.store.next_task_id(),
                slug=slug,
                title=title,
                kind=TaskKind.FEATURE,
                priority=priority,
                stage=position.stage,
                status=position.status,
                created_at=created_at,
                base_ref=config.target.base_ref,
            )
            brief_text = brief if brief is not None else f"# {title}\n"
            self.store.create_task(task, brief_text, entry, pipeline)
        logger.info(
            "task created",
            extra={
                "task_id": task.id,
                "to_stage": task.stage,
                "to_status": task.status.value,
                "reason": entry.reason,
                "attempt": task.attempt,
            },
        )
        return task

    def approve(self, task_id: str, actor: Actor = Actor.OPERATOR) -> StateChange:
        return self._steer(task_id, lifecycle.Approve(), f"{actor.value} approve")

    def gate(self, task_id: str, decision: GateDecision, notes: str) -> StateChange:
        clicked = self._clicked_label(task_id)
        if clicked != GATE_LABELS[decision]:
            raise GateMismatchError(task_id, clicked, GATE_LABELS[decision])
        if decision is GateDecision.APPROVE:
            return self._steer(task_id, lifecycle.Approve(), "thread approve")
        return self._reject(task_id, notes, needs_respec=False, reason="thread reject")

    def reject(
        self, task_id: str, notes: str, needs_respec: bool, actor: Actor = Actor.OPERATOR
    ) -> StateChange:
        reason = f"{actor.value} reject respec" if needs_respec else f"{actor.value} reject"
        return self._reject(task_id, notes, needs_respec, reason, actor)

    def _clicked_label(self, task_id: str) -> str:
        pinned = self.store.load_pinned(task_id)
        task = pinned.task
        if task.stage is None or lifecycle.needs_human(task) is not lifecycle.NeedsHuman.AT_GATE:
            raise GateUnavailableError(task_id, "it is not waiting at a gate")
        stage = lifecycle.stage_spec(pinned.pipeline, task.stage)
        if stage.kind is not StageKind.AGENT or stage.gate is not GateMode.HUMAN:
            raise GateUnavailableError(task_id, f"{stage.name} is not an agent stage with a gate")
        if task.thread_id is None:
            raise GateUnavailableError(task_id, "it has no thread")
        since = lifecycle.gate_window_start(self.store.read_journal(task_id), task.stage)
        if since is None:
            raise GateUnavailableError(task_id, "its journal has no run of this stage")
        clicked = lifecycle.clicked_gate_label(self.ide.answered_questions(task.thread_id), since)
        if clicked is None:
            logger.warning("gate refused", extra={"task_id": task_id, "reason": "no button click"})
            raise GateNotConfirmedError(task_id)
        logger.info(
            "gate decision read from thread",
            extra={"task_id": task_id, "stage": task.stage, "reason": clicked},
        )
        return clicked

    def _reject(
        self,
        task_id: str,
        notes: str,
        needs_respec: bool,
        reason: str,
        actor: Actor = Actor.OPERATOR,
    ) -> StateChange:
        if not notes.strip():
            raise EmptyNotesError

        def write_notes(_old: Task, new: Task, at: datetime) -> None:
            assert new.stage is not None, "a rejected task is queued at a stage (L22)"
            heading = f"{REJECT_NOTES_HEADINGS[actor]} {utc_stamp(at)} UTC"
            self.store.append_brief_notes(new.id, heading, notes)
            self.store.write_feedback(
                new.id, new.stage, f"{actor.value.capitalize()} reject notes:\n\n{notes}"
            )

        return self._steer(task_id, lifecycle.Reject(needs_respec), reason, writes=write_notes)

    def answer(self, task_id: str, text: str, actor: Actor = Actor.OPERATOR) -> StateChange:
        if not text.strip():
            raise EmptyAnswerError

        def write_answers(_old: Task, new: Task, at: datetime) -> None:
            assert new.stage is not None, "an answered task is queued at a stage (L22)"
            heading = f"{ANSWERS_HEADINGS[actor]} {utc_stamp(at)} UTC"
            self.store.append_answers(new.id, heading, text)
            self.store.write_feedback(
                new.id, new.stage, f"{actor.value.capitalize()} answers:\n\n{text}"
            )

        return self._steer(
            task_id, lifecycle.Answer(), f"{actor.value} answer", writes=write_answers
        )

    def retry(self, task_id: str) -> StateChange:
        return self._steer(task_id, lifecycle.Retry(), "operator retry")

    def stop(self) -> bool:
        is_new = self.store.request_stop()
        logger.info("estop set" if is_new else "estop unchanged")
        return is_new

    def start(self) -> bool:
        was_stopped = self.store.clear_stop()
        logger.info("estop cleared" if was_stopped else "estop unchanged")
        return was_stopped

    def drain(self) -> bool:
        is_new = self.store.request_drain()
        logger.info("drain set" if is_new else "drain unchanged")
        return is_new

    def undrain(self) -> bool:
        was_draining = self.store.clear_drain()
        logger.info("drain cleared" if was_draining else "drain unchanged")
        return was_draining

    def unpause(self) -> bool:
        was_paused = self.store.clear_usage_pause()
        if was_paused:
            logger.info("usage pause cleared")
        return was_paused

    def hold(self, task_id: str) -> StateChange:
        return self._steer(task_id, lifecycle.Hold(), "operator hold")

    def resume(self, task_id: str) -> StateChange:
        return self._steer(task_id, lifecycle.Resume(), "operator resume")

    def cancel(self, task_id: str) -> StateChange:
        return self._steer(task_id, lifecycle.Cancel(), "operator cancel")

    def _steer(
        self,
        task_id: str,
        event: lifecycle.Event,
        reason: str,
        writes: Callable[[Task, Task, datetime], None] | None = None,
    ) -> StateChange:
        self.store.load_config()
        with self.store.tick_lock():
            pinned = self.store.load_pinned(task_id)
            old = pinned.task
            try:
                new = lifecycle.transition(old, event, pinned.pipeline)
            except lifecycle.IllegalTransitionError:
                logger.warning(
                    "transition refused",
                    extra={
                        "task_id": old.id,
                        "from_stage": old.stage,
                        "from_status": old.status.value,
                        "reason": lifecycle.event_kind(event),
                        "attempt": old.attempt,
                    },
                )
                raise
            at = self.now()
            stage = None if old.stage is None else lifecycle.stage_spec(pinned.pipeline, old.stage)
            entry = JournalEntry(
                at=at,
                from_stage=old.stage,
                from_status=old.status,
                to_stage=new.stage,
                to_status=new.status,
                reason=reason,
                run_id=old.run.id if old.run else None,
                failure=lifecycle.failure_kind(event, stage),
                event=lifecycle.event_kind(event),
            )
            if writes is not None:
                writes(old, new, at)
            self.store.save_transition(new, entry)
            self._queue_thread_update(old, new, event, stage)
        logger.info(
            "task transition",
            extra={
                "task_id": new.id,
                "from_stage": old.stage,
                "from_status": old.status.value,
                "to_stage": new.stage,
                "to_status": new.status.value,
                "reason": reason,
                "attempt": new.attempt,
                "failure": entry.failure.value if entry.failure else None,
            },
        )
        return StateChange(task=new, from_stage=old.stage, from_status=old.status)

    def _queue_thread_update(
        self, old: Task, new: Task, event: lifecycle.Event, stage: StageSpec | None
    ) -> None:
        entry = thread_outbox_entry(old, new, event, stage)
        if entry is not None:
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
        self._queue_session_archive(old, new)

    def _queue_session_archive(self, old: Task, new: Task) -> None:
        entry = session_archive_entry(old, new)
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
            extra={"task_id": entry.task_id, "thread_id": entry.thread_id},
        )

    def show(self, task_id: str) -> TaskDetails:
        self.store.load_config()
        pinned = self.store.load_pinned(task_id)
        return TaskDetails(
            task=pinned.task,
            artifacts=self.store.read_artifacts(task_id, pinned.pipeline),
            journal=self.store.read_journal(task_id),
        )

    def status(self, task_id: str | None = None) -> StatusReport:
        config = self.store.load_config()
        loaded = self.store.load_tasks()
        last_tick_at = self._last_tick_at()
        usage_pause_until = active_pause_until(
            self.store, config.usage_limit.pause_minutes, self.now()
        )
        if task_id is None:
            return StatusReport(
                tasks=loaded.tasks,
                pipelines=loaded.pipelines,
                errors=loaded.errors,
                last_tick_at=last_tick_at,
                usage_pause_until=usage_pause_until,
            )
        tasks = [task for task in loaded.tasks if task.id == task_id]
        errors = [e for e in loaded.errors if e.path.name.startswith(f"{task_id}-")]
        if not tasks and not errors:
            raise TaskNotFoundError(task_id)
        pipelines = {task.id: loaded.pipelines[task.id] for task in tasks}
        return StatusReport(
            tasks=tasks,
            pipelines=pipelines,
            errors=errors,
            last_tick_at=last_tick_at,
            usage_pause_until=usage_pause_until,
        )

    def _last_tick_at(self) -> datetime | None:
        try:
            return self.store.read_last_tick_at()
        except StoreError as error:
            logger.warning(
                "status input unreadable", extra={"source": "last_tick_at", "reason": str(error)}
            )
            return None

    def stats(self) -> StatsReport:
        config = self.store.load_config()
        loaded = self.store.load_tasks()
        unreadable = [f"{error.path.name}: {error.message}" for error in loaded.errors]
        histories: list[TaskHistory] = []
        for task in loaded.tasks:
            try:
                journal = self.store.read_journal(task.id)
            except TaskUnreadableError as error:
                logger.warning(
                    "task skipped by stats", extra={"task_id": task.id, "reason": error.detail}
                )
                unreadable.append(f"{task.id}: {error.detail}")
                continue
            histories.append(TaskHistory(task, journal, loaded.pipelines[task.id]))
        report = stats.stats_report(histories, sorted(unreadable), config.stats.flag_after)
        logger.info(
            "stats computed",
            extra={"reason": f"{len(report.tasks)} tasks, {len(report.unreadable)} unreadable"},
        )
        return report

    def export(self, task_id: str) -> Path:
        self.store.load_config()
        pinned = self.store.load_pinned(task_id)
        if not lifecycle.is_finished(pinned.task):
            raise TaskNotFinishedError(
                task_id, lifecycle.describe_position(pinned.task.stage, pinned.task.status)
            )
        history = TaskHistory(pinned.task, self.store.read_journal(task_id), pinned.pipeline)
        files = {
            "brief.md": self.store.read_brief(task_id),
            **{
                f"{ARTIFACTS_DIR}/{name}.json": text
                for name, text in self.store.read_all_artifacts(task_id).items()
            },
            "fixture.json": replay_fixture(history).model_dump_json(indent=2),
        }
        target = self.store.write_fixture(task_id, files)
        logger.info("fixture written", extra={"task_id": task_id})
        return target

    def report(self, task_id: str, stage: str, file: Path) -> Path:
        self.store.load_config()
        pinned = self.store.load_pinned(task_id)
        task = pinned.task
        try:
            return self._accept_report(task, pinned.pipeline, stage, file)
        except ReportRejected as error:
            logger.warning(
                "report rejected",
                extra={
                    "task_id": task.id,
                    "stage": stage,
                    "run_id": task.run.id if task.run else None,
                    "reason": error.detail,
                },
            )
            raise

    def _accept_report(self, task: Task, pipeline: Pipeline, stage: str, file: Path) -> Path:
        if not lifecycle.has_run_in_flight(task) or task.stage != stage:
            raise ReportRejected(stage, "no run of this stage is in flight")
        spec = lifecycle.stage_spec(pipeline, stage)
        if spec.kind is not StageKind.AGENT:
            raise ReportRejected(stage, "only agent stages take a report")
        assert task.run is not None, "has_run_in_flight guarantees a lease"
        report = parse_report(spec, stage, file)
        if spec.gate is GateMode.HUMAN and report.outcome is Outcome.OK:
            problem = gate_note_problem(pipeline.gate_note, gate_note_of(report))
            if problem is not None:
                raise ReportRejected(stage, problem)
        copied = {
            field: self.store.copy_into_run(
                task.id,
                task.run.run_dir,
                f"{field}-{NON_FILE_NAME_CHAR.sub('_', source.name)}",
                source,
            )
            for field, source in reported_files(spec, report, report_worktrees(task)).items()
        }
        path = self.store.write_run_file(
            task.id,
            task.run.run_dir,
            REPORT_FILE,
            report.model_copy(update=copied).model_dump_json(indent=2),
        )
        logger.info(
            "report accepted",
            extra={"task_id": task.id, "stage": stage, "run_id": task.run.id},
        )
        return path

    def check_pipeline(self) -> PipelineCheck:
        config = self.store.load_config()
        try:
            pipeline = resolve_pipeline(config, self.store.template_dirs)
        except PipelineError as error:
            logger.warning("pipeline rejected", extra={"reason": f"{len(error.problems)} problems"})
            raise
        is_override = config.lifecycle is not None
        warnings: list[str] = []
        if config.target.e2e_command is None and any(stage.e2e for stage in pipeline.stages):
            warnings.append(NO_E2E_COMMAND_WARNING)
            logger.warning("e2e stage without suite command", extra={"reason": "unset"})
        logger.info("pipeline checked", extra={"reason": "override" if is_override else "default"})
        return PipelineCheck(pipeline=pipeline, is_override=is_override, warnings=warnings)

    def _is_day_over_budget(self, config: FactoryConfig) -> bool:
        try:
            spend = self.store.read_day_spend()
        except TaskUnreadableError as error:
            logger.warning("day spend unreadable", extra={"reason": str(error)})
            return False
        if spend is None or spend.day != day_start(self.now()).date():
            return False
        if not is_over_day_budget(spend.usd, config):
            return False
        logger.warning("daily budget reached", extra={"cost_usd": spend.usd})
        return True

    def plan_tick(self) -> TickPlan:
        if self.store.is_stopped():
            logger.info("tick stopped", extra={"reason": "STOP present"})
            return TickPlan(decisions=[], errors=[], is_stopped=True)
        config = self.store.load_config()
        with self.store.tick_lock():
            loaded = self.store.load_tasks()
            is_day_over_budget = self._is_day_over_budget(config)
            paused_until = active_pause_until(
                self.store, config.usage_limit.pause_minutes, self.now()
            )
            decisions = lifecycle.decide_dispatches(
                loaded.tasks,
                loaded.pipelines,
                config,
                now=self.now(),
                is_day_over_budget=is_day_over_budget,
                is_usage_paused=paused_until is not None,
            )
        if loaded.pipelines:
            pinned_names = frozenset(
                stage.name for pipeline in loaded.pipelines.values() for stage in pipeline.stages
            )
            for problem in unknown_config_stage_keys(config, pinned_names):
                logger.warning("config stage key unknown", extra={"reason": str(problem)})
        attempts = {task.id: task.attempt for task in loaded.tasks}
        for decision in decisions:
            logger.info(
                "dispatch decision",
                extra={
                    "task_id": decision.task_id,
                    "decision": "dispatch" if decision.stage else "skip",
                    "stage": decision.stage,
                    "reason": decision.reason.value,
                    "attempt": attempts[decision.task_id],
                },
            )
        return TickPlan(decisions=decisions, errors=loaded.errors)
