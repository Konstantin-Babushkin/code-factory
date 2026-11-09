from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from code_factory.models import SendReceipt, ThreadSpec, ThreadStart, ThreadState, ThreadStatus
from code_factory.ports import AgentIDEError, ThreadBranchTaken, ThreadNotFound

FAKE_NOW = datetime(2026, 11, 9, tzinfo=UTC)


def thread_state(
    thread_id: str,
    status: ThreadStatus,
    *,
    branch: str | None,
    last_message: str | None = None,
    latest_run_id: str | None = None,
    active_run_id: str | None = None,
) -> ThreadState:
    return ThreadState(
        thread_id=thread_id,
        status=status,
        last_activity=FAKE_NOW,
        last_message=last_message,
        branch=branch,
        worktree_path=Path("/fake/worktrees") / branch.replace("/", "-") if branch else None,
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


@dataclass
class FakeAgentIDE:
    projects: list[Path] = field(default_factory=list)
    threads: dict[str, str] = field(default_factory=dict)
    states: dict[str, deque[ThreadState]] = field(default_factory=dict)
    started: list[StartedThread] = field(default_factory=list)
    sent: list[SentMessage] = field(default_factory=list)
    error: AgentIDEError | None = None
    _run_count: int = 0

    def ensure_project(self, checkout: Path) -> None:
        self._raise_scripted_error()
        self.projects.append(checkout)

    def find_thread(self, checkout: Path, branch: str) -> str | None:
        self._raise_scripted_error()
        del checkout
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
                )
            ]
        )
        self.started.append(StartedThread(checkout, message, spec))
        return ThreadStart(thread_id=thread_id, run_id=run_id)

    def send(self, thread_id: str, message: str) -> SendReceipt:
        self._raise_scripted_error()
        if thread_id not in self.states:
            error = ThreadNotFound("thread send", thread_id)
            raise error
        self.sent.append(SentMessage(thread_id, message))
        return SendReceipt(run_id=self._next_run_id())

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
