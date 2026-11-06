import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from code_factory.models import (
    FactoryConfig,
    Gate,
    JournalEntry,
    TargetConfig,
    Task,
    TaskKind,
    TaskState,
)
from code_factory.task_store import TaskLoadError, TaskStore

DEFAULT_PRIORITY = 2
MAX_SLUG_LENGTH = 40

NON_SLUG_RUN = re.compile(r"[^a-z0-9]+")


class InvalidInputError(Exception):
    pass


class InvalidTitleError(InvalidInputError):
    def __init__(self, title: str) -> None:
        super().__init__(f"title {title!r} needs at least one letter or digit")
        self.title = title


@dataclass(frozen=True)
class StatusReport:
    tasks: list[Task]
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
        return task

    def status(self) -> StatusReport:
        self.store.load_config()
        loaded = self.store.load_tasks()
        return StatusReport(tasks=loaded.tasks, errors=loaded.errors)
