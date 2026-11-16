from datetime import timedelta

import pytest
from factories import FIXED_NOW, make_config, make_pipeline, make_task

from code_factory.lifecycle import DecisionReason, DispatchDecision, decide_dispatches
from code_factory.models import (
    BudgetConfig,
    FactoryConfig,
    GateMode,
    Pipeline,
    StageKind,
    StageSpec,
    Task,
    TaskKind,
)
from code_factory.pipeline import default_pipeline
from code_factory.status import PARKED_STATUSES, Status

S = Status
R = DecisionReason
PIPELINE = default_pipeline()
TASK_CAPPED = make_config().model_copy(update={"budget_usd": BudgetConfig(per_task=15.0)})


def task(number: int, status: Status, *, stage: str = "discuss", **fields: object) -> Task:
    resume_status = S.RUNNING if status in PARKED_STATUSES else None
    base = make_task(status, stage=stage, task_id=f"T-{number:04d}", resume_status=resume_status)
    return base.model_copy(update=fields)


def decide(
    tasks: list[Task],
    config: FactoryConfig | None = None,
    pipeline: Pipeline = PIPELINE,
    *,
    is_day_over_budget: bool = False,
    is_draining: bool = False,
    is_usage_paused: bool = False,
) -> list[DispatchDecision]:
    pipelines = {t.id: pipeline for t in tasks}
    return decide_dispatches(
        tasks,
        pipelines,
        config or make_config(),
        FIXED_NOW,
        is_day_over_budget,
        is_draining,
        is_usage_paused=is_usage_paused,
    )


def decision_for(decisions: list[DispatchDecision], number: int) -> DispatchDecision:
    (match,) = [d for d in decisions if d.task_id == f"T-{number:04d}"]
    return match


def reviews(count: int, first: int = 1) -> list[Task]:
    return [task(n, S.WAITING, stage="human_review") for n in range(first, first + count)]


def test_queued_task_dispatches_its_own_stage_when_slot_free() -> None:
    decisions = decide([task(1, S.QUEUED, stage="plan")])

    assert decisions == [DispatchDecision("T-0001", "plan", R.SLOT_FREE)]


def test_feature_dispatches_before_debt_with_better_priority() -> None:
    debt = task(1, S.QUEUED, kind=TaskKind.DEBT, priority=1)
    feature = task(2, S.QUEUED, kind=TaskKind.FEATURE, priority=3)

    decisions = decide([debt, feature], make_config(max_running=1))

    assert decision_for(decisions, 2).reason is R.SLOT_FREE
    assert decision_for(decisions, 1).reason is R.MAX_RUNNING


def test_lower_priority_number_dispatches_first() -> None:
    low = task(1, S.QUEUED, priority=3)
    high = task(2, S.QUEUED, priority=1)

    decisions = decide([low, high], make_config(max_running=1))

    assert decision_for(decisions, 2).reason is R.SLOT_FREE
    assert decision_for(decisions, 1).reason is R.MAX_RUNNING


def test_older_created_at_dispatches_first_on_equal_priority() -> None:
    newer = task(1, S.QUEUED, created_at=FIXED_NOW + timedelta(hours=1))
    older = task(2, S.QUEUED, created_at=FIXED_NOW)

    decisions = decide([newer, older], make_config(max_running=1))

    assert decision_for(decisions, 2).reason is R.SLOT_FREE
    assert decision_for(decisions, 1).reason is R.MAX_RUNNING


def test_max_running_counts_running_tasks_of_any_stage() -> None:
    running = [
        task(1, S.RUNNING, stage="discuss"),
        task(2, S.RUNNING, stage="implement"),
        task(3, S.RUNNING, stage="run_checks"),
    ]

    decisions = decide([*running, task(4, S.QUEUED)], make_config(max_running=3))

    assert decision_for(decisions, 4) == DispatchDecision("T-0004", None, R.MAX_RUNNING)


def test_waiting_task_does_not_count_as_running() -> None:
    decisions = decide(
        [task(1, S.WAITING, stage="human_review"), task(2, S.QUEUED)], make_config(max_running=1)
    )

    assert decision_for(decisions, 2).reason is R.SLOT_FREE


def test_decisions_count_against_caps() -> None:
    queued = [task(1, S.QUEUED), task(2, S.QUEUED), task(3, S.QUEUED)]

    decisions = decide(queued, make_config(max_running=2))

    assert [d.reason for d in decisions] == [R.SLOT_FREE, R.SLOT_FREE, R.MAX_RUNNING]


