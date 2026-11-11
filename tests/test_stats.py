from factories import make_task
from journals import created, dispatch, end

from code_factory.models import FailureKind, JournalEntry
from code_factory.pipeline import default_pipeline
from code_factory.scoring import RunScore, TaskHistory, prompt_hash, run_scores
from code_factory.stats import (
    RecurringFailure,
    StageStats,
    recurring_failures,
    stage_stats,
    stats_report,
)
from code_factory.status import Status

PIPELINE = default_pipeline()


def history_of(
    task_id: str, journal: list[JournalEntry], status: Status = Status.DONE
) -> TaskHistory:
    return TaskHistory(
        task=make_task(status, task_id=task_id, stage="run_checks"),
        journal=journal,
        pipeline=PIPELINE,
    )


def checks_run(
    number: int,
    *,
    failure: FailureKind | None = None,
    minutes: int = 0,
) -> list[JournalEntry]:
    run_id = f"run_checks:{number}"
    return [
        dispatch(minutes + 1, "run_checks", run_id),
        end(
            minutes + 2,
            "run_checks",
            run_id,
            "run_checks" if failure else "ai_review",
            Status.QUEUED,
            failure=failure,
        ),
    ]


def scores_of(*histories: TaskHistory) -> list[RunScore]:
    return [score for history in histories for score in run_scores(history)]


def only_stage(scores: list[RunScore]) -> StageStats:
    [row] = stage_stats(scores)
    return row


def test_fail_rate_counts_failed_runs_over_ended_runs() -> None:
    journal = [
        *checks_run(1, failure=FailureKind.CHECKS_FAILED),
        *checks_run(2, minutes=10),
    ]

    row = only_stage(scores_of(history_of("T-0001", journal)))

    assert (row.stage, row.runs, row.failed, row.fail_rate) == ("run_checks", 2, 1, 0.5)
    assert row.failures == {FailureKind.CHECKS_FAILED: 1}
    assert (row.tasks, row.runs_per_task) == (1, 2.0)


def test_runs_still_in_flight_do_not_count_toward_the_fail_rate() -> None:
    journal = [*checks_run(1), dispatch(10, "run_checks", "run_checks:2")]

    row = only_stage(scores_of(history_of("T-0001", journal, Status.RUNNING)))

    assert (row.runs, row.failed, row.fail_rate) == (1, 0, 0.0)


def test_a_stage_with_no_ended_run_has_a_zero_row() -> None:
    row = only_stage(scores_of(history_of("T-0001", [dispatch(1, "run_checks", "run_checks:1")])))

    assert (row.runs, row.fail_rate, row.tasks, row.runs_per_task) == (0, 0.0, 0, 0.0)


def test_runs_per_task_averages_over_the_tasks_that_ran_the_stage() -> None:
    first = history_of("T-0001", [*checks_run(1), *checks_run(2, minutes=5)])
    second = history_of("T-0002", checks_run(1))

    row = only_stage(scores_of(first, second))

    assert (row.tasks, row.runs, row.runs_per_task) == (2, 3, 1.5)


def test_stage_rows_follow_the_first_run_across_tasks() -> None:
    review = [
        dispatch(1, "ai_review", "ai_review:1"),
        end(2, "ai_review", "ai_review:1", None, Status.DONE),
    ]
    first = history_of("T-0001", review)
    second = history_of("T-0002", checks_run(1))

    assert [row.stage for row in stage_stats(scores_of(first, second))] == [
        "ai_review",
        "run_checks",
    ]


def test_failure_kinds_are_counted_per_kind() -> None:
    journal = [
        *checks_run(1, failure=FailureKind.CHECKS_FAILED),
        *checks_run(2, failure=FailureKind.RUN_ERROR, minutes=5),
        *checks_run(3, failure=FailureKind.CHECKS_FAILED, minutes=10),
    ]

    row = only_stage(scores_of(history_of("T-0001", journal)))

    assert row.failures == {FailureKind.CHECKS_FAILED: 2, FailureKind.RUN_ERROR: 1}


def test_a_stage_lists_the_distinct_prompt_hashes_it_ran_with() -> None:
    review = [
        dispatch(1, "ai_review", "ai_review:1"),
        end(2, "ai_review", "ai_review:1", None, Status.DONE),
    ]

    row = only_stage(scores_of(history_of("T-0001", review), history_of("T-0002", review)))

    assert row.prompt_hashes == [prompt_hash(PIPELINE, "ai_review")]


def test_a_command_stage_has_no_prompt_hash() -> None:
    row = only_stage(scores_of(history_of("T-0001", checks_run(1))))

    assert row.prompt_hashes == []


def test_an_empty_store_gives_empty_lists() -> None:
    report = stats_report([], [], flag_after=3)

    assert (report.stages, report.tasks, report.unreadable) == ([], [], [])


