import fcntl
import hashlib
import logging
import os
import re
import shutil
from collections.abc import Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

from code_factory.fsutil import fsync_directory, write_bytes_atomic
from code_factory.fsutil import write_text_atomic as write_text_atomic
from code_factory.lifecycle import unknown_stages
from code_factory.models import (
    DaemonRestart,
    DaySpend,
    FactoryConfig,
    JournalEntry,
    Organize,
    Pipeline,
    Task,
    ThreadOutboxEntry,
    UsagePause,
)
from code_factory.pipeline import PipelineError, parse_pinned, stage_label

CONFIG_FILE = "factory.yaml"
TASK_FILE = "task.yaml"
PIPELINE_FILE = "pipeline.yaml"
TEMPLATES_DIR = "templates"
BRIEF_FILE = "brief.md"
JOURNAL_FILE = "journal.jsonl"
RUNS_DIR = "runs"
LOCK_FILE = ".tick.lock"
DAEMON_LOCK_FILE = ".daemon.lock"
ARTIFACTS_DIR = "artifacts"
FEEDBACK_DIR = "feedback"
FIXTURES_DIR = "fixtures"
QUESTIONS_FILE = "questions.md"
ANSWERS_FILE = "answers.md"
REVIEW_FILE = "review.md"
STOP_FILE = "STOP"
DRAIN_FILE = "DRAIN"
LAST_TICK_FILE = "last_tick_at"
DAY_SPEND_FILE = "day_spend.json"
DAEMON_RESTARTS_FILE = "daemon_restarts.log"
USAGE_PAUSE_FILE = "usage_pause.json"
DEBT_SKIPPED_FILE = "debt_skipped.txt"
PROMPT_FILE = "prompt.md"
THREAD_OUTBOX_DIR = "thread_outbox"
DASHBOARD_FILE = "dashboard.html"

logger = logging.getLogger(__name__)

TASK_DIR_PATTERN = re.compile(r"^(T-(\d+))-")
TASK_ID_PATTERN = re.compile(r"T-\d{4,}")
RUN_DIR_PATTERN = re.compile(r"^(\d{2,})-")
DAEMON_RESTART_PATTERN = re.compile(r"^(\S+) exit=(\d+)$")
FILE_NAME_PATTERN = re.compile(r"[a-z][a-z0-9_]*")
FIXTURE_NAME_PATTERN = re.compile(
    rf"(?:{FILE_NAME_PATTERN.pattern}\.(?:md|json)|{ARTIFACTS_DIR}/{FILE_NAME_PATTERN.pattern}\.json)"
)


class StoreError(Exception):
    pass


class ConfigExistsError(StoreError):
    def __init__(self, path: Path) -> None:
        super().__init__(f"{path} already exists; leaving it unchanged")
        self.path = path


class ConfigError(StoreError):
    def __init__(self, path: Path, detail: str) -> None:
        super().__init__(f"{path}: {detail}")
        self.path = path
        self.detail = detail


class LockHeldError(StoreError):
    def __init__(self, lock_path: Path) -> None:
        super().__init__(f"{lock_path} is held by another process; nothing was done")
        self.lock_path = lock_path


class InvalidFileNameError(StoreError):
    def __init__(self, name: str) -> None:
        super().__init__(f"{name!r} is not a valid task file name")
        self.name = name


class TaskNotFoundError(StoreError):
    def __init__(self, task_id: str) -> None:
        super().__init__(f"no task with id {task_id!r}")
        self.task_id = task_id


class TaskUnreadableError(StoreError):
    def __init__(self, path: Path, detail: str) -> None:
        super().__init__(f"{path}: {detail}")
        self.path = path
        self.detail = detail


class UsagePauseUnreadableError(StoreError):
    def __init__(self, path: Path, detail: str, modified_at: datetime) -> None:
        super().__init__(f"{path}: {detail}")
        self.path = path
        self.detail = detail
        self.modified_at = modified_at


@dataclass(frozen=True)
class TaskLoadError:
    path: Path
    message: str


@dataclass(frozen=True)
class StageArtifact:
    stage: str
    name: str
    text: str | None


@dataclass(frozen=True)
class TaskArtifacts:
    brief: str
    stages: tuple[StageArtifact, ...]
    questions: str | None
    answers: str | None


@dataclass(frozen=True)
class PinnedTask:
    task: Task
    pipeline: Pipeline


