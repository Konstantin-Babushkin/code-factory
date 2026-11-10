import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from code_factory import lifecycle
from code_factory.models import FactoryConfig, JournalEntry, Task, TaskKind
from code_factory.pipeline import resolve_pipeline
from code_factory.ports import SourceControl
from code_factory.task_store import LoadedTasks, TaskStore

logger = logging.getLogger(__name__)

DEBT_TASK_PRIORITY = 2
FED_REASON = "fed from backlog"
MAX_SLUG_LENGTH = 40
FALLBACK_SLUG = "debt-item"
TITLE_PREFIX = "# "
NON_SLUG_RUN = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class DebtItem:
    path: str
    title: str
    text: str


def debt_slug(path: str) -> str:
    stem = path.rsplit("/", 1)[-1].removesuffix(".md").lower()
    dashed = NON_SLUG_RUN.sub("-", stem).strip("-")
    return dashed[:MAX_SLUG_LENGTH].strip("-") or FALLBACK_SLUG


def item_title(path: str, text: str) -> str:
    for line in text.splitlines():
        if line.startswith(TITLE_PREFIX) and line[len(TITLE_PREFIX) :].strip():
            return line[len(TITLE_PREFIX) :].strip()
    return path.rsplit("/", 1)[-1].removesuffix(".md")


def debt_brief(item: DebtItem, base_ref: str, sha: str) -> str:
    return f"# {item.title}\n\nBacklog item: {item.path} at {base_ref} {sha}\n\n{item.text}\n"


class DebtFeeder:
    def __init__(
        self, store: TaskStore, source_control: SourceControl, now: Callable[[], datetime]
    ) -> None:
        self.store = store
        self.source_control = source_control
        self.now = now

    def feed(self, loaded: LoadedTasks, config: FactoryConfig) -> Task | None:
        feeder = config.debt_feeder
        if feeder is None or not feeder.enabled:
            return None
        if any(lifecycle.is_conveyor_work(task) for task in loaded.tasks):
            return None
        checkout = config.target.checkout
        if checkout is None:
            logger.warning("debt feed skipped", extra={"reason": "target.checkout is not set"})
            return None
        base_ref = config.target.base_ref
        sha = self.source_control.fetch_base(checkout, base_ref)
        taken = {task.source for task in loaded.tasks if task.source is not None}
        paths = [
            path
            for path in self.source_control.list_files_at_ref(checkout, sha, feeder.source_glob)
            if path not in taken
        ]
        if not paths:
            return None
        text = self.source_control.read_file_at_ref(checkout, sha, paths[0])
        item = DebtItem(paths[0], item_title(paths[0], text), text)
        return self._create(item, config, base_ref, sha)

    def _create(self, item: DebtItem, config: FactoryConfig, base_ref: str, sha: str) -> Task:
        pipeline = resolve_pipeline(config, self.store.templates_dir)
        position = lifecycle.initial_position(pipeline)
        created_at = self.now()
        entry = JournalEntry(
            at=created_at,
            from_stage=None,
            from_status=None,
            to_stage=position.stage,
            to_status=position.status,
            reason=FED_REASON,
        )
        task = Task(
            id=self.store.next_task_id(),
            slug=debt_slug(item.path),
            title=item.title,
            kind=TaskKind.DEBT,
            priority=DEBT_TASK_PRIORITY,
            stage=position.stage,
            status=position.status,
            created_at=created_at,
            base_ref=base_ref,
            source=item.path,
        )
        self.store.create_task(task, debt_brief(item, base_ref, sha), entry, pipeline)
        logger.info(
            "debt task created",
            extra={"task_id": task.id, "source": item.path, "reason": FED_REASON},
        )
        return task
