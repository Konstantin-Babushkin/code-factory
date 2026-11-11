import hashlib

from factories import FIXED_NOW, make_task
from journals import created, dispatch, end, line

from code_factory.models import DiffStat, FailureKind, JournalEntry, Pipeline, Task
from code_factory.pipeline import default_pipeline
from code_factory.scoring import (
    ReplayFixture,
    TaskHistory,
    pipeline_hash,
    prompt_hash,
    replay_fixture,
    run_scores,
    task_outcome,
)
from code_factory.status import Status

PIPELINE = default_pipeline()
DIFF = DiffStat(files=2, added=30, removed=4)


def history(
    journal: list[JournalEntry], task: Task | None = None, pipeline: Pipeline = PIPELINE
) -> TaskHistory:
    return TaskHistory(task=task or make_task(Status.DONE), journal=journal, pipeline=pipeline)


def test_a_run_spans_its_start_line_to_its_end_line_and_takes_the_end_lines_facts() -> None:
    journal = [
        created(0, "run_checks"),
        dispatch(1, "run_checks", "run_checks:1"),
        end(
            4,
            "run_checks",
            "run_checks:1",
            "implement",
            Status.QUEUED,
            failure=FailureKind.CHECKS_FAILED,
            cost_usd=0.5,
            models=["m1"],
            diff=DIFF,
            runner_sha="abc",
        ),
    ]

    [score] = run_scores(history(journal))

    assert score.stage == "run_checks"
    assert score.run_id == "run_checks:1"
    assert score.started_at == FIXED_NOW.replace(minute=1)
    assert score.ended_at == FIXED_NOW.replace(minute=4)
    assert score.failure is FailureKind.CHECKS_FAILED
    assert (score.cost_usd, score.models, score.diff, score.runner_sha) == (
        0.5,
        ["m1"],
        DIFF,
        "abc",
    )


def test_a_run_without_an_end_line_has_no_end() -> None:
    [score] = run_scores(history([dispatch(1, "implement", "implement:1")]))

    assert score.ended_at is None
    assert score.failure is None


def test_a_hold_and_resume_inside_a_run_is_one_run() -> None:
    held = line(2, "implement", Status.RUNNING, "implement", Status.HELD, run_id="implement:1")
    resumed = line(3, "implement", Status.HELD, "implement", Status.RUNNING, run_id="implement:1")
    journal = [
        dispatch(1, "implement", "implement:1"),
        held,
        resumed,
        end(5, "implement", "implement:1", "rebase", Status.QUEUED),
    ]

    [score] = run_scores(history(journal))

    assert score.started_at == FIXED_NOW.replace(minute=1)
    assert score.ended_at == FIXED_NOW.replace(minute=5)


def test_an_end_line_whose_start_line_is_missing_still_scores_the_run() -> None:
    [score] = run_scores(history([end(5, "implement", "implement:1", "rebase", Status.QUEUED)]))

    assert score.started_at is None
    assert score.stage == "implement"
    assert score.ended_at == FIXED_NOW.replace(minute=5)


def test_a_rerun_after_a_retry_reusing_a_run_id_is_a_second_run() -> None:
    journal = [
        dispatch(1, "implement", "implement:1"),
        end(2, "implement", "implement:1", "implement", Status.FAILED),
        dispatch(3, "implement", "implement:1"),
        end(4, "implement", "implement:1", "rebase", Status.QUEUED),
    ]

    assert len(run_scores(history(journal))) == 2


def test_lines_outside_a_run_score_nothing() -> None:
    journal = [
        created(0, "discuss"),
        line(1, "discuss", Status.QUEUED, "discuss", Status.HELD),
        line(2, "human_review", Status.WAITING, "implement", Status.QUEUED),
    ]

    assert run_scores(history(journal)) == []


def test_run_scores_carry_the_pipeline_hash_and_the_prompt_hash_of_their_stage() -> None:
    journal = [
        dispatch(1, "run_checks", "run_checks:1"),
        end(2, "run_checks", "run_checks:1", "ai_review", Status.QUEUED),
        dispatch(3, "ai_review", "ai_review:1"),
        end(4, "ai_review", "ai_review:1", "acceptance_run", Status.QUEUED),
    ]

    command, agent = run_scores(history(journal))

    assert command.prompt_hash is None
    assert agent.prompt_hash == hashlib.sha256(PIPELINE.prompts["ai_review"].encode()).hexdigest()
    assert command.pipeline_hash == agent.pipeline_hash == pipeline_hash(PIPELINE)