@dataclass(frozen=True)
class LoadedTasks:
    tasks: list[Task]
    pipelines: dict[str, Pipeline]
    errors: list[TaskLoadError]


def dump_yaml(model: BaseModel) -> str:
    return yaml.safe_dump(model.model_dump(mode="json"), sort_keys=False, allow_unicode=True)


def append_block(target: Path, heading: str, text: str) -> None:
    is_new = not target.exists()
    with target.open("a", encoding="utf-8") as handle:
        handle.write(f"\n{heading}\n\n{text}\n")
        handle.flush()
        os.fsync(handle.fileno())
    if is_new:
        fsync_directory(target.parent)


def checked_file_name(name: str) -> str:
    if not FILE_NAME_PATTERN.fullmatch(name):
        raise InvalidFileNameError(name)
    return name


def append_journal_line(journal: Path, entry: JournalEntry) -> None:
    with journal.open("a", encoding="utf-8") as handle:
        handle.write(entry.model_dump_json() + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def read_task(task_dir: Path) -> Task:
    try:
        raw: object = yaml.safe_load((task_dir / TASK_FILE).read_text(encoding="utf-8"))
        task = Task.model_validate(raw)
    except OSError as error:
        raise TaskUnreadableError(task_dir, f"cannot read {TASK_FILE}: {error.strerror}") from error
    except UnicodeDecodeError as error:
        raise TaskUnreadableError(task_dir, f"{TASK_FILE} is not valid UTF-8") from error
    except yaml.YAMLError as error:
        raise TaskUnreadableError(task_dir, f"{TASK_FILE} is not valid YAML: {error}") from error
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in problem['loc'])}: {problem['msg']}"
            for problem in error.errors()
        )
        raise TaskUnreadableError(task_dir, f"{TASK_FILE} is invalid: {problems}") from error
    if not task_dir.name.startswith(f"{task.id}-"):
        raise TaskUnreadableError(task_dir, f"task id {task.id} does not match its directory")
    return task


def read_pinned_pipeline(task_dir: Path) -> Pipeline:
    try:
        raw: object = yaml.safe_load((task_dir / PIPELINE_FILE).read_text(encoding="utf-8"))
    except OSError as error:
        detail = f"cannot read {PIPELINE_FILE}: {error.strerror}"
        raise TaskUnreadableError(task_dir, detail) from error
    except UnicodeDecodeError as error:
        raise TaskUnreadableError(task_dir, f"{PIPELINE_FILE} is not valid UTF-8") from error
    except yaml.YAMLError as error:
        detail = f"{PIPELINE_FILE} is not valid YAML: {error}"
        raise TaskUnreadableError(task_dir, detail) from error
    try:
        return parse_pinned(raw)
    except PipelineError as error:
        raise TaskUnreadableError(task_dir, f"{PIPELINE_FILE} is invalid: {error}") from error


def read_pinned_task(task_dir: Path) -> PinnedTask:
    task = read_task(task_dir)
    pipeline = read_pinned_pipeline(task_dir)
    unknown = unknown_stages(task, pipeline)
    if unknown:
        raise TaskUnreadableError(task_dir, f"stage {', '.join(unknown)} not in {PIPELINE_FILE}")
    return PinnedTask(task=task, pipeline=pipeline)


def config_problems(error: ValidationError, raw: object) -> str:
    problems: list[str] = []
    for detail in error.errors():
        loc = detail["loc"]
        if len(loc) >= 2 and loc[0] == "lifecycle" and isinstance(loc[1], int):
            owner = f"stage {stage_label(raw, 'lifecycle', loc[1])}: "
            loc = loc[2:]
        else:
            owner = ""
        where = ".".join(str(part) for part in loc)
        problems.append(f"{owner}{where}: {detail['msg']}" if where else f"{owner}{detail['msg']}")
    return "; ".join(problems)


def read_task_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise TaskUnreadableError(path, f"cannot read: {error.strerror}") from error
    except UnicodeDecodeError as error:
        raise TaskUnreadableError(path, "not valid UTF-8") from error


def read_optional_text(path: Path) -> str | None:
    return read_task_file(path) if path.is_file() else None


def parse_journal(path: Path, text: str) -> list[JournalEntry]:
    entries: list[JournalEntry] = []
    for number, line in enumerate(text.splitlines(), start=1):
        try:
            entries.append(JournalEntry.model_validate_json(line))
        except ValidationError as error:
            raise TaskUnreadableError(path, f"line {number} is not a journal entry") from error
    return entries


