import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from code_factory import lifecycle
from code_factory.lifecycle import DispatchDecision
from code_factory.models import (
    FactoryConfig,
    JournalEntry,
    Pipeline,
    StageKind,
    TargetConfig,
    Task,
    TaskKind,
)
from code_factory.pipeline import PipelineError, resolve_pipeline, unknown_config_stage_keys
from code_factory.ports import ProjectRegistry
from code_factory.reports import REPORT_FILE, report_model_for
from code_factory.status import Status
from code_factory.task_store import (
    TaskArtifacts,
    TaskLoadError,
    TaskNotFoundError,
    TaskStore,
)

logger = logging.getLogger(__name__)

DEFAULT_PRIORITY = 2
MAX_SLUG_LENGTH = 40

NON_SLUG_RUN = re.compile(r"[^a-z0-9]+")


class InvalidInputError(Exception):
    pass


class InvalidTitleError(InvalidInputError):
    def __init__(self, title: str) -> None:
        super().__init__(f"title {title!r} needs at least one letter or digit")
        self.title = title


class EmptyNotesError(InvalidInputError):
    def __init__(self) -> None:
        super().__init__("reject needs non-empty --notes")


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


@dataclass(frozen=True)
class TickPlan:
    decisions: list[DispatchDecision]
    errors: list[TaskLoadError]


def slug_from_title(title: str) -> str:
    dashed = NON_SLUG_RUN.sub("-", title.lower()).strip("-")
    slug = dashed[:MAX_SLUG_LENGTH].strip("-")
    if not slug:
        raise InvalidTitleError(title)
    return slug


class Operations:
    def __init__(
        self, store: TaskStore, now: Callable[[], datetime], projects: ProjectRegistry
    ) -> None:
        self.store = store
        self.now = now
        self.projects = projects

    def init(self, repo_url: str, checkout: Path) -> Path:
        config = FactoryConfig(target=TargetConfig(repo_url=repo_url, checkout=checkout))
        self.projects.ensure_project(checkout)
        logger.info("agent ide project ensured")
        return self.store.initialize(config)

    def add(
        self,
        title: str,
        brief: str | None = None,
        priority: int = DEFAULT_PRIORITY,
    ) -> Task:
        config = self.store.load_config()
        try:
            pipeline = resolve_pipeline(config, self.store.templates_dir)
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

    def approve(self, task_id: str) -> StateChange:
        return self._steer(task_id, lifecycle.Approve(), "operator approve")

    def reject(self, task_id: str, notes: str, needs_respec: bool) -> StateChange:
        if not notes.strip():
            raise EmptyNotesError
        reason = "operator reject respec" if needs_respec else "operator reject"
        return self._steer(task_id, lifecycle.Reject(needs_respec), reason, notes=notes)

    def hold(self, task_id: str) -> StateChange:
        return self._steer(task_id, lifecycle.Hold(), "operator hold")

    def resume(self, task_id: str) -> StateChange:
        return self._steer(task_id, lifecycle.Resume(), "operator resume")

    def cancel(self, task_id: str) -> StateChange:
        return self._steer(task_id, lifecycle.Cancel(), "operator cancel")

    def _steer(
        self, task_id: str, event: lifecycle.Event, reason: str, notes: str | None = None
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
            entry = JournalEntry(
                at=at,
                from_stage=old.stage,
                from_status=old.status,
                to_stage=new.stage,
                to_status=new.status,
                reason=reason,
                run_id=old.run.id if old.run else None,
            )
            if notes is not None:
                stamp = at.astimezone(UTC).strftime("%Y-%m-%d %H:%M")
                self.store.append_brief_notes(task_id, f"## Reject notes {stamp} UTC", notes)
            self.store.save_transition(new, entry)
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
            },
        )
        return StateChange(task=new, from_stage=old.stage, from_status=old.status)

    def show(self, task_id: str) -> TaskDetails:
        self.store.load_config()
        return TaskDetails(
            task=self.store.load_task(task_id),
            artifacts=self.store.read_artifacts(task_id),
            journal=self.store.read_journal(task_id),
        )

    def status(self, task_id: str | None = None) -> StatusReport:
        self.store.load_config()
        loaded = self.store.load_tasks()
        if task_id is None:
            return StatusReport(
                tasks=loaded.tasks, pipelines=loaded.pipelines, errors=loaded.errors
            )
        tasks = [task for task in loaded.tasks if task.id == task_id]
        errors = [e for e in loaded.errors if e.path.name.startswith(f"{task_id}-")]
        if not tasks and not errors:
            raise TaskNotFoundError(task_id)
        pipelines = {task.id: loaded.pipelines[task.id] for task in tasks}
        return StatusReport(tasks=tasks, pipelines=pipelines, errors=errors)

    def report(self, task_id: str, stage: str, file: Path) -> Path:
        self.store.load_config()
        pinned = self.store.load_pinned(task_id)
        task = pinned.task
        if not lifecycle.has_run_in_flight(task) or task.stage != stage:
            raise ReportRejected(stage, "no run of this stage is in flight")
        spec = lifecycle.stage_spec(pinned.pipeline, stage)
        if spec.kind is not StageKind.AGENT:
            raise ReportRejected(stage, "only agent stages take a report")
        assert task.run is not None, "has_run_in_flight guarantees a lease"
        try:
            report = report_model_for(spec).model_validate_json(file.read_text(encoding="utf-8"))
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
        path = self.store.write_run_file(
            task.id, task.run.run_dir, REPORT_FILE, report.model_dump_json(indent=2)
        )
        logger.info(
            "report accepted",
            extra={"task_id": task.id, "stage": stage, "run_id": task.run.id},
        )
        return path

    def check_pipeline(self) -> PipelineCheck:
        config = self.store.load_config()
        try:
            pipeline = resolve_pipeline(config, self.store.templates_dir)
        except PipelineError as error:
            logger.warning("pipeline rejected", extra={"reason": f"{len(error.problems)} problems"})
            raise
        is_override = config.lifecycle is not None
        logger.info("pipeline checked", extra={"reason": "override" if is_override else "default"})
        return PipelineCheck(pipeline=pipeline, is_override=is_override)

    def plan_tick(self) -> TickPlan:
        config = self.store.load_config()
        with self.store.tick_lock():
            loaded = self.store.load_tasks()
            decisions = lifecycle.decide_dispatches(
                loaded.tasks, loaded.pipelines, config, now=self.now()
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