def test_stage_cap_limits_only_the_stage_it_names() -> None:
    tasks = [
        task(1, S.RUNNING, stage="implement"),
        task(2, S.QUEUED, stage="implement"),
        task(3, S.QUEUED, stage="discuss"),
    ]

    decisions = decide(tasks, make_config(stage_caps={"implement": 1}))

    assert decision_for(decisions, 2) == DispatchDecision("T-0002", None, R.STAGE_CAP)
    assert decision_for(decisions, 3) == DispatchDecision("T-0003", "discuss", R.SLOT_FREE)


def test_missing_stage_cap_means_only_max_running() -> None:
    tasks = [task(1, S.RUNNING, stage="implement"), task(2, S.QUEUED, stage="implement")]

    decisions = decide(tasks, make_config(max_running=2, stage_caps={"discuss": 1}))

    assert decision_for(decisions, 2).reason is R.SLOT_FREE


def test_wip_cap_blocks_the_stage_after_the_last_gate_at_the_cap() -> None:
    decisions = decide([*reviews(5), task(6, S.QUEUED, stage="implement")])

    assert decision_for(decisions, 6) == DispatchDecision("T-0006", None, R.WIP_CAP)


def test_wip_cap_allows_the_capped_stage_below_the_cap() -> None:
    decisions = decide([*reviews(4), task(6, S.QUEUED, stage="implement")])

    assert decision_for(decisions, 6).reason is R.SLOT_FREE


@pytest.mark.parametrize("stage", ["discuss", "run_checks"])
def test_other_stages_still_dispatch_at_the_wip_cap(stage: str) -> None:
    decisions = decide([*reviews(5), task(6, S.QUEUED, stage=stage)])

    assert decision_for(decisions, 6) == DispatchDecision("T-0006", stage, R.SLOT_FREE)


def test_wip_cap_counts_only_tasks_waiting_at_a_publish_pr_stage() -> None:
    waiting_elsewhere = [task(n, S.WAITING, stage="plan") for n in range(1, 6)]

    decisions = decide([*waiting_elsewhere, task(6, S.QUEUED, stage="implement")])

    assert decision_for(decisions, 6).reason is R.SLOT_FREE


def test_wip_cap_is_checked_before_stage_cap_and_max_running() -> None:
    tasks = [
        *reviews(5),
        task(6, S.RUNNING, stage="implement"),
        task(7, S.QUEUED, stage="implement"),
    ]

    decisions = decide(
        tasks, make_config(wip_review_cap=5, max_running=1, stage_caps={"implement": 1})
    )

    assert decision_for(decisions, 7).reason is R.WIP_CAP


def test_stage_cap_is_checked_before_max_running() -> None:
    tasks = [task(1, S.RUNNING, stage="implement"), task(2, S.QUEUED, stage="implement")]

    decisions = decide(tasks, make_config(max_running=1, stage_caps={"implement": 1}))

    assert decision_for(decisions, 2).reason is R.STAGE_CAP


def command(name: str, gate: GateMode = GateMode.NONE) -> StageSpec:
    return StageSpec(name=name, kind=StageKind.COMMAND, gate=gate)


SHIP = StageSpec(name="ship", kind=StageKind.PUBLISH_PR, gate=GateMode.HUMAN)


def test_pipeline_without_publish_pr_never_returns_wip_cap() -> None:
    no_pr = make_pipeline(command("a"), command("b"))
    tasks = [task(n, S.WAITING, stage="b") for n in range(1, 8)] + [task(8, S.QUEUED, stage="a")]

    decisions = decide(tasks, pipeline=no_pr)

    assert decision_for(decisions, 8).reason is R.SLOT_FREE


def test_only_gate_at_stage_zero_caps_stage_one() -> None:
    gated_first = make_pipeline(command("a", GateMode.HUMAN), command("b"), command("c"), SHIP)
    tasks = [
        *[task(n, S.WAITING, stage="ship") for n in range(1, 6)],
        task(6, S.QUEUED, stage="b"),
        task(7, S.QUEUED, stage="c"),
        task(8, S.QUEUED, stage="a"),
    ]

    decisions = decide(tasks, pipeline=gated_first)

    assert decision_for(decisions, 6).reason is R.WIP_CAP
    assert decision_for(decisions, 7).reason is R.SLOT_FREE
    assert decision_for(decisions, 8).reason is R.SLOT_FREE


