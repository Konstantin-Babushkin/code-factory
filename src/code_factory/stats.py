from collections import Counter
from collections.abc import Sequence

from code_factory.models import FailureKind, FrozenModel
from code_factory.scoring import RunScore, TaskHistory, TaskOutcome, run_scores, task_outcome


class StageStats(FrozenModel):
    stage: str
    runs: int
    failed: int
    fail_rate: float
    tasks: int
    runs_per_task: float
    failures: dict[FailureKind, int]
    prompt_hashes: list[str]


class RecurringFailure(FrozenModel):
    stage: str
    failure: FailureKind
    task_ids: list[str]


class StatsReport(FrozenModel):
    stages: list[StageStats]
    tasks: list[TaskOutcome]
    unreadable: list[str]
    flag_after: int
    recurring: list[RecurringFailure]


def _stage_row(stage: str, scores: Sequence[RunScore]) -> StageStats:
    ended = [score for score in scores if score.ended_at is not None]
    failures = Counter(score.failure for score in ended if score.failure is not None)
    task_count = len({score.task_id for score in ended})
    return StageStats(
        stage=stage,
        runs=len(ended),
        failed=sum(failures.values()),
        fail_rate=sum(failures.values()) / len(ended) if ended else 0.0,
        tasks=task_count,
        runs_per_task=len(ended) / task_count if task_count else 0.0,
        failures=dict(sorted(failures.items(), key=lambda item: (-item[1], item[0].value))),
        prompt_hashes=sorted({score.prompt_hash for score in scores if score.prompt_hash}),
    )


def stage_stats(scores: Sequence[RunScore]) -> list[StageStats]:
    by_stage: dict[str, list[RunScore]] = {}
    for score in scores:
        by_stage.setdefault(score.stage, []).append(score)
    return [_stage_row(stage, stage_scores) for stage, stage_scores in by_stage.items()]


def recurring_failures(scores: Sequence[RunScore], flag_after: int) -> list[RecurringFailure]:
    tasks_by_pair: dict[tuple[str, FailureKind], set[str]] = {}
    for score in scores:
        if score.failure is not None:
            tasks_by_pair.setdefault((score.stage, score.failure), set()).add(score.task_id)
    flagged = [
        RecurringFailure(stage=stage, failure=failure, task_ids=sorted(task_ids))
        for (stage, failure), task_ids in tasks_by_pair.items()
        if len(task_ids) >= flag_after
    ]
    return sorted(flagged, key=lambda flag: (-len(flag.task_ids), flag.stage, flag.failure.value))


def stats_report(
    histories: Sequence[TaskHistory], unreadable: Sequence[str], flag_after: int
) -> StatsReport:
    ordered = sorted(histories, key=lambda history: history.task.id)
    scores = [score for history in ordered for score in run_scores(history)]
    return StatsReport(
        stages=stage_stats(scores),
        tasks=[task_outcome(history) for history in ordered],
        unreadable=list(unreadable),
        flag_after=flag_after,
        recurring=recurring_failures(scores, flag_after),
    )
