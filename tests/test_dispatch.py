from datetime import timedelta

import pytest
from factories import FIXED_NOW, make_config, make_task

from code_factory.lifecycle import DecisionReason, DispatchDecision, decide_dispatches
from code_factory.models import PARKED_STATES, Stage, Task, TaskKind, TaskState

S = TaskState
R = DecisionReason


def task(number: int, state: TaskState, **fields: object) -> Task:
    resume_state = S.IMPLEMENTING if state in PARKED_STATES else None
    base = make_task(state, task_id=f"T-{number:04d}", resume_state=resume_state)
    return base.model_copy(update=fields)


def decision_for(decisions: list[DispatchDecision], number: int) -> DispatchDecision:
    (match,) = [d for d in decisions if d.task_id == f"T-{number:04d}"]
    return match


def test_queued_task_dispatches_align_when_slot_free() -> None:
    decisions = decide_dispatches([task(1, S.QUEUED)], make_config())

    assert decisions == [DispatchDecision("T-0001", Stage.ALIGN, R.SLOT_FREE)]


def test_approved_task_dispatches_implement_when_slot_free() -> None:
    decisions = decide_dispatches([task(1, S.APPROVED)], make_config())

    assert decisions == [DispatchDecision("T-0001", Stage.IMPLEMENT, R.SLOT_FREE)]


def test_feature_dispatches_before_debt_with_better_priority() -> None:
    debt = task(1, S.QUEUED, kind=TaskKind.DEBT, priority=1)
    feature = task(2, S.QUEUED, kind=TaskKind.FEATURE, priority=3)

    decisions = decide_dispatches([debt, feature], make_config(max_running=1))

    assert decision_for(decisions, 2).reason is R.SLOT_FREE
    assert decision_for(decisions, 1).reason is R.MAX_RUNNING


def test_lower_priority_number_dispatches_first() -> None:
    low = task(1, S.QUEUED, priority=3)
    high = task(2, S.QUEUED, priority=1)

    decisions = decide_dispatches([low, high], make_config(max_running=1))

    assert decision_for(decisions, 2).reason is R.SLOT_FREE
    assert decision_for(decisions, 1).reason is R.MAX_RUNNING


def test_older_created_at_dispatches_first_on_equal_priority() -> None:
    newer = task(1, S.QUEUED, created_at=FIXED_NOW + timedelta(hours=1))
    older = task(2, S.QUEUED, created_at=FIXED_NOW)

    decisions = decide_dispatches([newer, older], make_config(max_running=1))

    assert decision_for(decisions, 2).reason is R.SLOT_FREE
    assert decision_for(decisions, 1).reason is R.MAX_RUNNING


def test_max_running_counts_aligning_implementing_verifying() -> None:
    running = [task(1, S.ALIGNING), task(2, S.IMPLEMENTING), task(3, S.VERIFYING)]

    decisions = decide_dispatches([*running, task(4, S.QUEUED)], make_config(max_running=3))

    assert decision_for(decisions, 4) == DispatchDecision("T-0004", None, R.MAX_RUNNING)


def test_rebasing_task_does_not_count_as_running() -> None:
    decisions = decide_dispatches(
        [task(1, S.REBASING), task(2, S.QUEUED)], make_config(max_running=1)
    )

    assert decision_for(decisions, 2).reason is R.SLOT_FREE


def test_decisions_count_against_caps() -> None:
    queued = [task(1, S.QUEUED), task(2, S.QUEUED), task(3, S.QUEUED)]

    decisions = decide_dispatches(queued, make_config(max_running=2))

    assert [d.reason for d in decisions] == [R.SLOT_FREE, R.SLOT_FREE, R.MAX_RUNNING]


def test_stage_cap_limits_only_its_stage() -> None:
    tasks = [task(1, S.IMPLEMENTING), task(2, S.APPROVED), task(3, S.QUEUED)]

    decisions = decide_dispatches(tasks, make_config(stage_caps={Stage.IMPLEMENT: 1}))

    assert decision_for(decisions, 2) == DispatchDecision("T-0002", None, R.STAGE_CAP)
    assert decision_for(decisions, 3) == DispatchDecision("T-0003", Stage.ALIGN, R.SLOT_FREE)


