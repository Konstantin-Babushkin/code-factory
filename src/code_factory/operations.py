import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from code_factory import lifecycle
from code_factory.lifecycle import DispatchDecision
from code_factory.models import (
    FactoryConfig,
    Gate,
    JournalEntry,
    TargetConfig,
    Task,
    TaskKind,
    TaskState,
)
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


@dataclass(frozen=True)
class StatusReport:
    tasks: list[Task]
    errors: list[TaskLoadError]


@dataclass(frozen=True)
class StateChange:
    task: Task
    from_state: TaskState


@dataclass(frozen=True)
class TaskDetails:
    task: Task
    artifacts: TaskArtifacts
    journal: list[JournalEntry]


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
    def __init__(self, store: TaskStore, now: Callable[[], datetime]) -> None:
        self.store = store
        self.now = now

    def init(self, repo_url: str) -> Path:
        config = FactoryConfig(target=TargetConfig(repo_url=repo_url))
        return self.store.initialize(config)

    def add(
        self,
        title: str,
        brief: str | None = None,
        priority: int = DEFAULT_PRIORITY,
        gate: Gate | None = None,
    ) -> Task:
        config = self.store.load_config()
        created_at = self.now()
        slug = slug_from_title(title)
        entry = JournalEntry(
            at=created_at, from_state=None, to_state=TaskState.QUEUED, reason="created"
        )
        with self.store.tick_lock():
            task = Task(
                id=self.store.next_task_id(),
                slug=slug,
                title=title,
                kind=TaskKind.FEATURE,
                priority=priority,
                gate=gate or config.gate_default,
                state=TaskState.QUEUED,
                created_at=created_at,
                base_ref=config.target.base_ref,
            )
            self.store.create_task(task, brief if brief is not None else f"# {title}\n", entry)
        logger.info(
            "task created",
            extra={
                "task_id": task.id,
                "to_state": task.state.value,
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
            old = self.store.load_task(task_id)
            try:
                new = lifecycle.transition(old, event)
            except lifecycle.IllegalTransitionError:
                logger.warning(
                    "transition refused",
                    extra={
                        "task_id": old.id,
                        "from_state": old.state.value,
                        "reason": lifecycle.event_kind(event),
                        "attempt": old.attempt,
                    },
                )
                raise
            at = self.now()
            entry = JournalEntry(
                at=at,
                from_state=old.state,
                to_state=new.state,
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
                "from_state": old.state.value,
                "to_state": new.state.value,
                "reason": reason,
                "attempt": new.attempt,
            },
        )
        return StateChange(task=new, from_state=old.state)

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
            return StatusReport(tasks=loaded.tasks, errors=loaded.errors)
        tasks = [task for task in loaded.tasks if task.id == task_id]
        errors = [e for e in loaded.errors if e.path.name.startswith(f"{task_id}-")]
        if not tasks and not errors:
            raise TaskNotFoundError(task_id)
        return StatusReport(tasks=tasks, errors=errors)

    def plan_tick(self) -> TickPlan:
        config = self.store.load_config()
        with self.store.tick_lock():
            loaded = self.store.load_tasks()
            decisions = lifecycle.decide_dispatches(loaded.tasks, config)
        attempts = {task.id: task.attempt for task in loaded.tasks}
        for decision in decisions:
            logger.info(
                "dispatch decision",
                extra={
                    "task_id": decision.task_id,
                    "decision": "dispatch" if decision.stage else "skip",
                    "stage": decision.stage.value if decision.stage else None,
                    "reason": decision.reason.value,
                    "attempt": attempts[decision.task_id],
                },
            )
        return TickPlan(decisions=decisions, errors=loaded.errors)