def test_equal_pipelines_hash_equal_and_one_changed_stage_field_changes_the_hash() -> None:
    stages = list(PIPELINE.stages)
    changed = stages[0].model_copy(update={"on_fail": "plan"})
    other = Pipeline(stages=[changed, *stages[1:]], prompts=PIPELINE.prompts)

    assert pipeline_hash(Pipeline(stages=stages, prompts=PIPELINE.prompts)) == pipeline_hash(
        PIPELINE
    )
    assert pipeline_hash(other) != pipeline_hash(PIPELINE)


def test_a_changed_prompt_changes_only_its_stage_hash() -> None:
    prompts = {**PIPELINE.prompts, "plan": PIPELINE.prompts["plan"] + "\nextra"}
    other = Pipeline(stages=PIPELINE.stages, prompts=prompts)

    assert prompt_hash(other, "plan") != prompt_hash(PIPELINE, "plan")
    assert prompt_hash(other, "discuss") == prompt_hash(PIPELINE, "discuss")
    assert pipeline_hash(other) == pipeline_hash(PIPELINE)


def test_a_stage_without_a_prompt_has_no_prompt_hash() -> None:
    assert prompt_hash(PIPELINE, "run_checks") is None


FINISHED_JOURNAL = [
    created(0, "implement"),
    dispatch(10, "implement", "implement:1"),
    end(20, "implement", "implement:1", "human_review", Status.QUEUED, diff=DIFF, runner_sha="r2"),
    dispatch(30, "human_review", "human_review:1"),
    end(
        40,
        "human_review",
        "human_review:1",
        "human_review",
        Status.WAITING,
        diff=DiffStat(files=3, added=40, removed=5),
        runner_sha="r1",
    ),
    line(
        50,
        "human_review",
        Status.WAITING,
        "implement",
        Status.QUEUED,
        failure=FailureKind.HUMAN_REJECTED,
    ),
    dispatch(60, "implement", "implement:2"),
    end(70, "implement", "implement:2", "human_review", Status.QUEUED),
    line(120, "human_review", Status.WAITING, None, Status.DONE),
]


def test_a_finished_task_reports_cycle_time_time_to_pr_cost_runs_and_rejects() -> None:
    task = make_task(Status.DONE).model_copy(update={"cost_usd": 2.5, "pr_url": "u"})

    outcome = task_outcome(history(FINISHED_JOURNAL, task))

    assert outcome.is_finished is True
    assert outcome.cycle_minutes == 120.0
    assert outcome.minutes_to_pr == 40.0
    assert outcome.finished_at == FIXED_NOW.replace(hour=12)
    assert outcome.cost_usd == 2.5
    assert outcome.runs == 3
    assert outcome.runs_per_stage == {"implement": 2, "human_review": 1}
    assert outcome.human_rejects == 1
    assert outcome.diff == DiffStat(files=3, added=40, removed=5)
    assert outcome.runner_shas == ["r1", "r2"]
    assert outcome.pipeline_hash == pipeline_hash(PIPELINE)


def test_an_unfinished_task_has_no_cycle_time_and_no_pr_time_before_the_gate() -> None:
    journal = [created(0, "implement"), dispatch(5, "implement", "implement:1")]
    task = make_task(Status.RUNNING, stage="implement")

    outcome = task_outcome(history(journal, task))

    assert outcome.is_finished is False
    assert outcome.cycle_minutes is None
    assert outcome.minutes_to_pr is None
    assert outcome.finished_at is None
    assert outcome.diff is None


def test_a_task_with_an_empty_journal_has_no_times() -> None:
    outcome = task_outcome(history([], make_task(Status.QUEUED)))

    assert (outcome.cycle_minutes, outcome.minutes_to_pr, outcome.runs) == (None, None, 0)


def test_the_replay_fixture_bundles_task_facts_run_scores_and_prompt_hashes() -> None:
    task = make_task(Status.DONE).model_copy(
        update={"base_sha": "sha1", "pr_url": "https://example.test/pull/1", "source": "debt-1"}
    )

    fixture = replay_fixture(history(FINISHED_JOURNAL, task))

    assert isinstance(fixture, ReplayFixture)
    assert (fixture.task_id, fixture.base_sha, fixture.pr_url) == (
        "T-0001",
        "sha1",
        "https://example.test/pull/1",
    )
    assert fixture.source == "debt-1"
    assert fixture.outcome == task_outcome(history(FINISHED_JOURNAL, task))
    assert fixture.runs == run_scores(history(FINISHED_JOURNAL, task))
    assert fixture.prompt_hashes == {name: prompt_hash(PIPELINE, name) for name in PIPELINE.prompts}
