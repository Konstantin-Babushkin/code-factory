from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from code_factory.models import (
    AnsweredQuestion,
    Clean,
    Conflict,
    DiffStat,
    FactoryConfig,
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
    ThreadStatus,
    TokenUsage,
    UsageLimitHit,
)
from code_factory.ports import (
    AgentIDEError,
    AgentIDEOutcomeUnknown,
    CodeHostError,
    NotifierError,
    PrAlreadyExists,
    SourceControlError,
    ThreadBranchTaken,
    ThreadNotFound,
    UsageFormatError,
    UsageSource,
)
from code_factory.usage import CompositeUsage
from code_factory.watchdog import TickRun

CLAUDE_PROVIDER = "claudeAgent"

BLOCKING_PR_STATES = (PrState.OPEN, PrState.CHANGES_REQUESTED)

FAKE_NOW = datetime(2026, 11, 9, tzinfo=UTC)

FAKE_WORKTREES_ROOT = Path("/fake/worktrees")


def thread_state(
    thread_id: str,
    status: ThreadStatus,
    *,
    branch: str | None,
    last_message: str | None = None,
    latest_run_id: str | None = None,
    active_run_id: str | None = None,
    worktree_root: Path | None = None,
    last_activity: datetime | None = None,
) -> ThreadState:
    root = worktree_root or FAKE_WORKTREES_ROOT
    return ThreadState(
        thread_id=thread_id,
        status=status,
        last_activity=last_activity or FAKE_NOW,
        last_message=last_message,
        branch=branch,
        worktree_path=root / branch.replace("/", "-") if branch else None,
        latest_run_id=latest_run_id,
        active_run_id=active_run_id,
        link=None,
    )


@dataclass(frozen=True)
class StartedThread:
    checkout: Path
    message: str
    spec: ThreadSpec


@dataclass(frozen=True)
class SentMessage:
    thread_id: str
    message: str


@dataclass(frozen=True)
class CreatedPr:
    base: str
    head: str
    title: str
    body: str


@dataclass
class FakeAgentIDE:
    projects: list[Path] = field(default_factory=list)
    threads: dict[str, str] = field(default_factory=dict)
    states: dict[str, deque[ThreadState]] = field(default_factory=dict)
    started: list[StartedThread] = field(default_factory=list)
    sent: list[SentMessage] = field(default_factory=list)
    pings: list[Path] = field(default_factory=list)
    latest_runs: dict[str, str] = field(default_factory=dict)
    answered: dict[str, list[AnsweredQuestion]] = field(default_factory=dict)
    renamed: list[tuple[str, str]] = field(default_factory=list)
    organized: list[tuple[str, Organize]] = field(default_factory=list)
    error: AgentIDEError | None = None
    metadata_error: AgentIDEError | None = None
    archive_error: AgentIDEError | None = None
    is_send_timing_out: bool = False
    failure: MetadataFailure | None = None
    worktree_root: Path | None = None
    clock: Callable[[], datetime] | None = None
    _run_count: int = 0

    def ensure_project(self, checkout: Path) -> None:
        self._raise_scripted_error()
        self.projects.append(checkout)

    def ping(self, checkout: Path) -> None:
        self._raise_scripted_error()
        self.pings.append(checkout)

    def answered_questions(self, thread_id: str) -> list[AnsweredQuestion]:
        self._raise_scripted_error()
        return list(self.answered.get(thread_id, []))

    def rename_thread(self, thread_id: str, title: str) -> None:
        self.renamed.append((thread_id, title))
        if self.metadata_error is not None:
            raise self.metadata_error

    def organize_thread(self, thread_id: str, action: Organize) -> None:
        self.organized.append((thread_id, action))
        if self.metadata_error is not None:
            raise self.metadata_error
        if action is Organize.ARCHIVE and self.archive_error is not None:
            raise self.archive_error

    def metadata_failure(self) -> MetadataFailure | None:
        return self.failure

    def find_thread(self, checkout: Path, branch: str, task_id: str) -> str | None:
        self._raise_scripted_error()
        del checkout, task_id
        return self.threads.get(branch)

    def start_thread(self, checkout: Path, message: str, spec: ThreadSpec) -> ThreadStart:
        self._raise_scripted_error()
        existing = self.threads.get(spec.branch)
        if existing is not None:
            raise ThreadBranchTaken(spec.branch, existing)
        thread_id = f"thread-{len(self.threads) + 1}"
        run_id = self._next_run_id()
        self.threads[spec.branch] = thread_id
        self.states[thread_id] = deque(
            [
                thread_state(
                    thread_id,
                    ThreadStatus.BUSY,
                    branch=spec.branch,
                    latest_run_id=run_id,
                    active_run_id=run_id,
                    worktree_root=self.worktree_root,
                    last_activity=self.clock() if self.clock else None,
                )
            ]
        )
        self.latest_runs[thread_id] = run_id
        self.started.append(StartedThread(checkout, message, spec))
        return ThreadStart(thread_id=thread_id, run_id=run_id)

    def send(self, thread_id: str, message: str) -> SendReceipt:
        self._raise_scripted_error()
        if self.is_send_timing_out:
            timeout = AgentIDEOutcomeUnknown("thread send", "timed out")
            raise timeout
        if thread_id not in self.states:
            error = ThreadNotFound("thread send", thread_id)
            raise error
        self.sent.append(SentMessage(thread_id, message))
        run_id = self._next_run_id()
        self.latest_runs[thread_id] = run_id
        return SendReceipt(run_id=run_id)

    def finish(
        self,
        thread_id: str,
        status: ThreadStatus = ThreadStatus.IDLE,
        last_message: str | None = None,
    ) -> None:
        branch = next(branch for branch, known in self.threads.items() if known == thread_id)
        self.states[thread_id] = deque(
            [
                thread_state(
                    thread_id,
                    status,
                    branch=branch,
                    last_message=last_message,
                    latest_run_id=self.latest_runs[thread_id],
                    worktree_root=self.worktree_root,
                    last_activity=self.clock() if self.clock else None,
                )
            ]
        )

    def show(self, thread_id: str) -> ThreadState:
        self._raise_scripted_error()
        queued = self.states.get(thread_id)
        if not queued:
            error = ThreadNotFound("thread show", thread_id)
            raise error
        return queued.popleft() if len(queued) > 1 else queued[0]

    def _next_run_id(self) -> str:
        self._run_count += 1
        return f"run-{self._run_count}"

    def _raise_scripted_error(self) -> None:
        if self.error is not None:
            error, self.error = self.error, None
            raise error