def test_tasks_are_listed_by_id_and_unreadable_tasks_are_passed_through() -> None:
    later = history_of("T-0002", checks_run(1))
    earlier = history_of("T-0001", checks_run(1))

    report = stats_report([later, earlier], ["T-0003: line 2 is not a journal entry"], flag_after=3)

    assert [outcome.task_id for outcome in report.tasks] == ["T-0001", "T-0002"]
    assert report.unreadable == ["T-0003: line 2 is not a journal entry"]
    assert report.stages[0].runs == 2


def test_the_report_dumps_to_json_with_enum_values() -> None:
    journal = created(0, "run_checks"), *checks_run(1, failure=FailureKind.CHECKS_FAILED)

    dumped = stats_report([history_of("T-0001", list(journal))], [], flag_after=3).model_dump_json()

    assert '"checks_failed":1' in dumped


def failing_history(task_id: str, stage: str, kind: FailureKind, times: int = 1) -> TaskHistory:
    journal: list[JournalEntry] = []
    for number in range(1, times + 1):
        run_id = f"{stage}:{number}"
        journal += [
            dispatch(number * 10, stage, run_id),
            end(number * 10 + 1, stage, run_id, stage, Status.QUEUED, failure=kind),
        ]
    return history_of(task_id, journal)


def recurring(flag_after: int, *histories: TaskHistory) -> list[RecurringFailure]:
    return recurring_failures(scores_of(*histories), flag_after)


def test_recurring_a_pair_in_three_distinct_tasks_is_flagged_with_sorted_task_ids() -> None:
    histories = [
        failing_history(task_id, "run_checks", FailureKind.CHECKS_FAILED)
        for task_id in ("T-0003", "T-0001", "T-0002")
    ]

    assert recurring(3, *histories) == [
        RecurringFailure(
            stage="run_checks",
            failure=FailureKind.CHECKS_FAILED,
            task_ids=["T-0001", "T-0002", "T-0003"],
        )
    ]


def test_recurring_a_pair_in_two_tasks_is_not_flagged_at_three() -> None:
    histories = [
        failing_history(task_id, "run_checks", FailureKind.CHECKS_FAILED)
        for task_id in ("T-0001", "T-0002")
    ]

    assert recurring(3, *histories) == []


def test_recurring_one_task_failing_the_same_way_three_times_counts_once() -> None:
    assert recurring(3, failing_history("T-0001", "run_checks", FailureKind.CHECKS_FAILED, 3)) == []


def test_recurring_one_task_failing_three_times_is_flagged_at_threshold_one() -> None:
    [flag] = recurring(1, failing_history("T-0001", "run_checks", FailureKind.CHECKS_FAILED, 3))

    assert flag.task_ids == ["T-0001"]


def test_recurring_different_kinds_on_one_stage_never_merge() -> None:
    histories = [
        failing_history("T-0001", "run_checks", FailureKind.CHECKS_FAILED),
        failing_history("T-0002", "run_checks", FailureKind.CHECKS_FAILED),
        failing_history("T-0003", "run_checks", FailureKind.RUN_ERROR),
        failing_history("T-0004", "run_checks", FailureKind.RUN_ERROR),
    ]

    assert recurring(3, *histories) == []


def test_recurring_the_same_kind_on_two_stages_never_merges() -> None:
    histories = [
        failing_history("T-0001", "run_checks", FailureKind.RUN_ERROR),
        failing_history("T-0002", "run_checks", FailureKind.RUN_ERROR),
        failing_history("T-0003", "ai_review", FailureKind.RUN_ERROR),
    ]

    assert recurring(3, *histories) == []


def test_recurring_threshold_one_lists_every_pair_by_task_count_then_stage_then_kind() -> None:
    histories = [
        failing_history("T-0001", "run_checks", FailureKind.RUN_ERROR),
        failing_history("T-0002", "run_checks", FailureKind.RUN_ERROR),
        failing_history("T-0003", "run_checks", FailureKind.CHECKS_FAILED),
        failing_history("T-0004", "ai_review", FailureKind.RUN_ERROR),
    ]

    flags = recurring(1, *histories)

    assert [(flag.stage, flag.failure.value) for flag in flags] == [
        ("run_checks", "run_error"),
        ("ai_review", "run_error"),
        ("run_checks", "checks_failed"),
    ]


def test_recurring_runs_without_a_failure_are_ignored() -> None:
    assert recurring(1, history_of("T-0001", checks_run(1))) == []


def test_the_report_carries_the_threshold_and_the_recurring_failures() -> None:
    histories = [
        failing_history(f"T-000{number}", "run_checks", FailureKind.CHECKS_FAILED)
        for number in (1, 2)
    ]

    report = stats_report(histories, [], flag_after=2)

    assert report.flag_after == 2
    assert [flag.task_ids for flag in report.recurring] == [["T-0001", "T-0002"]]
