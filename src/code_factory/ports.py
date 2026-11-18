from datetime import datetime
from pathlib import Path
from typing import Protocol

from code_factory.models import (
    AnsweredQuestion,
    Clean,
    Conflict,
    DiffStat,
    LandedCommit,
    MetadataFailure,
    Organize,
    PrCheck,
    PrRef,
    PrState,
    SendReceipt,
    ThreadSpec,
    ThreadStart,
    ThreadState,
    TokenUsage,
    UsageLimitHit,
)


class AgentIDEError(Exception):
    def __init__(self, operation: str, detail: str) -> None:
        super().__init__(f"{operation} failed: {detail}")
        self.operation = operation
        self.detail = detail


class AgentIDEUnavailable(AgentIDEError):
    pass


class AgentIDEOutcomeUnknown(AgentIDEError):
    pass


class ThreadNotFound(AgentIDEError):
    def __init__(self, operation: str, thread_id: str) -> None:
        super().__init__(operation, f"thread {thread_id} not found")
        self.thread_id = thread_id


class ThreadMetadataUnavailable(AgentIDEError):
    pass


class ThreadBranchTaken(AgentIDEError):
    def __init__(self, branch: str, thread_id: str) -> None:
        super().__init__("start thread", f"branch {branch} already has thread {thread_id}")
        self.branch = branch
        self.thread_id = thread_id


class ThreadOnWrongBranch(AgentIDEError):
    def __init__(self, thread_id: str, actual: str | None, expected: str) -> None:
        super().__init__(
            "adopt thread", f"thread {thread_id} is on branch {actual}, not {expected}"
        )
        self.thread_id = thread_id
        self.actual = actual
        self.expected = expected


class ThreadLookupUncertain(AgentIDEError):
    def __init__(self, branch: str, thread_ids: tuple[str, ...]) -> None:
        super().__init__(
            "find thread",
            f"branch {branch} unknown, unreadable threads: {', '.join(thread_ids)}",
        )
        self.branch = branch
        self.thread_ids = thread_ids


class CodeHostError(Exception):
    def __init__(self, operation: str, detail: str) -> None:
        super().__init__(f"{operation} failed: {detail}")
        self.operation = operation
        self.detail = detail


class PrAlreadyExists(CodeHostError):
    def __init__(self, head: str, url: str | None) -> None:
        super().__init__(
            "create draft pr", f"a pull request for {head} already exists: {url or 'url unknown'}"
        )
        self.head = head
        self.url = url


class SourceControlError(Exception):
    def __init__(self, operation: str, detail: str) -> None:
        super().__init__(f"{operation} failed: {detail}")
        self.operation = operation
        self.detail = detail


class StaleLockError(SourceControlError):
    def __init__(self, operation: str, lock_path: str) -> None:
        super().__init__(
            operation, f"{lock_path} is left behind; remove it once no git process is running"
        )
        self.lock_path = lock_path


class UnknownCommit(SourceControlError):
    pass


class PushRejected(SourceControlError):
    def __init__(self, branch: str, detail: str) -> None:
        super().__init__("push", detail)
        self.branch = branch


class NotifierError(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(f"notification failed: {detail}")
        self.detail = detail


class UsageFormatError(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(f"usage data unreadable: {detail}")
        self.detail = detail


class ProjectRegistry(Protocol):
    def ensure_project(self, checkout: Path) -> None: ...


class AgentIDE(ProjectRegistry, Protocol):
    def ping(self, checkout: Path) -> None: ...

    def find_thread(self, checkout: Path, branch: str, task_id: str) -> str | None: ...

    def start_thread(self, checkout: Path, message: str, spec: ThreadSpec) -> ThreadStart: ...

    def send(self, thread_id: str, message: str) -> SendReceipt: ...

    def show(self, thread_id: str) -> ThreadState: ...

    def answered_questions(self, thread_id: str) -> list[AnsweredQuestion]: ...

    def rename_thread(self, thread_id: str, title: str) -> None: ...

    def organize_thread(self, thread_id: str, action: Organize) -> None: ...

    def metadata_failure(self) -> MetadataFailure | None: ...


class CodeHost(Protocol):
    def create_draft_pr(self, *, base: str, head: str, title: str, body: str) -> PrRef: ...

    def find_pr(self, head: str) -> PrRef | None: ...

    def pr_state(self, pr_url: str) -> PrState: ...

    def update_pr_body(self, pr_url: str, body: str) -> None: ...

    def pr_checks(self, pr_url: str) -> list[PrCheck]: ...

    def mark_ready(self, pr_url: str) -> None: ...

    def merge_pr(self, pr_url: str) -> None: ...


class SourceControl(Protocol):
    def fetch_base(self, worktree: Path, base_ref: str) -> str: ...

    def list_files_at_ref(self, checkout: Path, ref: str, glob: str) -> list[str]: ...

    def read_file_at_ref(self, checkout: Path, ref: str, path: str) -> str: ...

    def rebase_in_progress(self, worktree: Path) -> bool: ...

    def rebase(self, worktree: Path, base_ref: str) -> Clean | Conflict: ...

    def continue_rebase(self, worktree: Path) -> Clean | Conflict: ...

    def abort_rebase(self, worktree: Path) -> None: ...

    def commit_leftovers(self, worktree: Path, message: str) -> bool: ...

    def exclude_scratch(self, worktree: Path) -> bool: ...

    def leftover_paths(self, worktree: Path) -> tuple[str, ...]: ...

    def restore_paths(self, worktree: Path, ref: str, paths: list[str], message: str) -> bool: ...

    def push(self, worktree: Path, branch: str) -> None: ...

    def clean_up(self, checkout: Path, worktree: Path, branch: str) -> None: ...

    def diff_stat(self, worktree: Path, base_sha: str) -> DiffStat: ...

    def changed_files(self, worktree: Path, base_sha: str) -> list[str]: ...


RUNNER_PATHS: tuple[str, ...] = ("src", "pyproject.toml", "uv.lock")


class RunnerHistory(Protocol):
    def commits_missing_from(
        self, checkout: Path, sha: str, base_ref: str
    ) -> list[LandedCommit]: ...


class UsageSource(Protocol):
    def usage_for(self, cwd: Path, since: datetime) -> list[TokenUsage]: ...

    def usage_since(self, since: datetime) -> list[TokenUsage]: ...

    def limit_hits_for(self, cwd: Path, since: datetime) -> list[UsageLimitHit]: ...


class Notifier(Protocol):
    def send(self, text: str) -> None: ...