@dataclass
class FakeCodeHost:
    prs: dict[str, PrRef] = field(default_factory=dict)
    states: dict[str, deque[PrState]] = field(default_factory=dict)
    created: list[CreatedPr] = field(default_factory=list)
    updated_bodies: list[tuple[str, str]] = field(default_factory=list)
    checks: dict[str, list[PrCheck]] = field(default_factory=dict)
    readied: list[str] = field(default_factory=list)
    merged: list[str] = field(default_factory=list)
    error: CodeHostError | None = None
    _pr_count: int = 0

    def create_draft_pr(self, *, base: str, head: str, title: str, body: str) -> PrRef:
        self._raise_scripted_error()
        existing = self.prs.get(head)
        if existing is not None and self._current_state(existing.url) in BLOCKING_PR_STATES:
            raise PrAlreadyExists(head, existing.url)
        created = self._next_pr()
        self.prs[head] = created
        self.states[created.url] = deque([PrState.OPEN])
        self.created.append(CreatedPr(base, head, title, body))
        return created

    def find_pr(self, head: str) -> PrRef | None:
        self._raise_scripted_error()
        return self.prs.get(head)

    def pr_state(self, pr_url: str) -> PrState:
        self._raise_scripted_error()
        queued = self.states.get(pr_url)
        if not queued:
            error = CodeHostError("pr view", f"unknown pull request {pr_url}")
            raise error
        return queued.popleft() if len(queued) > 1 else queued[0]

    def update_pr_body(self, pr_url: str, body: str) -> None:
        self._raise_scripted_error()
        if pr_url not in self.states:
            error = CodeHostError("pr edit", f"unknown pull request {pr_url}")
            raise error
        self.updated_bodies.append((pr_url, body))

    def pr_checks(self, pr_url: str) -> list[PrCheck]:
        self._raise_scripted_error()
        if pr_url not in self.states:
            error = CodeHostError("pr checks", f"unknown pull request {pr_url}")
            raise error
        return list(self.checks.get(pr_url, []))

    def mark_ready(self, pr_url: str) -> None:
        self._raise_scripted_error()
        if pr_url not in self.states:
            error = CodeHostError("pr ready", f"unknown pull request {pr_url}")
            raise error
        self.readied.append(pr_url)

    def merge_pr(self, pr_url: str) -> None:
        self._raise_scripted_error()
        if self._current_state(pr_url) != PrState.OPEN:
            error = CodeHostError("pr merge", f"pull request {pr_url} is not open")
            raise error
        self.merged.append(pr_url)
        self.states[pr_url] = deque([PrState.MERGED])

    def _next_pr(self) -> PrRef:
        self._pr_count += 1
        url = f"https://code.example/o/r/pull/{self._pr_count}"
        return self._next_pr() if url in self.states else PrRef(url=url)

    def _current_state(self, pr_url: str) -> PrState | None:
        queued = self.states.get(pr_url)
        return queued[0] if queued else None

    def _raise_scripted_error(self) -> None:
        if self.error is not None:
            error, self.error = self.error, None
            raise error


