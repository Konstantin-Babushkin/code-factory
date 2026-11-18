import os
from pathlib import Path

from pydantic import AwareDatetime, TypeAdapter, ValidationError

from code_factory.fsutil import fsync_directory, write_text_atomic
from code_factory.manager import CandidateKind, ManagerRecord, ManagerVerdict
from code_factory.models import FrozenModel
from code_factory.task_store import StoreError

MANAGER_DIR = "manager"
DECISIONS_FILE = "decisions.jsonl"
RUNS_DIR = "runs"
RUN_FILE = "run.json"
VERDICT_FILE = "verdict.json"
START_FAILURE_FILE = "start.json"
DESK_FILE = "desk.json"
SOUL_FILE = "soul.md"

RECORD_ADAPTER: TypeAdapter[ManagerRecord] = TypeAdapter(ManagerRecord)


class ManagerRun(FrozenModel):
    decision_id: str
    task_id: str
    stage: str
    kind: CandidateKind
    journal_len: int
    branch: str
    thread_id: str
    agent_run_id: str | None
    nudged: bool = False
    is_released: bool = False
    started_at: AwareDatetime


class StartFailure(FrozenModel):
    attempts: int
    last_error: str
    at: AwareDatetime


class DeskThread(FrozenModel):
    thread_id: str


class GlobalSoulMissingError(Exception):
    def __init__(self, path: Path | None) -> None:
        if path is None:
            super().__init__("global soul.md cannot be located: customizations_dir is not set")
        else:
            super().__init__(f"global soul is missing: expected {path}")
        self.path = path


class DecisionLogCorruptError(StoreError):
    def __init__(self, path: Path, line_number: int) -> None:
        super().__init__(f"{path}: line {line_number} is not a manager record")
        self.path = path
        self.line_number = line_number


class ManagerFileUnreadableError(StoreError):
    def __init__(self, path: Path, detail: str) -> None:
        super().__init__(f"{path}: {detail}")
        self.path = path
        self.detail = detail


def read_manager_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise ManagerFileUnreadableError(path, f"cannot read: {error.strerror}") from error
    except UnicodeDecodeError as error:
        raise ManagerFileUnreadableError(path, "not valid UTF-8") from error


class ManagerStore:
    def __init__(self, tasks_dir: Path, customizations_dir: Path | None) -> None:
        self.tasks_dir = tasks_dir
        self.customizations_dir = customizations_dir

    @property
    def manager_dir(self) -> Path:
        return self.tasks_dir / MANAGER_DIR

    @property
    def decisions_path(self) -> Path:
        return self.manager_dir / DECISIONS_FILE

    def append_record(self, record: ManagerRecord) -> None:
        self.manager_dir.mkdir(parents=True, exist_ok=True)
        is_new = not self.decisions_path.exists()
        with self.decisions_path.open("a", encoding="utf-8") as handle:
            handle.write(RECORD_ADAPTER.dump_json(record).decode() + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        if is_new:
            fsync_directory(self.manager_dir)

    def read_records(self) -> list[ManagerRecord]:
        if not self.decisions_path.exists():
            return []
        text = read_manager_file(self.decisions_path)
        records: list[ManagerRecord] = []
        for number, line in enumerate(text.splitlines(), start=1):
            try:
                records.append(RECORD_ADAPTER.validate_json(line))
            except ValidationError as error:
                raise DecisionLogCorruptError(self.decisions_path, number) from error
        return records

    def run_dir(self, decision_id: str) -> Path:
        return self.manager_dir / RUNS_DIR / decision_id

    def write_run(self, run: ManagerRun) -> None:
        run_dir = self.run_dir(run.decision_id)
        run_dir.mkdir(parents=True, exist_ok=True)
        write_text_atomic(run_dir / RUN_FILE, run.model_dump_json())

    def read_run(self, decision_id: str) -> ManagerRun | None:
        path = self.run_dir(decision_id) / RUN_FILE
        if not path.exists():
            return None
        try:
            return ManagerRun.model_validate_json(read_manager_file(path))
        except ValidationError as error:
            raise ManagerFileUnreadableError(path, "not a manager run record") from error

    def list_run_ids(self) -> list[str]:
        runs_dir = self.manager_dir / RUNS_DIR
        if not runs_dir.is_dir():
            return []
        return sorted(path.parent.name for path in runs_dir.glob(f"*/{RUN_FILE}"))

    def write_start_failure(self, decision_id: str, failure: StartFailure) -> None:
        run_dir = self.run_dir(decision_id)
        run_dir.mkdir(parents=True, exist_ok=True)
        write_text_atomic(run_dir / START_FAILURE_FILE, failure.model_dump_json())

    def read_start_failure(self, decision_id: str) -> StartFailure | None:
        path = self.run_dir(decision_id) / START_FAILURE_FILE
        if not path.exists():
            return None
        try:
            return StartFailure.model_validate_json(read_manager_file(path))
        except ValidationError as error:
            raise ManagerFileUnreadableError(path, "not a start failure record") from error

    def write_verdict(self, decision_id: str, verdict: ManagerVerdict) -> None:
        run_dir = self.run_dir(decision_id)
        run_dir.mkdir(parents=True, exist_ok=True)
        write_text_atomic(run_dir / VERDICT_FILE, verdict.model_dump_json())

    def read_verdict(self, decision_id: str) -> ManagerVerdict | None:
        path = self.run_dir(decision_id) / VERDICT_FILE
        if not path.exists():
            return None
        try:
            return ManagerVerdict.model_validate_json(path.read_text(encoding="utf-8"))
        except ValidationError, UnicodeDecodeError:
            return None

    @property
    def global_soul_path(self) -> Path | None:
        if self.customizations_dir is None:
            return None
        return self.customizations_dir / SOUL_FILE

    @property
    def has_global_soul(self) -> bool:
        path = self.global_soul_path
        return path is not None and path.is_file()

    def read_global_soul(self) -> str:
        path = self.global_soul_path
        if path is None:
            raise GlobalSoulMissingError(None)
        if not path.is_file():
            raise GlobalSoulMissingError(path)
        return path.read_text(encoding="utf-8")

    def read_project_soul(self) -> str | None:
        path = self.tasks_dir / SOUL_FILE
        if not path.is_file():
            return None
        return path.read_text(encoding="utf-8")

    def write_project_soul(self, text: str) -> None:
        self.tasks_dir.mkdir(parents=True, exist_ok=True)
        write_text_atomic(self.tasks_dir / SOUL_FILE, text)

    def read_desk_thread(self) -> str | None:
        path = self.manager_dir / DESK_FILE
        if not path.exists():
            return None
        try:
            return DeskThread.model_validate_json(read_manager_file(path)).thread_id
        except ValidationError as error:
            raise ManagerFileUnreadableError(path, "not a desk thread record") from error

    def write_desk_thread(self, thread_id: str) -> None:
        self.manager_dir.mkdir(parents=True, exist_ok=True)
        write_text_atomic(
            self.manager_dir / DESK_FILE, DeskThread(thread_id=thread_id).model_dump_json()
        )
