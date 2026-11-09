from datetime import timedelta

import pytest
from factories import FIXED_NOW, make_config, make_pipeline, make_task

from code_factory.lifecycle import DecisionReason, DispatchDecision, decide_dispatches
from code_factory.models import (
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


def task(number: int, status: Status, *, stage: str = "discuss", **fields: object) -> Task:
    resume_status = S.RUNNING if status in PARKED_STATUSES else None
    base = make_task(status, stage=stage, task_id=f"T-{number:04d}", resume_status=resume_status)
    return base.model_copy(update=fields)


def decide(
    tasks: list[Task],
    config: FactoryConfig | None = None,
    pipeline: Pipeline = PIPELINE,
) -> list[DispatchDecision]:
    pipelines = {t.id: pipeline for t in tasks}
    return decide_dispatches(tasks, pipelines, config or make_config())


def decision_for(decisions: list[DispatchDecision], number: int) -> DispatchDecision:
    (match,) = [d for d in decisions if d.task_id == f"T-{number:04d}"]
    return match


def reviews(count: int, first: int = 1) -> list[Task]:
    return [task(n, S.WAITING, stage="review") for n in range(first, first + count)]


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
        task(3, S.RUNNING, stage="verify_cmd"),
    ]

    decisions = decide([*running, task(4, S.QUEUED)], make_config(max_running=3))

    assert decision_for(decisions, 4) == DispatchDecision("T-0004", None, R.MAX_RUNNING)


def test_waiting_task_does_not_count_as_running() -> None:
    decisions = decide(
        [task(1, S.WAITING, stage="review"), task(2, S.QUEUED)], make_config(max_running=1)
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


@pytest.mark.parametrize("stage", ["discuss", "verify_cmd"])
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

    decisions = decide_dispatches([*waiting, pinned, default], pipelines, make_config())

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
