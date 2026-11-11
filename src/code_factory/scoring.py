import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from pydantic import AwareDatetime

from code_factory import lifecycle
from code_factory.models import (
    DiffStat,
    FailureKind,
    FrozenModel,
    JournalEntry,
    Pipeline,
    PrState,
    Task,
    TaskKind,
)
from code_factory.status import Status

SECONDS_PER_MINUTE = 60
MINUTE_DIGITS = 2


@dataclass(frozen=True)
class TaskHistory:
    task: Task
    journal: Sequence[JournalEntry]
    pipeline: Pipeline


class RunScore(FrozenModel):
    task_id: str
    stage: str
    run_id: str | None
    started_at: AwareDatetime | None
    ended_at: AwareDatetime | None
    failure: FailureKind | None
    cost_usd: float | None
    models: list[str]
    diff: DiffStat | None
    runner_sha: str | None
    prompt_hash: str | None
    pipeline_hash: str


class TaskOutcome(FrozenModel):
    task_id: str
    title: str
    kind: TaskKind
    source: str | None
    status: Status
    is_finished: bool
    pr_state: PrState | None
    pr_url: str | None
    base_sha: str | None
    created_at: AwareDatetime
    finished_at: AwareDatetime | None
    pr_gate_at: AwareDatetime | None
    cycle_minutes: float | None
    minutes_to_pr: float | None
    cost_usd: float
    runs: int
    runs_per_stage: dict[str, int]
    human_rejects: int
    diff: DiffStat | None
    runner_shas: list[str]
    pipeline_hash: str


class ReplayFixture(FrozenModel):
    task_id: str
    title: str
    kind: TaskKind
    source: str | None
    base_ref: str
    base_sha: str | None
    pr_url: str | None
    outcome: TaskOutcome
    runs: list[RunScore]
    prompt_hashes: dict[str, str]


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def pipeline_hash(pipeline: Pipeline) -> str:
    stages = [stage.model_dump(mode="json") for stage in pipeline.stages]
    return sha256_hex(json.dumps(stages, sort_keys=True))


def prompt_hash(pipeline: Pipeline, stage: str) -> str | None:
    text = pipeline.prompts.get(stage)
    return None if text is None else sha256_hex(text)


def _stage_of(start: JournalEntry | None, end: JournalEntry | None) -> str | None:
    if end is not None and end.from_stage is not None:
        return end.from_stage
    return None if start is None else start.to_stage


def _run_score(
    history: TaskHistory, start: JournalEntry | None, end: JournalEntry | None
) -> RunScore | None:
    stage = _stage_of(start, end)
    source = end or start
    if stage is None or source is None:
        return None
    return RunScore(
        task_id=history.task.id,
        stage=stage,
        run_id=source.run_id,
        started_at=None if start is None else start.at,
        ended_at=None if end is None else end.at,
        failure=None if end is None else end.failure,
        cost_usd=None if end is None else end.cost_usd,
        models=[] if end is None else end.models,
        diff=None if end is None else end.diff,
        runner_sha=None if end is None else end.runner_sha,
        prompt_hash=prompt_hash(history.pipeline, stage),
        pipeline_hash=pipeline_hash(history.pipeline),
    )


def run_scores(history: TaskHistory) -> list[RunScore]:
    scores: list[RunScore | None] = []
    open_start: JournalEntry | None = None
    for entry in history.journal:
        if lifecycle.starts_run(entry):
            if open_start is not None:
                scores.append(_run_score(history, open_start, None))
            open_start = entry
        elif lifecycle.ends_run(entry):
            is_open_run = open_start is not None and open_start.run_id == entry.run_id
            scores.append(_run_score(history, open_start if is_open_run else None, entry))
            open_start = None if is_open_run else open_start
    if open_start is not None:
        scores.append(_run_score(history, open_start, None))
    return [score for score in scores if score is not None]


def _elapsed(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return round((end - start).total_seconds() / SECONDS_PER_MINUTE, MINUTE_DIGITS)


def task_outcome(history: TaskHistory) -> TaskOutcome:
    task, journal = history.task, history.journal
    scores = run_scores(history)
    first_at = journal[0].at if journal else None
    finished_at = next((e.at for e in journal if lifecycle.is_final_entry(e)), None)
    pr_gate_at = next(
        (e.at for e in journal if lifecycle.enters_pr_gate(e, history.pipeline)), None
    )
    runs_per_stage: dict[str, int] = {}
    for score in scores:
        runs_per_stage[score.stage] = runs_per_stage.get(score.stage, 0) + 1
    diffs = [entry.diff for entry in journal if entry.diff is not None]
    return TaskOutcome(
        task_id=task.id,
        title=task.title,
        kind=task.kind,
        source=task.source,
        status=task.status,
        is_finished=lifecycle.is_finished(task),
        pr_state=task.pr_state,
        pr_url=task.pr_url,
        base_sha=task.base_sha,
        created_at=task.created_at,
        finished_at=finished_at,
        pr_gate_at=pr_gate_at,
        cycle_minutes=_elapsed(first_at, finished_at),
        minutes_to_pr=_elapsed(first_at, pr_gate_at),
        cost_usd=task.cost_usd,
        runs=len(scores),
        runs_per_stage=runs_per_stage,
        human_rejects=sum(1 for entry in journal if entry.failure is FailureKind.HUMAN_REJECTED),
        diff=diffs[-1] if diffs else None,
        runner_shas=sorted({entry.runner_sha for entry in journal if entry.runner_sha}),
        pipeline_hash=pipeline_hash(history.pipeline),
    )


def replay_fixture(history: TaskHistory) -> ReplayFixture:
    task = history.task
    hashes = {name: prompt_hash(history.pipeline, name) for name in history.pipeline.prompts}
    return ReplayFixture(
        task_id=task.id,
        title=task.title,
        kind=task.kind,
        source=task.source,
        base_ref=task.base_ref,
        base_sha=task.base_sha,
        pr_url=task.pr_url,
        outcome=task_outcome(history),
        runs=run_scores(history),
        prompt_hashes={name: digest for name, digest in hashes.items() if digest is not None},
    )
