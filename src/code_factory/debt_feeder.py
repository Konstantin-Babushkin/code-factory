import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from pathlib import Path

from code_factory import lifecycle
from code_factory.models import (
    DebtFeederConfig,
    DebtPreference,
    FactoryConfig,
    JournalEntry,
    Pipeline,
    Task,
    TaskKind,
)
from code_factory.pipeline import PipelineError, resolve_pipeline
from code_factory.ports import SourceControl, SourceControlError
from code_factory.task_store import LoadedTasks, TaskStore

logger = logging.getLogger(__name__)

DEBT_TASK_PRIORITY = 2
FED_REASON = "fed from backlog"
MAX_ITEM_CHARS = 20000
MAX_SLUG_LENGTH = 40
FALLBACK_SLUG = "debt-item"
TITLE_PREFIX = "# "
ISO_DATE_CHARS = 10
NON_SLUG_RUN = re.compile(r"[^a-z0-9]+")
SKIP_UNREADABLE_TASKS = "unreadable tasks"
SKIP_NO_CHECKOUT = "target.checkout is not set"
SEVERITY_RANK_MISSING = 3
EFFORT_RANK_MISSING = 2


class Severity(StrEnum):
    BLOCKER = "blocker"
    MUST = "must"
    NICE = "nice"


class Effort(StrEnum):
    LOW = "low"
    HIGH = "high"


SEVERITY_RANKS = {Severity.BLOCKER: 0, Severity.MUST: 1, Severity.NICE: 2}
EFFORT_RANKS = {Effort.LOW: 0, Effort.HIGH: 1}


@dataclass(frozen=True)
class DebtItem:
    path: str
    title: str
    text: str
    severity: Severity | None
    effort: Effort | None
    filed: date | None


def label_value(text: str, label: str) -> str | None:
    wanted = label.lower()
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith(wanted):
            return stripped[len(label) :].strip()
    return None


def _first_word(value: str | None) -> str:
    words = (value or "").split()
    return words[0].lower() if words else ""


def _severity(value: str | None) -> Severity | None:
    word = _first_word(value)
    return Severity(word) if word in Severity else None


def _effort(value: str | None) -> Effort | None:
    word = _first_word(value)
    return Effort(word) if word in Effort else None


def _filed(value: str | None) -> date | None:
    try:
        return date.fromisoformat((value or "")[:ISO_DATE_CHARS])
    except ValueError:
        return None


def item_title(path: str, text: str) -> str:
    for line in text.splitlines():
        if line.startswith(TITLE_PREFIX) and line[len(TITLE_PREFIX) :].strip():
            return line[len(TITLE_PREFIX) :].strip()
    return path.rsplit("/", 1)[-1].removesuffix(".md")


def parse_item(path: str, text: str, config: DebtFeederConfig) -> DebtItem:
    return DebtItem(
        path=path,
        title=item_title(path, text),
        text=text,
        severity=_severity(label_value(text, config.severity_label)),
        effort=_effort(label_value(text, config.effort_label)),
        filed=_filed(label_value(text, config.date_label)),
    )


def rank_key(item: DebtItem, prefer: DebtPreference) -> tuple[int, int, date, str]:
    severity = SEVERITY_RANKS[item.severity] if item.severity else SEVERITY_RANK_MISSING
    effort = EFFORT_RANKS[item.effort] if item.effort else EFFORT_RANK_MISSING
    first, second = (effort, severity) if prefer is DebtPreference.EFFORT else (severity, effort)
    return (first, second, item.filed or date.max, item.path)


def pick_item(items: Sequence[DebtItem], prefer: DebtPreference) -> DebtItem | None:
    return min(items, key=lambda item: rank_key(item, prefer), default=None)


def debt_slug(path: str) -> str:
    stem = path.rsplit("/", 1)[-1].removesuffix(".md").lower()
    dashed = NON_SLUG_RUN.sub("-", stem).strip("-")
    return dashed[:MAX_SLUG_LENGTH].strip("-") or FALLBACK_SLUG


def debt_brief(item: DebtItem, base_ref: str, sha: str) -> str:
    return f"# {item.title}\n\nBacklog item: {item.path} at {base_ref} {sha}\n\n{item.text}\n"


def _rank_text(item: DebtItem) -> str:
    severity = item.severity.value if item.severity else "none"
    effort = item.effort.value if item.effort else "none"
    return f"severity {severity}, effort {effort}"


def failed_debt_task(tasks: Sequence[Task]) -> Task | None:
    failed = (t for t in tasks if t.kind is TaskKind.DEBT and lifecycle.is_failed(t))
    return min(failed, key=lambda task: task.id, default=None)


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
        waiting = len(lifecycle.tasks_waiting_at_first_stage(loaded.tasks, loaded.pipelines))
        if waiting > feeder.max_waiting_at_first_stage:
            logger.info(
                "debt feed skipped: first-stage gate backlog",
                extra={"count": waiting, "reason": f"limit {feeder.max_waiting_at_first_stage}"},
            )
            return None
        braking = failed_debt_task(loaded.tasks)
        if braking is not None:
            _skip(f"debt task {braking.id} is failed")
            return None
        if loaded.errors:
            _skip(SKIP_UNREADABLE_TASKS)
            return None
        checkout = config.target.checkout
        if checkout is None:
            _skip(SKIP_NO_CHECKOUT)
            return None
        try:
            pipeline = resolve_pipeline(config, self.store.template_dirs)
        except PipelineError as error:
            _skip(f"pipeline invalid: {len(error.problems)} problems")
            return None
        base_ref = config.target.base_ref
        try:
            sha = self.source_control.fetch_base(checkout, base_ref)
            taken = {task.source for task in loaded.tasks if task.source is not None}
            listed = self.source_control.list_files_at_ref(checkout, sha, feeder.source_glob)
        except SourceControlError as error:
            _skip(str(error))
            return None
        items = [
            item
            for path in listed
            if path not in taken
            if (item := self._read(checkout, sha, path, feeder)) is not None
        ]
        chosen = pick_item(items, feeder.prefer)
        if chosen is None:
            logger.info("debt backlog empty", extra={"count": len(listed)})
            return None
        return self._create(chosen, pipeline, base_ref, sha)

    def _read(
        self, checkout: Path, sha: str, path: str, feeder: DebtFeederConfig
    ) -> DebtItem | None:
        try:
            text = self.source_control.read_file_at_ref(checkout, sha, path)
        except SourceControlError as error:
            logger.warning("debt item skipped", extra={"source": path, "reason": str(error)})
            return None
        if len(text) > MAX_ITEM_CHARS:
            reason = f"over {MAX_ITEM_CHARS} characters"
            if path in self.store.debt_skips():
                logger.debug("debt item skipped", extra={"source": path, "reason": reason})
                return None
            logger.warning("debt item skipped", extra={"source": path, "reason": reason})
            self.store.record_debt_skip(path)
            return None
        return parse_item(path, text, feeder)

    def _create(self, item: DebtItem, pipeline: Pipeline, base_ref: str, sha: str) -> Task:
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
            extra={"task_id": task.id, "source": item.path, "reason": _rank_text(item)},
        )
        return task


def _skip(reason: str) -> None:
    logger.warning("debt feed skipped", extra={"reason": reason})