def test_no_gate_before_publish_pr_caps_the_first_stage() -> None:
    ungated = make_pipeline(command("a"), command("b"), SHIP)
    tasks = [*[task(n, S.WAITING, stage="ship") for n in range(1, 6)], task(6, S.QUEUED, stage="a")]

    decisions = decide(tasks, pipeline=ungated)

    assert decision_for(decisions, 6).reason is R.WIP_CAP


def test_wip_cap_reads_each_tasks_own_pinned_pipeline() -> None:
    gated_first = make_pipeline(command("implement", GateMode.HUMAN), command("b"), SHIP)
    waiting = reviews(5)
    pinned = task(6, S.QUEUED, stage="implement")
    default = task(7, S.QUEUED, stage="implement")
    pipelines = {t.id: PIPELINE for t in waiting} | {"T-0006": gated_first, "T-0007": PIPELINE}

    decisions = decide_dispatches([*waiting, pinned, default], pipelines, make_config(), FIXED_NOW)

    assert decision_for(decisions, 6).reason is R.SLOT_FREE
    assert decision_for(decisions, 7).reason is R.WIP_CAP


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (S.HELD, R.HELD),
        (S.RUNNING, R.RUNNING),
        (S.DONE, R.TERMINAL),
        (S.CANCELLED, R.TERMINAL),
        (S.WAITING, R.NOT_DISPATCHABLE),
        (S.BLOCKED, R.NOT_DISPATCHABLE),
        (S.FAILED, R.NOT_DISPATCHABLE),
    ],
    ids=lambda value: str(value),
)
def test_non_candidates_skip_with_reason(status: Status, reason: DecisionReason) -> None:
    decisions = decide([task(1, status)])

    assert decisions == [DispatchDecision("T-0001", None, reason)]


def test_every_task_gets_exactly_one_decision() -> None:
    tasks = [
        task(1, S.DONE),
        task(2, S.QUEUED, priority=3),
        task(3, S.HELD),
        task(4, S.QUEUED, priority=1),
        task(5, S.BLOCKED),
    ]

    decisions = decide(tasks)

    assert [d.task_id for d in decisions] == ["T-0004", "T-0002", "T-0001", "T-0003", "T-0005"]
    assert sorted(d.task_id for d in decisions) == sorted(t.id for t in tasks)


def test_input_order_does_not_change_decisions() -> None:
    tasks = [task(n, S.QUEUED, priority=n) for n in range(1, 6)]

    forward = decide(tasks, make_config(max_running=2))
    backward = decide(list(reversed(tasks)), make_config(max_running=2))

    assert forward == backward


def test_backoff_skips_a_task_whose_end_is_one_second_ahead() -> None:
    waiting_out = task(1, S.QUEUED, not_before=FIXED_NOW + timedelta(seconds=1))

    assert decide([waiting_out]) == [DispatchDecision("T-0001", None, R.BACKOFF)]


def test_backoff_ending_exactly_now_is_dispatchable() -> None:
    due = task(1, S.QUEUED, not_before=FIXED_NOW)

    assert decide([due]) == [DispatchDecision("T-0001", "discuss", R.SLOT_FREE)]


def test_backoff_that_ended_a_second_ago_is_dispatchable() -> None:
    due = task(1, S.QUEUED, not_before=FIXED_NOW - timedelta(seconds=1))

    assert decide([due])[0].reason is R.SLOT_FREE


def test_a_backed_off_task_does_not_take_the_running_slot() -> None:
    waiting_out = task(1, S.QUEUED, priority=1, not_before=FIXED_NOW + timedelta(minutes=5))
    ready = task(2, S.QUEUED, priority=3)

    decisions = decide([waiting_out, ready], make_config(max_running=1))

    assert decision_for(decisions, 1).reason is R.BACKOFF
    assert decision_for(decisions, 2).reason is R.SLOT_FREE


def test_task_budget_skips_a_task_that_spent_exactly_the_limit() -> None:
    spent = task(1, S.QUEUED, cost_usd=15.0)

    assert decide([spent], TASK_CAPPED) == [DispatchDecision("T-0001", None, R.TASK_BUDGET)]


def test_without_a_task_cap_any_spend_still_dispatches() -> None:
    spent = task(1, S.QUEUED, cost_usd=1_000_000.0)

    assert decide([spent])[0].reason is R.SLOT_FREE


def test_task_budget_lets_a_task_one_micro_dollar_under_the_limit_dispatch() -> None:
    under = task(1, S.QUEUED, cost_usd=14.999999)

    assert decide([under], TASK_CAPPED)[0].reason is R.SLOT_FREE