class TaskStore:
    def __init__(self, tasks_dir: Path, customizations_dir: Path | None = None) -> None:
        self.tasks_dir = tasks_dir
        self.customizations_dir = customizations_dir

    @property
    def config_path(self) -> Path:
        return self.tasks_dir / CONFIG_FILE

    @property
    def templates_dir(self) -> Path:
        return self.tasks_dir / TEMPLATES_DIR

    @property
    def template_dirs(self) -> tuple[Path, ...]:
        if self.customizations_dir is None:
            return (self.templates_dir,)
        return (self.templates_dir, self.customizations_dir / TEMPLATES_DIR)

    def initialize(self, config: FactoryConfig) -> Path:
        self.tasks_dir.mkdir(parents=True, exist_ok=True)
        if self.config_path.exists():
            raise ConfigExistsError(self.config_path)
        write_text_atomic(self.config_path, dump_yaml(config))
        (self.tasks_dir / LOCK_FILE).touch()
        return self.config_path

    def tick_lock(self) -> AbstractContextManager[None]:
        return self._exclusive_lock(LOCK_FILE)

    def daemon_lock(self) -> AbstractContextManager[None]:
        return self._exclusive_lock(DAEMON_LOCK_FILE)

    @contextmanager
    def _exclusive_lock(self, name: str) -> Iterator[None]:
        lock_path = self.tasks_dir / name
        with lock_path.open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise LockHeldError(lock_path) from error
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def load_config(self) -> FactoryConfig:
        path = self.config_path
        if not path.is_file():
            raise ConfigError(path, "missing; run `code-factory init --target <repo_url>` first")
        try:
            raw: object = yaml.safe_load(path.read_text(encoding="utf-8"))
        except UnicodeDecodeError as error:
            raise ConfigError(path, "not valid UTF-8") from error
        except yaml.YAMLError as error:
            raise ConfigError(path, f"not valid YAML: {error}") from error
        try:
            return FactoryConfig.model_validate(raw)
        except ValidationError as error:
            raise ConfigError(path, f"invalid config: {config_problems(error, raw)}") from error

    def next_task_id(self) -> str:
        highest = 0
        for entry in self.tasks_dir.iterdir():
            match = TASK_DIR_PATTERN.match(entry.name)
            if match and entry.is_dir():
                highest = max(highest, int(match.group(2)))
        return f"T-{highest + 1:04d}"

    def create_task(self, task: Task, brief: str, entry: JournalEntry, pipeline: Pipeline) -> Path:
        task_dir = self.tasks_dir / f"{task.id}-{task.slug}"
        task_dir.mkdir(exist_ok=False)
        try:
            (task_dir / BRIEF_FILE).write_text(brief, encoding="utf-8")
            write_text_atomic(task_dir / PIPELINE_FILE, dump_yaml(pipeline))
            write_text_atomic(task_dir / TASK_FILE, dump_yaml(task))
            # ponytail: task.yaml is written before its journal line, so a crash in between
            # loses one journal line, never task state (D-08); ceiling = reconcile in a later phase.
            append_journal_line(task_dir / JOURNAL_FILE, entry)
            fsync_directory(task_dir)
        except BaseException:
            shutil.rmtree(task_dir, ignore_errors=True)
            raise
        return task_dir

    def save_transition(self, task: Task, entry: JournalEntry) -> None:
        task_dir = self._task_dir(task.id)
        write_text_atomic(task_dir / TASK_FILE, dump_yaml(task))
        # ponytail: task.yaml is written before its journal line, so a crash in between
        # loses one journal line, never task state (D-08); ceiling = reconcile in a later phase.
        append_journal_line(task_dir / JOURNAL_FILE, entry)

    def save_task(self, task: Task) -> None:
        write_text_atomic(self._task_dir(task.id) / TASK_FILE, dump_yaml(task))

    def create_run_dir(self, task_id: str, stage: str) -> str:
        runs_dir = self._task_dir(task_id) / RUNS_DIR
        runs_dir.mkdir(exist_ok=True)
        numbers = [
            int(match.group(1))
            for entry in runs_dir.iterdir()
            if (match := RUN_DIR_PATTERN.match(entry.name))
        ]
        name = f"{max(numbers, default=0) + 1:02d}-{stage}"
        (runs_dir / name).mkdir()
        fsync_directory(runs_dir)
        return name

    def remove_empty_run_dir(self, task_id: str, run_dir: str) -> None:
        try:
            self.run_dir_path(task_id, run_dir).rmdir()
        except FileNotFoundError:
            return

    def run_dir_path(self, task_id: str, run_dir: str) -> Path:
        return self._task_dir(task_id) / RUNS_DIR / run_dir

    def write_run_file(self, task_id: str, run_dir: str, name: str, text: str) -> Path:
        target = self.run_dir_path(task_id, run_dir) / name
        write_text_atomic(target, text)
        return target

    def read_run_file(self, task_id: str, run_dir: str, name: str) -> str | None:
        return read_optional_text(self.run_dir_path(task_id, run_dir) / name)

    def read_brief(self, task_id: str) -> str:
        return read_task_file(self._task_dir(task_id) / BRIEF_FILE)

    def read_file_in_task(self, task_id: str, path: Path) -> str:
        task_dir = self._task_dir(task_id).resolve()
        resolved = (task_dir / path).resolve()
        if not resolved.is_relative_to(task_dir):
            raise TaskUnreadableError(path, "outside the task directory")
        return read_task_file(resolved)

    def append_brief_notes(self, task_id: str, heading: str, notes: str) -> None:
        append_block(self._task_dir(task_id) / BRIEF_FILE, heading, notes)

    def copy_into_run(self, task_id: str, run_dir: str, name: str, source: Path) -> Path:
        if Path(name).name != name or name in {"", ".", ".."}:
            raise InvalidFileNameError(name)
        target = self.run_dir_path(task_id, run_dir) / name
        write_bytes_atomic(target, source.read_bytes())
        return target.resolve()

    def write_artifact(self, task_id: str, name: str, report_json: str) -> None:
        target = self._named_file(task_id, ARTIFACTS_DIR, name, ".json")
        write_text_atomic(target, report_json)

    def read_artifact(self, task_id: str, name: str) -> str | None:
        file_name = f"{checked_file_name(name)}.json"
        return read_optional_text(self._task_dir(task_id) / ARTIFACTS_DIR / file_name)

    def write_feedback(self, task_id: str, stage: str, text: str) -> None:
        write_text_atomic(self._named_file(task_id, FEEDBACK_DIR, stage, ".md"), text)

    def read_feedback(self, task_id: str, stage: str) -> str:
        file_name = f"{checked_file_name(stage)}.md"
        return read_optional_text(self._task_dir(task_id) / FEEDBACK_DIR / file_name) or ""

    def clear_feedback(self, task_id: str, stage: str) -> None:
        file_name = f"{checked_file_name(stage)}.md"
        (self._task_dir(task_id) / FEEDBACK_DIR / file_name).unlink(missing_ok=True)

    def write_questions(self, task_id: str, text: str) -> None:
        write_text_atomic(self._task_dir(task_id) / QUESTIONS_FILE, text)

    def read_questions(self, task_id: str) -> str | None:
        return read_optional_text(self._task_dir(task_id) / QUESTIONS_FILE)

    def read_answers(self, task_id: str) -> str | None:
        return read_optional_text(self._task_dir(task_id) / ANSWERS_FILE)

    def append_answers(self, task_id: str, heading: str, text: str) -> None:
        append_block(self._task_dir(task_id) / ANSWERS_FILE, heading, text)

    def write_review(self, task_id: str, text: str) -> None:
        write_text_atomic(self._task_dir(task_id) / REVIEW_FILE, text)

    def is_stopped(self) -> bool:
        return (self.tasks_dir / STOP_FILE).exists()

    def request_stop(self) -> bool:
        return self._create_sentinel(STOP_FILE)

    def clear_stop(self) -> bool:
        return self._remove_sentinel(STOP_FILE)

    def is_draining(self) -> bool:
        return (self.tasks_dir / DRAIN_FILE).exists()

    def request_drain(self) -> bool:
        return self._create_sentinel(DRAIN_FILE)

    def clear_drain(self) -> bool:
        return self._remove_sentinel(DRAIN_FILE)

    def _create_sentinel(self, name: str) -> bool:
        try:
            (self.tasks_dir / name).open("x").close()
        except FileExistsError:
            return False
        fsync_directory(self.tasks_dir)
        return True

    def _remove_sentinel(self, name: str) -> bool:
        try:
            (self.tasks_dir / name).unlink()
        except FileNotFoundError:
            return False
        fsync_directory(self.tasks_dir)
        return True

    def write_last_tick_at(self, at: datetime) -> None:
        write_text_atomic(self.tasks_dir / LAST_TICK_FILE, at.astimezone(UTC).isoformat())

    def write_dashboard(self, text: str) -> None:
        write_text_atomic(self.tasks_dir / DASHBOARD_FILE, text)

    def read_last_tick_at(self) -> datetime | None:
        path = self.tasks_dir / LAST_TICK_FILE
        text = read_optional_text(path)
        if text is None:
            return None
        try:
            return datetime.fromisoformat(text.strip())
        except ValueError as error:
            raise TaskUnreadableError(path, "not an ISO 8601 timestamp") from error

    def queue_thread_update(self, entry: ThreadOutboxEntry) -> None:
        if not entry.is_session:
            existing = self.thread_update(entry.task_id)
            if existing is not None and existing.organize is Organize.ARCHIVE:
                entry = entry.model_copy(update={"organize": Organize.ARCHIVE})
        self.save_thread_update(entry)

    def save_thread_update(self, entry: ThreadOutboxEntry) -> None:
        outbox = self.tasks_dir / THREAD_OUTBOX_DIR
        outbox.mkdir(exist_ok=True)
        write_text_atomic(self._thread_update_path(entry), entry.model_dump_json())

    def thread_updates(self) -> list[ThreadOutboxEntry]:
        outbox = self.tasks_dir / THREAD_OUTBOX_DIR
        if not outbox.is_dir():
            return []
        entries = (self._read_thread_update(path) for path in sorted(outbox.glob("*.json")))
        return [entry for entry in entries if entry is not None]

    def thread_update(self, task_id: str) -> ThreadOutboxEntry | None:
        return self._read_thread_update(self._main_thread_update_path(task_id))

    def drop_thread_update(self, entry: ThreadOutboxEntry) -> None:
        self._thread_update_path(entry).unlink(missing_ok=True)

    def _thread_update_path(self, entry: ThreadOutboxEntry) -> Path:
        if not entry.is_session:
            return self._main_thread_update_path(entry.task_id)
        digest = hashlib.sha256(entry.thread_id.encode()).hexdigest()[:16]
        return self.tasks_dir / THREAD_OUTBOX_DIR / f"{entry.task_id}.session-{digest}.json"

    def _main_thread_update_path(self, task_id: str) -> Path:
        return self.tasks_dir / THREAD_OUTBOX_DIR / f"{task_id}.json"

    def _read_thread_update(self, path: Path) -> ThreadOutboxEntry | None:
        try:
            return ThreadOutboxEntry.model_validate_json(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as error:
            logger.warning(
                "thread outbox entry unreadable",
                extra={"path": str(path), "reason": type(error).__name__},
            )
            return None

    def write_day_spend(self, spend: DaySpend) -> None:
        write_text_atomic(self.tasks_dir / DAY_SPEND_FILE, spend.model_dump_json())

    def read_day_spend(self) -> DaySpend | None:
        path = self.tasks_dir / DAY_SPEND_FILE
        text = read_optional_text(path)
        if text is None:
            return None
        try:
            return DaySpend.model_validate_json(text)
        except ValidationError as error:
            raise TaskUnreadableError(path, "not a day spend record") from error

    def read_daemon_restarts(self) -> list[DaemonRestart]:
        path = self.tasks_dir / DAEMON_RESTARTS_FILE
        text = read_optional_text(path)
        if text is None:
            return []
        restarts: list[DaemonRestart] = []
        for line_number, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            restart = parse_daemon_restart(line)
            if restart is None:
                logger.warning(
                    "daemon restart line unreadable",
                    extra={"path": str(path), "line": line_number},
                )
                continue
            restarts.append(restart)
        return restarts

    def write_usage_pause(self, pause: UsagePause) -> None:
        write_text_atomic(self.tasks_dir / USAGE_PAUSE_FILE, pause.model_dump_json())

    def read_usage_pause(self) -> UsagePause | None:
        path = self.tasks_dir / USAGE_PAUSE_FILE
        text = read_optional_text(path)
        if text is None:
            return None
        try:
            return UsagePause.model_validate_json(text)
        except ValidationError as error:
            modified_at = datetime.fromtimestamp(path.stat().st_mtime, UTC)
            raise UsagePauseUnreadableError(
                path, "not a usage pause record", modified_at
            ) from error

    def clear_usage_pause(self) -> bool:
        return self._remove_sentinel(USAGE_PAUSE_FILE)

    def debt_skips(self) -> frozenset[str]:
        text = read_optional_text(self.tasks_dir / DEBT_SKIPPED_FILE)
        if text is None:
            return frozenset()
        return frozenset(line for line in text.splitlines() if line)

    def record_debt_skip(self, source: str) -> None:
        known = self.debt_skips()
        if source in known:
            return
        lines = "".join(f"{path}\n" for path in sorted({*known, source}))
        write_text_atomic(self.tasks_dir / DEBT_SKIPPED_FILE, lines)

    def _named_file(self, task_id: str, directory: str, name: str, suffix: str) -> Path:
        file_name = f"{checked_file_name(name)}{suffix}"
        parent = self._task_dir(task_id) / directory
        parent.mkdir(exist_ok=True)
        return parent / file_name

    def read_journal(self, task_id: str) -> list[JournalEntry]:
        journal = self._task_dir(task_id) / JOURNAL_FILE
        return parse_journal(journal, read_task_file(journal))

    def _task_dir(self, task_id: str) -> Path:
        if not TASK_ID_PATTERN.fullmatch(task_id):
            raise TaskNotFoundError(task_id)
        matches = [
            entry
            for entry in sorted(self.tasks_dir.iterdir())
            if entry.is_dir() and entry.name.startswith(f"{task_id}-")
        ]
        if not matches:
            raise TaskNotFoundError(task_id)
        if len(matches) > 1:
            raise TaskUnreadableError(self.tasks_dir, f"several directories for {task_id}")
        return matches[0]

    def load_task(self, task_id: str) -> Task:
        return read_task(self._task_dir(task_id))

    def load_pinned(self, task_id: str) -> PinnedTask:
        return read_pinned_task(self._task_dir(task_id))

    def read_artifacts(self, task_id: str, pipeline: Pipeline) -> TaskArtifacts:
        stages = tuple(
            StageArtifact(
                stage=stage.name,
                name=stage.produces.name,
                text=self.read_artifact(task_id, stage.produces.name),
            )
            for stage in pipeline.stages
            if stage.produces is not None
        )
        return TaskArtifacts(
            brief=self.read_brief(task_id),
            stages=stages,
            questions=self.read_questions(task_id),
            answers=self.read_answers(task_id),
        )

    def read_all_artifacts(self, task_id: str) -> dict[str, str]:
        artifacts_dir = self._task_dir(task_id) / ARTIFACTS_DIR
        if not artifacts_dir.is_dir():
            return {}
        return {
            path.stem: read_task_file(path)
            for path in sorted(artifacts_dir.glob("*.json"))
            if FILE_NAME_PATTERN.fullmatch(path.stem)
        }

    def write_fixture(self, task_id: str, files: Mapping[str, str]) -> Path:
        self._task_dir(task_id)
        for name in files:
            if not FIXTURE_NAME_PATTERN.fullmatch(name):
                raise InvalidFileNameError(name)
        target = self.tasks_dir / FIXTURES_DIR / task_id
        for name, text in files.items():
            file = target / name
            file.parent.mkdir(parents=True, exist_ok=True)
            write_text_atomic(file, text)
        return target

    def load_tasks(self) -> LoadedTasks:
        tasks: list[Task] = []
        pipelines: dict[str, Pipeline] = {}
        errors: list[TaskLoadError] = []
        for entry in sorted(self.tasks_dir.iterdir()):
            if not (TASK_DIR_PATTERN.match(entry.name) and entry.is_dir()):
                continue
            try:
                pinned = read_pinned_task(entry)
            except TaskUnreadableError as error:
                errors.append(TaskLoadError(path=entry, message=error.detail))
                continue
            tasks.append(pinned.task)
            pipelines[pinned.task.id] = pinned.pipeline
        return LoadedTasks(tasks=tasks, pipelines=pipelines, errors=errors)


def parse_daemon_restart(line: str) -> DaemonRestart | None:
    match = DAEMON_RESTART_PATTERN.match(line.strip())
    if match is None:
        return None
    try:
        at = datetime.fromisoformat(match.group(1))
    except ValueError:
        return None
    if at.tzinfo is None:
        return None
    return DaemonRestart(raw_at=match.group(1), at=at, exit_code=int(match.group(2)))