@dataclass
class FakeUsageSource:
    by_cwd: dict[Path, list[TokenUsage]] = field(default_factory=dict)
    extra: list[TokenUsage] = field(default_factory=list)
    error: UsageFormatError | None = None
    asked_cwds: list[Path] = field(default_factory=list)
    hits_by_cwd: dict[Path, list[UsageLimitHit]] = field(default_factory=dict)

    def usage_for(self, cwd: Path, since: datetime) -> list[TokenUsage]:
        self._raise_scripted_error()
        self.asked_cwds.append(cwd)
        return [usage for usage in self.by_cwd.get(cwd, []) if usage.at >= since]

    def limit_hits_for(self, cwd: Path, since: datetime) -> list[UsageLimitHit]:
        return [hit for hit in self.hits_by_cwd.get(cwd, []) if hit.at >= since]

    def usage_since(self, since: datetime) -> list[TokenUsage]:
        self._raise_scripted_error()
        everything = [usage for usages in self.by_cwd.values() for usage in usages] + self.extra
        return [usage for usage in everything if usage.at >= since]

    def _raise_scripted_error(self) -> None:
        if self.error is not None:
            error, self.error = self.error, None
            raise error


def claude_composite(reader: UsageSource) -> CompositeUsage:
    return CompositeUsage({CLAUDE_PROVIDER: reader}, default_provider=CLAUDE_PROVIDER)


@dataclass
class FakeNotifier:
    sent: list[str] = field(default_factory=list)
    error: NotifierError | None = None

    def send(self, text: str) -> None:
        if self.error is not None:
            error, self.error = self.error, None
            raise error
        self.sent.append(text)


@dataclass
class FakeRunnerHistory:
    commits: list[LandedCommit] = field(default_factory=list)
    error: SourceControlError | None = None
    calls: list[tuple[Path, str, str]] = field(default_factory=list)

    def commits_missing_from(self, checkout: Path, sha: str, base_ref: str) -> list[LandedCommit]:
        self.calls.append((checkout, sha, base_ref))
        if self.error is not None:
            raise self.error
        return list(self.commits)


def missing_path_error() -> SourceControlError:
    return SourceControlError("git show", "path not found")


def invalid_ref_error() -> SourceControlError:
    return SourceControlError("git diff", "invalid ref")


