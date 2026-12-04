from dataclasses import dataclass, field
from pathlib import Path

from cf.errors import GitError, SpendError, T3Error
from cf.jsonvalue import Json
from cf.model import Run, RunDetail, SpendReport, StartedRun, Step, StoreEntry
from cf.ports.t3 import LIVE_STATUSES


@dataclass
class FakeT3:
    runs: list[Run] = field(default_factory=list)
    steps: dict[str, tuple[Step, ...]] = field(default_factory=dict)
    store: dict[str, Json] = field(default_factory=dict)
    existing_project: bool = False
    failing: set[str] = field(default_factory=set)
    started: Json = None
    answered: Json = None
    calls: list[str] = field(default_factory=list)
    details: dict[str, list[RunDetail]] = field(default_factory=dict)

    def _call(self, name: str, *args: str) -> None:
        self.calls.append(" ".join([name, *args]))
        if name in self.failing:
            raise T3Error(f"t3 workflow {name}", 1, f"{name} broke")

    def list_runs(self, *, include_ended: bool) -> list[Run]:
        self._call("list")
        return [r for r in self.runs if include_ended or r.status in LIVE_STATUSES]

    def show_run(self, run_id: str) -> RunDetail:
        self._call("show", run_id)
        scripted = self.details.get(run_id)
        if scripted:
            return scripted.pop(0) if len(scripted) > 1 else scripted[0]
        run = next(r for r in self.runs if r.run_id == run_id)
        return RunDetail(run=run, steps=self.steps.get(run_id, ()), result=None)

    def start_run(self, workflow: str, payload: Json, key: str) -> StartedRun:
        self._call("start", workflow, key)
        self.started = payload
        return StartedRun("new-run", "running")

    def answer_wait(self, run_id: str, wait_name: str, value: Json) -> str:
        self._call("answer", run_id, wait_name)
        self.answered = value
        return "signalled\n"

    def wake_wait(self, run_id: str, wait_name: str) -> None:
        self._call("wake_wait", run_id, wait_name)

    def wake_channel(self, workflow: str, channel: str) -> None:
        self._call("wake_channel", workflow, channel)

    def store_set(self, key: str, value: Json) -> None:
        self._call("store_set", key)
        self.store[key] = value

    def store_delete(self, key: str) -> None:
        self._call("store_delete", key)
        self.store.pop(key, None)

    def store_entries(self, prefix: str) -> list[StoreEntry]:
        self._call("store_entries", prefix)
        return [StoreEntry(k, v) for k, v in self.store.items() if k.startswith(prefix)]

    def add_project(self, checkout: Path) -> bool:
        self._call("add_project", str(checkout))
        return not self.existing_project


@dataclass
class FakeGit:
    fails: bool = False
    cloned: list[tuple[str, Path]] = field(default_factory=list)

    def clone(self, url: str, checkout: Path) -> None:
        if self.fails:
            raise GitError("git clone", 128, "fatal: repository not found")
        checkout.mkdir(parents=True)
        self.cloned.append((url, checkout))


@dataclass
class FakeSpend:
    report_value: SpendReport = field(default_factory=lambda: SpendReport("UTC", 0.0, {}, ()))
    error: SpendError | None = None
    asked: list[list[str]] = field(default_factory=list)

    def report(self, task_ids: list[str]) -> SpendReport:
        self.asked.append(task_ids)
        if self.error is not None:
            raise self.error
        return self.report_value