def test_day_budget_skips_every_queued_task_and_keeps_other_reasons() -> None:
    tasks = [
        task(1, S.QUEUED),
        task(2, S.QUEUED, stage="plan"),
        task(3, S.HELD),
        task(4, S.RUNNING),
        task(5, S.WAITING),
    ]

    decisions = decide(tasks, is_day_over_budget=True)

    assert decision_for(decisions, 1) == DispatchDecision("T-0001", None, R.DAILY_BUDGET)
    assert decision_for(decisions, 2) == DispatchDecision("T-0002", None, R.DAILY_BUDGET)
    assert decision_for(decisions, 3).reason is R.HELD
    assert decision_for(decisions, 4).reason is R.RUNNING
    assert decision_for(decisions, 5).reason is R.NOT_DISPATCHABLE


def test_day_budget_is_off_by_default() -> None:
    assert decide([task(1, S.QUEUED)])[0].reason is R.SLOT_FREE


def test_day_budget_is_checked_before_task_budget_and_backoff() -> None:
    both = task(1, S.QUEUED, cost_usd=15.0, not_before=FIXED_NOW + timedelta(minutes=1))

    assert decide([both], is_day_over_budget=True)[0].reason is R.DAILY_BUDGET


def test_task_budget_is_checked_before_backoff() -> None:
    both = task(1, S.QUEUED, cost_usd=15.0, not_before=FIXED_NOW + timedelta(minutes=1))

    assert decide([both], TASK_CAPPED)[0].reason is R.TASK_BUDGET


def test_backoff_is_checked_before_the_slot_rules() -> None:
    waiting_out = task(6, S.QUEUED, stage="implement", not_before=FIXED_NOW + timedelta(minutes=1))
    tasks = [*reviews(5), waiting_out]

    assert decision_for(decide(tasks), 6).reason is R.BACKOFF


def test_drain_holds_back_a_task_that_never_started_and_lets_a_started_one_continue() -> None:
    fresh = task(1, S.QUEUED)
    started = task(2, S.QUEUED, stage="plan", thread_id="thread-1")

    decisions = decide([fresh, started], is_draining=True)

    assert decision_for(decisions, 1) == DispatchDecision("T-0001", None, R.DRAINING)
    assert decision_for(decisions, 2) == DispatchDecision("T-0002", "plan", R.SLOT_FREE)


def test_drain_does_not_use_a_slot_for_a_task_it_holds_back() -> None:
    config = make_config().model_copy(update={"max_running": 1})
    fresh = task(1, S.QUEUED, priority=1)
    started = task(2, S.QUEUED, stage="plan", thread_id="thread-1", priority=2)

    decisions = decide([fresh, started], config, is_draining=True)

    assert decision_for(decisions, 2).reason is R.SLOT_FREE


def test_without_drain_a_task_that_never_started_dispatches() -> None:
    assert decide([task(1, S.QUEUED)])[0].reason is R.SLOT_FREE


def test_drain_is_checked_before_the_budgets() -> None:
    fresh = task(1, S.QUEUED, cost_usd=15.0)

    assert decide([fresh], TASK_CAPPED, is_day_over_budget=True, is_draining=True)[0].reason is (
        R.DRAINING
    )


def test_usage_limit_pause_skips_dispatch() -> None:
    tasks = [
        task(1, S.QUEUED),
        task(2, S.QUEUED, stage="plan", not_before=FIXED_NOW + timedelta(minutes=1)),
        task(3, S.QUEUED, cost_usd=15.0),
        task(4, S.QUEUED, thread_id="thread-1"),
        task(5, S.RUNNING),
        task(6, S.HELD),
    ]

    decisions = decide(tasks, TASK_CAPPED, is_usage_paused=True, is_draining=True)

    for number in (1, 2, 3, 4):
        assert decision_for(decisions, number).reason is R.USAGE_LIMIT
        assert decision_for(decisions, number).stage is None
    assert decision_for(decisions, 5).reason is R.RUNNING
    assert decision_for(decisions, 6).reason is R.HELD


def test_usage_limit_pause_is_checked_before_day_budget() -> None:
    assert decide([task(1, S.QUEUED)], is_usage_paused=True, is_day_over_budget=True)[0].reason is (
        R.USAGE_LIMIT
    )


def test_without_a_usage_limit_pause_dispatch_is_normal() -> None:
    assert decide([task(1, S.QUEUED)], is_usage_paused=False)[0].reason is R.SLOT_FREE