@dataclass
class FakeSourceControl:
    rebase_outcomes: deque[Clean | Conflict] = field(default_factory=lambda: deque([Clean()]))
    continue_outcomes: deque[Clean | Conflict] = field(default_factory=deque)
    in_progress: bool = False
    fetched_sha: str = "base-sha-1"
    error: SourceControlError | None = None
    files_at_ref: dict[str, str] = field(default_factory=dict)
    fetched: list[tuple[Path, str]] = field(default_factory=list)
    listed: list[tuple[Path, str, str]] = field(default_factory=list)
    read: list[tuple[Path, str, str]] = field(default_factory=list)
    rebased: list[tuple[Path, str]] = field(default_factory=list)
    continued: list[Path] = field(default_factory=list)
    aborted: list[Path] = field(default_factory=list)
    committed: list[tuple[Path, str]] = field(default_factory=list)
    excluded: list[Path] = field(default_factory=list)
    leftovers: tuple[str, ...] = ()
    restored: list[tuple[Path, str, tuple[str, ...], str]] = field(default_factory=list)
    restore_changes: bool = True
    pushed: list[tuple[Path, str]] = field(default_factory=list)
    cleaned: list[tuple[Path, Path, str]] = field(default_factory=list)
    diff_stats: dict[Path, DiffStat] = field(default_factory=dict)
    diff_stat_error: SourceControlError | None = None
    changed: dict[Path, list[str]] = field(default_factory=dict)
    diffed: list[tuple[Path, str]] = field(default_factory=list)

    def rebase_in_progress(self, worktree: Path) -> bool:
        self._raise_scripted_error()
        del worktree
        return self.in_progress

    def fetch_base(self, worktree: Path, base_ref: str) -> str:
        self._raise_scripted_error()
        self.fetched.append((worktree, base_ref))
        return self.fetched_sha

    def list_files_at_ref(self, checkout: Path, ref: str, glob: str) -> list[str]:
        self._raise_scripted_error()
        self.listed.append((checkout, ref, glob))
        return sorted(name for name in self.files_at_ref if PurePosixPath(name).full_match(glob))

    def read_file_at_ref(self, checkout: Path, ref: str, path: str) -> str:
        self._raise_scripted_error()
        self.read.append((checkout, ref, path))
        if path not in self.files_at_ref:
            raise missing_path_error()
        return self.files_at_ref[path]

    def rebase(self, worktree: Path, base_ref: str) -> Clean | Conflict:
        self._raise_scripted_error()
        self.rebased.append((worktree, base_ref))
        return self._settle(self.rebase_outcomes)

    def continue_rebase(self, worktree: Path) -> Clean | Conflict:
        self._raise_scripted_error()
        self.continued.append(worktree)
        return self._settle(self.continue_outcomes)

    def abort_rebase(self, worktree: Path) -> None:
        self._raise_scripted_error()
        self.aborted.append(worktree)
        self.in_progress = False

    def commit_leftovers(self, worktree: Path, message: str) -> bool:
        self._raise_scripted_error()
        self.committed.append((worktree, message))
        return True

    def exclude_scratch(self, worktree: Path) -> bool:
        self._raise_scripted_error()
        self.excluded.append(worktree)
        return True

    def leftover_paths(self, worktree: Path) -> tuple[str, ...]:
        self._raise_scripted_error()
        del worktree
        return self.leftovers

    def restore_paths(self, worktree: Path, ref: str, paths: list[str], message: str) -> bool:
        self._raise_scripted_error()
        self.restored.append((worktree, ref, tuple(paths), message))
        return self.restore_changes

    def push(self, worktree: Path, branch: str) -> None:
        self._raise_scripted_error()
        self.pushed.append((worktree, branch))

    def clean_up(self, checkout: Path, worktree: Path, branch: str) -> None:
        self._raise_scripted_error()
        self.cleaned.append((checkout, worktree, branch))

    def diff_stat(self, worktree: Path, base_sha: str) -> DiffStat:
        if self.diff_stat_error is not None:
            raise self.diff_stat_error
        if base_sha.startswith("-"):
            raise invalid_ref_error()
        self.diffed.append((worktree, base_sha))
        return self.diff_stats.get(worktree, DiffStat(files=0, added=0, removed=0))

    def changed_files(self, worktree: Path, base_sha: str) -> list[str]:
        if base_sha.startswith("-"):
            raise invalid_ref_error()
        return list(self.changed.get(worktree, []))

    def _settle(self, outcomes: deque[Clean | Conflict]) -> Clean | Conflict:
        if not outcomes:
            outcome: Clean | Conflict = Clean()
        else:
            outcome = outcomes.popleft() if len(outcomes) > 1 else outcomes[0]
        self.in_progress = isinstance(outcome, Conflict)
        return outcome

    def _raise_scripted_error(self) -> None:
        if self.error is not None:
            error, self.error = self.error, None
            raise error


@dataclass
class FakeTickRunner:
    result: TickRun = field(default_factory=lambda: TickRun(0, None))
    on_run: Callable[[], None] | None = None
    calls: list[FactoryConfig] = field(default_factory=list)

    def __call__(self, config: FactoryConfig) -> TickRun:
        self.calls.append(config)
        if self.on_run is not None:
            self.on_run()
        return self.result