def test_missing_stage_cap_means_only_max_running() -> None:
    tasks = [task(1, S.IMPLEMENTING), task(2, S.APPROVED)]

    decisions = decide_dispatches(tasks, make_config(max_running=2, stage_caps={Stage.ALIGN: 1}))

    assert decision_for(decisions, 2).reason is R.SLOT_FREE


def test_wip_cap_blocks_implement_at_cap() -> None:
    reviews = [task(n, S.AWAITING_REVIEW) for n in range(1, 6)]

    decisions = decide_dispatches([*reviews, task(6, S.APPROVED)], make_config(wip_review_cap=5))

    assert decision_for(decisions, 6) == DispatchDecision("T-0006", None, R.WIP_CAP)


def test_wip_cap_allows_implement_below_cap() -> None:
    reviews = [task(n, S.AWAITING_REVIEW) for n in range(1, 5)]

    decisions = decide_dispatches([*reviews, task(6, S.APPROVED)], make_config(wip_review_cap=5))

    assert decision_for(decisions, 6).reason is R.SLOT_FREE


def test_queued_still_dispatches_align_at_wip_cap() -> None:
    reviews = [task(n, S.AWAITING_REVIEW) for n in range(1, 6)]

    decisions = decide_dispatches([*reviews, task(6, S.QUEUED)], make_config(wip_review_cap=5))

    assert decision_for(decisions, 6) == DispatchDecision("T-0006", Stage.ALIGN, R.SLOT_FREE)


def test_wip_cap_is_checked_before_stage_cap_and_max_running() -> None:
    reviews = [task(n, S.AWAITING_REVIEW) for n in range(1, 6)]
    tasks = [*reviews, task(6, S.IMPLEMENTING), task(7, S.APPROVED)]

    decisions = decide_dispatches(
        tasks, make_config(wip_review_cap=5, max_running=1, stage_caps={Stage.IMPLEMENT: 1})
    )

    assert decision_for(decisions, 7).reason is R.WIP_CAP


def test_stage_cap_is_checked_before_max_running() -> None:
    tasks = [task(1, S.IMPLEMENTING), task(2, S.APPROVED)]

    decisions = decide_dispatches(
        tasks, make_config(max_running=1, stage_caps={Stage.IMPLEMENT: 1})
    )

    assert decision_for(decisions, 2).reason is R.STAGE_CAP


@pytest.mark.parametrize(
    ("state", "reason"),
    [
        (S.HELD, R.HELD),
        (S.ALIGNING, R.RUNNING),
        (S.IMPLEMENTING, R.RUNNING),
        (S.VERIFYING, R.RUNNING),
        (S.DONE, R.TERMINAL),
        (S.CANCELLED, R.TERMINAL),
        (S.AWAITING_APPROVAL, R.NOT_DISPATCHABLE),
        (S.AWAITING_REVIEW, R.NOT_DISPATCHABLE),
        (S.BLOCKED, R.NOT_DISPATCHABLE),
        (S.FAILED, R.NOT_DISPATCHABLE),
        (S.REBASING, R.NOT_DISPATCHABLE),
    ],
    ids=lambda value: str(value),
)
def test_non_candidates_skip_with_reason(state: TaskState, reason: DecisionReason) -> None:
    decisions = decide_dispatches([task(1, state)], make_config())

    assert decisions == [DispatchDecision("T-0001", None, reason)]


def test_every_task_gets_exactly_one_decision() -> None:
    tasks = [
        task(1, S.DONE),
        task(2, S.QUEUED, priority=3),
        task(3, S.HELD),
        task(4, S.APPROVED, priority=1),
        task(5, S.BLOCKED),
    ]

    decisions = decide_dispatches(tasks, make_config())

    assert [d.task_id for d in decisions] == ["T-0004", "T-0002", "T-0001", "T-0003", "T-0005"]
    assert sorted(d.task_id for d in decisions) == sorted(t.id for t in tasks)


def test_input_order_does_not_change_decisions() -> None:
    tasks = [task(n, S.QUEUED, priority=n) for n in range(1, 6)]

    forward = decide_dispatches(tasks, make_config(max_running=2))
    backward = decide_dispatches(list(reversed(tasks)), make_config(max_running=2))

    assert forward == backward
