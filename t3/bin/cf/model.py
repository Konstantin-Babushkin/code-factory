from dataclasses import dataclass

from cf.jsonvalue import Json


@dataclass(frozen=True, slots=True)
class Run:
    run_id: str
    workflow: str
    version: int | None
    title: str
    status: str
    detail: str | None
    repo: str | None
    started_at: str = ""


@dataclass(frozen=True, slots=True)
class Step:
    name: str
    kind: str
    status: str


@dataclass(frozen=True, slots=True)
class RunDetail:
    run: Run
    steps: tuple[Step, ...]
    result: Json


@dataclass(frozen=True, slots=True)
class StartedRun:
    run_id: str
    status: str


@dataclass(frozen=True, slots=True)
class StoreEntry:
    key: str
    value: Json


@dataclass(frozen=True, slots=True)
class SpendReport:
    time_zone: str
    day_usd: float
    task_usd: dict[str, float]
    unknown_models: tuple[str, ...]
