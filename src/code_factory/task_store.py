import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

from code_factory.models import FactoryConfig, JournalEntry, Task

CONFIG_FILE = "factory.yaml"
TASK_FILE = "task.yaml"
BRIEF_FILE = "brief.md"
JOURNAL_FILE = "journal.jsonl"

TASK_DIR_PATTERN = re.compile(r"^(T-(\d+))-")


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


@dataclass(frozen=True)
class TaskLoadError:
    path: Path
    message: str


@dataclass(frozen=True)
class LoadedTasks:
    tasks: list[Task]
    errors: list[TaskLoadError]


def dump_yaml(model: BaseModel) -> str:
    return yaml.safe_dump(model.model_dump(mode="json"), sort_keys=False, allow_unicode=True)


def fsync_directory(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_text_atomic(target: Path, text: str) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(target)
        fsync_directory(target.parent)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def append_journal_line(journal: Path, entry: JournalEntry) -> None:
    with journal.open("a", encoding="utf-8") as handle:
        handle.write(entry.model_dump_json() + "\n")
        handle.flush()
        os.fsync(handle.fileno())


class TaskStore:
    def __init__(self, tasks_dir: Path) -> None:
        self.tasks_dir = tasks_dir

    @property
    def config_path(self) -> Path:
        return self.tasks_dir / CONFIG_FILE

    def initialize(self, config: FactoryConfig) -> Path:
        self.tasks_dir.mkdir(parents=True, exist_ok=True)
        if self.config_path.exists():
            raise ConfigExistsError(self.config_path)
        write_text_atomic(self.config_path, dump_yaml(config))
        return self.config_path

    def load_config(self) -> FactoryConfig:
        path = self.config_path
        if not path.is_file():
            raise ConfigError(path, "missing; run `code-factory init --target <repo_url>` first")
        try:
            raw: object = yaml.safe_load(path.read_text(encoding="utf-8"))
            return FactoryConfig.model_validate(raw)
        except yaml.YAMLError as error:
            raise ConfigError(path, f"not valid YAML: {error}") from error
        except ValidationError as error:
            raise ConfigError(path, f"invalid config: {error}") from error

    def next_task_id(self) -> str:
        highest = 0
        for entry in self.tasks_dir.iterdir():
            match = TASK_DIR_PATTERN.match(entry.name)
            if match and entry.is_dir():
                highest = max(highest, int(match.group(2)))
        return f"T-{highest + 1:04d}"

    def create_task(self, task: Task, brief: str, entry: JournalEntry) -> Path:
        task_dir = self.tasks_dir / f"{task.id}-{task.slug}"
        task_dir.mkdir(exist_ok=False)
        try:
            (task_dir / BRIEF_FILE).write_text(brief, encoding="utf-8")
            write_text_atomic(task_dir / TASK_FILE, dump_yaml(task))
            # ponytail: task.yaml is written before its journal line, so a crash in between
            # loses one journal line, never task state (D-08); ceiling = reconcile in a later phase.
            append_journal_line(task_dir / JOURNAL_FILE, entry)
            fsync_directory(task_dir)
        except BaseException:
            shutil.rmtree(task_dir, ignore_errors=True)
            raise
        return task_dir

    def load_tasks(self) -> LoadedTasks:
        tasks: list[Task] = []
        for entry in sorted(self.tasks_dir.iterdir()):
            if not (TASK_DIR_PATTERN.match(entry.name) and entry.is_dir()):
                continue
            raw: object = yaml.safe_load((entry / TASK_FILE).read_text(encoding="utf-8"))
            tasks.append(Task.model_validate(raw))
        return LoadedTasks(tasks=tasks, errors=[])
