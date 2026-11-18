import dataclasses
import hashlib
from datetime import datetime, timedelta

import pytest
from factories import FIXED_NOW, make_task, resume_for

from code_factory.models import (
    BudgetConfig,
    DaemonRestart,
    DaySpend,
    FactoryConfig,
    JournalEntry,
    MetadataFailure,
    Pipeline,
    RunLease,
    TargetConfig,
    Task,
    UsagePause,
    WatchdogAction,
)
from code_factory.pipeline import default_pipeline
from code_factory.status import Status
from code_factory.watchdog_checks import (
    CheckName,
    Finding,
    RunnerLag,
    T3Probe,
    UnreadableTask,
    WatchdogSnapshot,
    action_of,
    alert_for_finding,
    alerts_to_send,
    budget_breach,
    config_invalid_alert,
    daemon_restarted,
    disk_low,
    entered_at,
    needs_tick,
    retry_loop,
    run_checks,
    run_stalled,
    runner_stale,
    stuck_in_state,
    t3_token,
    t3_unreachable,
    task_event_alerts,
    thread_missing,
    usage_limit_pause,
    wip_over_cap,
)

CONFIG = FactoryConfig(target=TargetConfig(repo_url="git@github.com:o/r.git"))
TASK_CAPPED_CONFIG = CONFIG.model_copy(update={"budget_usd": BudgetConfig(per_task=15.0)})
DAY_CAPPED_CONFIG = CONFIG.model_copy(update={"budget_usd": BudgetConfig(per_day=100.0)})
PR_URL = "https://github.com/o/r/pull/7"
GATE_STAGE = "human_review"


def journal_entry(stage: str, status: Status, minutes: int) -> JournalEntry:
    return JournalEntry(
        at=FIXED_NOW + timedelta(minutes=minutes),
        from_stage=None,
        from_status=None,
        to_stage=stage,
        to_status=status,
        reason="test",
    )


def snapshot_for(
    task: Task,
    *,
    questions: str | None = None,
    entered_minutes: int | None = 0,
    pipeline: Pipeline | None = None,
) -> WatchdogSnapshot:
    entered = None if entered_minutes is None else FIXED_NOW + timedelta(minutes=entered_minutes)
    return WatchdogSnapshot(
        now=FIXED_NOW,
        config=CONFIG,
        last_tick_at=FIXED_NOW,
        tasks=[task],
        pipelines={task.id: pipeline or default_pipeline()},
        entered={task.id: entered},
        questions={task.id: questions},
    )


def only_alert(snapshot: WatchdogSnapshot):  # type: ignore[no-untyped-def]
    [alert] = task_event_alerts(snapshot)
    return alert


def test_entered_at_is_the_newest_entry_matching_the_current_state() -> None:
    task = make_task(Status.FAILED, stage="implement")
    journal = [
        journal_entry("implement", Status.FAILED, 1),
        journal_entry("implement", Status.QUEUED, 2),
        journal_entry("implement", Status.FAILED, 3),
        journal_entry("run_checks", Status.RUNNING, 4),
    ]

    assert entered_at(task, journal) == FIXED_NOW + timedelta(minutes=3)


def test_entered_at_is_none_without_a_matching_entry() -> None:
    task = make_task(Status.FAILED, stage="implement")

    assert entered_at(task, [journal_entry("implement", Status.QUEUED, 1)]) is None
    assert entered_at(task, []) is None


def test_a_task_waiting_at_the_publish_gate_alerts_with_the_pr_url() -> None:
    task = make_task(Status.WAITING, stage=GATE_STAGE).model_copy(update={"pr_url": PR_URL})

    alert = only_alert(snapshot_for(task))

    assert alert.evidence == PR_URL
    assert alert.subject == "T-0001 Sample task"
    assert (alert.task_id, alert.stage, alert.status) == ("T-0001", GATE_STAGE, "waiting")
    assert alert.key == f"task:T-0001:{GATE_STAGE}:waiting:{FIXED_NOW.isoformat()}"


def test_a_task_waiting_at_an_agent_gate_alerts_to_approve_or_reject() -> None:
    task = make_task(Status.WAITING, stage="plan")

    assert only_alert(snapshot_for(task)).evidence == "approve or reject"


def test_a_blocked_task_alerts_with_its_questions() -> None:
    task = make_task(Status.BLOCKED, stage="discuss", resume_status=Status.RUNNING)

    assert only_alert(snapshot_for(task, questions="Which\ndatabase?")).evidence == (
        "Which\ndatabase?"
    )


def test_a_blocked_task_without_questions_says_it_needs_an_answer() -> None:
    task = make_task(Status.BLOCKED, stage="discuss", resume_status=Status.RUNNING)

    assert only_alert(snapshot_for(task)).evidence == "needs a human answer"


def test_a_failed_task_alerts_with_its_last_error() -> None:
    task = make_task(Status.FAILED, stage="implement", last_error="agent crashed")

    assert only_alert(snapshot_for(task)).evidence == "agent crashed"


def test_a_failed_task_without_last_error_says_so() -> None:
    task = make_task(Status.FAILED, stage="implement")

    assert only_alert(snapshot_for(task)).evidence == "failed without last_error"


def test_a_task_the_manager_is_expected_to_resolve_yields_no_alert() -> None:
    task = make_task(Status.WAITING, stage="plan")

    snapshot = dataclasses.replace(snapshot_for(task), manager_awaiting=frozenset({task.id}))

    assert task_event_alerts(snapshot) == []


def test_only_the_tasks_awaiting_the_manager_are_silenced() -> None:
    awaiting = make_task(Status.WAITING, task_id="T-0001", stage="plan")
    escalated = make_task(Status.WAITING, task_id="T-0002", stage="plan")
    snapshot = WatchdogSnapshot(
        now=FIXED_NOW,
        config=CONFIG,
        last_tick_at=FIXED_NOW,
        tasks=[awaiting, escalated],
        pipelines={awaiting.id: default_pipeline(), escalated.id: default_pipeline()},
        manager_awaiting=frozenset({awaiting.id}),
    )

    assert [alert.task_id for alert in task_event_alerts(snapshot)] == ["T-0002"]


def test_a_new_entry_time_is_a_new_alert_key() -> None:
    task = make_task(Status.FAILED, stage="implement", last_error="boom")

    first = only_alert(snapshot_for(task, entered_minutes=0))
    second = only_alert(snapshot_for(task, entered_minutes=30))

    assert first.key != second.key


def test_an_unknown_entry_time_keys_the_alert_as_unknown() -> None:
    task = make_task(Status.FAILED, stage="implement", last_error="boom")

    assert only_alert(snapshot_for(task, entered_minutes=None)).key.endswith(":unknown")


@pytest.mark.parametrize(
    "status",
    [Status.HELD, Status.QUEUED, Status.RUNNING, Status.DONE, Status.CANCELLED],
)
def test_statuses_that_need_no_human_yield_no_alert(status: Status) -> None:
    task = make_task(status, stage="implement", resume_status=resume_for(status))

    assert task_event_alerts(snapshot_for(task)) == []


def test_an_unreadable_task_alerts_once_per_message() -> None:
    snapshot = WatchdogSnapshot(
        now=FIXED_NOW,
        config=CONFIG,
        last_tick_at=FIXED_NOW,
        unreadable=[
            UnreadableTask("T-0002-bad", "task.yaml is not valid YAML"),
            UnreadableTask("T-0002-bad", "task.yaml is invalid: stage"),
        ],
    )

    first, second = task_event_alerts(snapshot)

    assert first.subject == "T-0002-bad unreadable"
    assert first.evidence == "task.yaml is not valid YAML"
    assert first.task_id is None
    assert first.key.startswith("unreadable:T-0002-bad:")
    assert first.key != second.key
    assert task_event_alerts(snapshot)[0].key == first.key


def test_tasks_are_alerted_in_id_order() -> None:
    later = make_task(Status.FAILED, task_id="T-0009", stage="implement")
    earlier = make_task(Status.FAILED, task_id="T-0002", stage="implement")
    snapshot = WatchdogSnapshot(
        now=FIXED_NOW,
        config=CONFIG,
        last_tick_at=FIXED_NOW,
        tasks=[later, earlier],
        pipelines={later.id: default_pipeline(), earlier.id: default_pipeline()},
    )

    assert [a.task_id for a in task_event_alerts(snapshot)] == ["T-0002", "T-0009"]


def lease(*, sent_minutes_ago: int | None, heartbeat_minutes_ago: int | None = None) -> RunLease:
    def ago(minutes: int | None) -> datetime | None:
        return None if minutes is None else FIXED_NOW - timedelta(minutes=minutes)

    return RunLease(
        id="run-1",
        run_dir="01-implement",
        sent_at=ago(sent_minutes_ago),
        heartbeat_at=ago(heartbeat_minutes_ago),
    )


def running_with(run: RunLease, stage: str = "implement") -> Task:
    return make_task(Status.RUNNING, stage=stage, run=run)


def snapshot_of(task: Task, config: FactoryConfig = CONFIG) -> WatchdogSnapshot:
    return WatchdogSnapshot(now=FIXED_NOW, config=config, last_tick_at=FIXED_NOW, tasks=[task])


@pytest.mark.parametrize(
    ("silent_minutes", "finding_count"),
    [(14, 0), (15, 0), (16, 1)],
)
def test_run_stalled_fires_only_when_the_heartbeat_is_older_than_the_stall_timeout(
    silent_minutes: int, finding_count: int
) -> None:
    task = running_with(lease(sent_minutes_ago=60, heartbeat_minutes_ago=silent_minutes))

    assert len(run_stalled(snapshot_of(task))) == finding_count


def test_run_stalled_reports_the_health_verdict_with_the_lease_id_in_the_key() -> None:
    task = running_with(lease(sent_minutes_ago=60, heartbeat_minutes_ago=30))

    [finding] = run_stalled(snapshot_of(task))

    assert finding.check is CheckName.RUN_STALLED
    assert finding.task_id == "T-0001"
    assert finding.observed == "run stalled 30 min"
    assert finding.threshold == "15 min"
    assert finding.source == "task.yaml run lease"
    assert finding.key == "run_stalled:T-0001:run-1"


def test_run_stalled_uses_the_stall_timeout_from_the_config() -> None:
    config = CONFIG.model_copy(update={"stall_timeout_minutes": 40})
    task = running_with(lease(sent_minutes_ago=60, heartbeat_minutes_ago=30))

    assert run_stalled(snapshot_of(task, config)) == []


@pytest.mark.parametrize(("sent_minutes", "finding_count"), [(59, 0), (60, 0), (61, 1)])
def test_run_stalled_reports_a_stage_over_its_timeout(
    sent_minutes: int, finding_count: int
) -> None:
    config = CONFIG.model_copy(update={"stage_timeout_minutes": {"implement": 60}})
    task = running_with(lease(sent_minutes_ago=sent_minutes, heartbeat_minutes_ago=0))

    findings = run_stalled(snapshot_of(task, config))

    assert len(findings) == finding_count
    if findings:
        assert findings[0].observed == "run timed_out 61 min"
        assert findings[0].threshold == "60 min"


def test_run_stalled_ignores_a_lease_that_was_never_sent() -> None:
    task = running_with(lease(sent_minutes_ago=None))

    assert run_stalled(snapshot_of(task)) == []


@pytest.mark.parametrize("status", [Status.QUEUED, Status.WAITING, Status.FAILED])
def test_run_stalled_ignores_tasks_without_a_run_in_flight(status: Status) -> None:
    task = make_task(status, stage="implement", resume_status=resume_for(status))

    assert run_stalled(snapshot_of(task)) == []


def finding_for(check: CheckName) -> Finding:
    return Finding(check, None, "observed", "threshold", "source", f"{check}:key")


def test_needs_tick_is_true_only_for_a_finding_whose_action_is_run_tick() -> None:
    assert needs_tick([finding_for(CheckName.RUN_STALLED)], CONFIG) is True
    assert needs_tick([finding_for(CheckName.TICK_SILENT)], CONFIG) is False
    assert needs_tick([], CONFIG) is False


def test_needs_tick_follows_the_configured_action() -> None:
    config = FactoryConfig.model_validate(
        {
            "target": {"repo_url": "git@github.com:o/r.git"},
            "watchdog": {"checks": {"run_stalled": {"action": "alert"}}},
        }
    )

    assert needs_tick([finding_for(CheckName.RUN_STALLED)], config) is False
    assert CONFIG.watchdog.checks.run_stalled.action is WatchdogAction.RUN_TICK


def test_run_tick_findings_are_alerted_only_after_a_tick_ran() -> None:
    snapshot = snapshot_of(make_task(Status.QUEUED))
    findings = [finding_for(CheckName.RUN_STALLED), finding_for(CheckName.TICK_SILENT)]

    before = alerts_to_send(snapshot, findings, has_ticked=False)
    after = alerts_to_send(snapshot, findings, has_ticked=True)

    assert [alert.key for alert in before] == ["tick_silent:key"]
    assert [alert.key for alert in after] == ["run_stalled:key", "tick_silent:key"]


def snapshot_with(
    *tasks: Task,
    config: FactoryConfig = CONFIG,
    entered_minutes_ago: int | None = None,
    day_spend: DaySpend | None = None,
) -> WatchdogSnapshot:
    entered = (
        None if entered_minutes_ago is None else FIXED_NOW - timedelta(minutes=entered_minutes_ago)
    )
    return WatchdogSnapshot(
        now=FIXED_NOW,
        config=config,
        last_tick_at=FIXED_NOW,
        tasks=tasks,
        pipelines={task.id: default_pipeline() for task in tasks},
        entered={task.id: entered for task in tasks},
        day_spend=day_spend,
    )


@pytest.mark.parametrize(
    ("status", "minutes", "finding_count"),
    [
        (Status.QUEUED, 239, 0),
        (Status.QUEUED, 240, 0),
        (Status.QUEUED, 241, 1),
        (Status.RUNNING, 300, 1),
        (Status.WAITING, 1000, 0),
        (Status.BLOCKED, 1000, 0),
        (Status.FAILED, 1000, 0),
        (Status.HELD, 1000, 0),
    ],
)
def test_stuck_in_state_fires_only_for_conveyor_work_above_the_threshold(
    status: Status, minutes: int, finding_count: int
) -> None:
    task = make_task(status, stage="implement", resume_status=resume_for(status))

    findings = stuck_in_state(snapshot_with(task, entered_minutes_ago=minutes))

    assert len(findings) == finding_count


def test_stuck_in_state_ignores_a_task_whose_entry_time_is_unknown() -> None:
    task = make_task(Status.QUEUED, stage="implement")

    assert stuck_in_state(snapshot_with(task, entered_minutes_ago=None)) == []


def test_stuck_in_state_reports_evidence_and_keys_the_state_entry() -> None:
    task = make_task(Status.QUEUED, stage="implement")
    entered = FIXED_NOW - timedelta(minutes=300)

    [finding] = stuck_in_state(snapshot_with(task, entered_minutes_ago=300))

    assert finding.check is CheckName.STUCK_IN_STATE
    assert finding.observed == "queued at implement for 300 min"
    assert finding.threshold == "240 min"
    assert finding.source == "journal.jsonl"
    assert finding.key == f"stuck_in_state:T-0001:implement:queued:{entered.isoformat()}"


def test_stuck_in_state_key_changes_when_the_task_enters_the_state_again() -> None:
    task = make_task(Status.QUEUED, stage="implement")

    [first] = stuck_in_state(snapshot_with(task, entered_minutes_ago=300))
    [second] = stuck_in_state(snapshot_with(task, entered_minutes_ago=400))

    assert first.key != second.key


def test_stuck_in_state_uses_the_configured_threshold() -> None:
    config = FactoryConfig.model_validate(
        {
            "target": {"repo_url": "git@github.com:o/r.git"},
            "watchdog": {"checks": {"stuck_in_state": {"threshold_minutes": 10}}},
        }
    )
    task = make_task(Status.QUEUED, stage="implement")

    assert len(stuck_in_state(snapshot_with(task, config=config, entered_minutes_ago=11))) == 1
    assert stuck_in_state(snapshot_with(task, config=config, entered_minutes_ago=10)) == []


@pytest.mark.parametrize(("count", "finding_count"), [(2, 0), (3, 1), (4, 1)])
def test_retry_loop_fires_at_the_attempt_limit(count: int, finding_count: int) -> None:
    task = make_task(Status.RUNNING, stage="implement", stage_attempts={"implement": count})

    assert len(retry_loop(snapshot_with(task))) == finding_count


def test_retry_loop_reports_one_finding_per_stage_and_count() -> None:
    task = make_task(
        Status.QUEUED, stage="implement", stage_attempts={"implement": 3, "plan": 4, "discuss": 1}
    )

    findings = retry_loop(snapshot_with(task))

    assert sorted(finding.key for finding in findings) == [
        "retry_loop:T-0001:implement:3",
        "retry_loop:T-0001:plan:4",
    ]
    implement = next(finding for finding in findings if finding.key.endswith("implement:3"))
    assert implement.observed == "3 failed runs of implement"
    assert implement.threshold == "max_attempts_per_stage 3"
    assert implement.source == "task.yaml stage_attempts"


@pytest.mark.parametrize("status", [Status.FAILED, Status.DONE, Status.CANCELLED])
def test_retry_loop_skips_failed_and_finished_tasks(status: Status) -> None:
    task = make_task(status, stage="implement", stage_attempts={"implement": 3})

    assert retry_loop(snapshot_with(task)) == []


def waiting_at_review(count: int) -> list[Task]:
    return [
        make_task(Status.WAITING, stage=GATE_STAGE, task_id=f"T-{number:04d}")
        for number in range(1, count + 1)
    ]


@pytest.mark.parametrize(("count", "finding_count"), [(4, 0), (5, 0), (6, 1)])
def test_wip_over_cap_fires_only_above_the_cap(count: int, finding_count: int) -> None:
    assert len(wip_over_cap(snapshot_with(*waiting_at_review(count)))) == finding_count


def test_wip_over_cap_is_keyed_by_the_sorted_ids_at_the_gate() -> None:
    tasks = waiting_at_review(6)

    [finding] = wip_over_cap(snapshot_with(*reversed(tasks)))

    assert finding.key == "wip_over_cap:" + ",".join(f"T-{n:04d}" for n in range(1, 7))
    assert finding.observed == "6 tasks waiting at the final review gate"
    assert finding.threshold == "wip_review_cap 5"
    assert finding.source == "task.yaml + pinned pipeline"


def test_wip_over_cap_does_not_count_tasks_waiting_at_an_agent_gate() -> None:
    at_plan = [
        make_task(Status.WAITING, stage="plan", task_id=f"T-{number:04d}")
        for number in range(7, 12)
    ]

    assert wip_over_cap(snapshot_with(*waiting_at_review(5), *at_plan)) == []


def spend(usd: float, day_offset: int = 0) -> DaySpend:
    return DaySpend(day=FIXED_NOW.date() + timedelta(days=day_offset), usd=usd)


@pytest.mark.parametrize(("usd", "finding_count"), [(99.99, 0), (100.0, 1), (100.01, 1)])
def test_budget_breach_day_fires_at_the_daily_budget(usd: float, finding_count: int) -> None:
    findings = budget_breach(snapshot_with(config=DAY_CAPPED_CONFIG, day_spend=spend(usd)))

    assert len(findings) == finding_count


def test_budget_breach_day_stays_silent_when_no_daily_cap_is_set() -> None:
    assert budget_breach(snapshot_with(day_spend=spend(1_000_000.0))) == []


def test_budget_breach_day_reports_evidence_and_is_keyed_by_the_date() -> None:
    [finding] = budget_breach(snapshot_with(config=DAY_CAPPED_CONFIG, day_spend=spend(123.456)))

    assert finding.check is CheckName.BUDGET_BREACH
    assert finding.task_id is None
    assert finding.observed == "123.46 USD spent today"
    assert finding.threshold == "budget_usd.per_day 100.00"
    assert finding.source == "day_spend.json"
    assert finding.key == "budget_breach:day:2026-11-06"


def test_budget_breach_day_ignores_a_figure_for_another_day_or_none() -> None:
    assert budget_breach(snapshot_with(day_spend=spend(500.0, day_offset=-1))) == []
    assert budget_breach(snapshot_with(day_spend=spend(500.0, day_offset=1))) == []
    assert budget_breach(snapshot_with(day_spend=None)) == []


@pytest.mark.parametrize(("cost", "finding_count"), [(14.99, 0), (15.0, 1), (15.01, 1)])
def test_budget_breach_task_fires_at_the_task_budget(cost: float, finding_count: int) -> None:
    task = make_task(Status.QUEUED, stage="implement").model_copy(update={"cost_usd": cost})

    assert len(budget_breach(snapshot_with(task, config=TASK_CAPPED_CONFIG))) == finding_count


def test_budget_breach_task_stays_silent_when_no_task_cap_is_set() -> None:
    task = make_task(Status.RUNNING, stage="implement").model_copy(update={"cost_usd": 1_000_000.0})

    assert budget_breach(snapshot_with(task)) == []


def test_budget_breach_task_reports_evidence() -> None:
    task = make_task(Status.RUNNING, stage="implement").model_copy(update={"cost_usd": 15.5})

    [finding] = budget_breach(snapshot_with(task, config=TASK_CAPPED_CONFIG))

    assert finding.task_id == "T-0001"
    assert finding.observed == "15.50 USD"
    assert finding.threshold == "budget_usd.per_task 15.00"
    assert finding.source == "task.yaml cost_usd"
    assert finding.key == "budget_breach:task:T-0001:15.0"


@pytest.mark.parametrize("status", [Status.FAILED, Status.DONE, Status.CANCELLED])
def test_budget_breach_task_skips_failed_and_finished_tasks(status: Status) -> None:
    task = make_task(status, stage="implement").model_copy(update={"cost_usd": 50.0})

    assert budget_breach(snapshot_with(task, config=TASK_CAPPED_CONFIG)) == []


def snapshot_probed(
    t3: T3Probe | None = None,
    missing_threads: dict[str, str] | None = None,
    free_mb: dict[str, int] | None = None,
    metadata_failure: MetadataFailure | None = None,
) -> WatchdogSnapshot:
    return WatchdogSnapshot(
        now=FIXED_NOW,
        config=CONFIG,
        last_tick_at=FIXED_NOW,
        t3=t3,
        missing_threads=missing_threads or {},
        free_mb=free_mb or {},
        metadata_failure=metadata_failure,
    )


def test_t3_unreachable_reports_a_down_server_once_per_utc_day() -> None:
    probe = T3Probe(is_reachable=False, detail="thread list failed: server down")

    [finding] = t3_unreachable(snapshot_probed(t3=probe))

    assert finding.check is CheckName.T3_UNREACHABLE
    assert finding.task_id is None
    assert finding.observed == "t3 unreachable: thread list failed: server down"
    assert finding.threshold == "reachable"
    assert finding.source == "t3 thread list"
    assert finding.key == "t3_unreachable:2026-11-06"


def test_t3_unreachable_clips_the_detail_to_200_characters() -> None:
    probe = T3Probe(is_reachable=False, detail="x" * 500)

    [finding] = t3_unreachable(snapshot_probed(t3=probe))

    assert finding.observed == "t3 unreachable: " + "x" * 200


@pytest.mark.parametrize("probe", [None, T3Probe(is_reachable=True, detail="")])
def test_t3_unreachable_is_silent_when_not_probed_or_reachable(probe: T3Probe | None) -> None:
    assert t3_unreachable(snapshot_probed(t3=probe)) == []


def mint_failure(
    last_error: str = "register failed", failed_at: datetime = FIXED_NOW
) -> MetadataFailure:
    return MetadataFailure(failed_at=failed_at, last_error=last_error, attempts=2)


def test_t3_token_reports_a_failed_mint_once_per_episode() -> None:
    failure = mint_failure(failed_at=FIXED_NOW - timedelta(hours=3))

    [finding] = t3_token(snapshot_probed(metadata_failure=failure))

    assert finding.check is CheckName.T3_TOKEN
    assert finding.task_id is None
    assert finding.observed == "register failed"
    assert finding.threshold == "token mint ok"
    assert finding.source == "t3_mcp_token.json"
    assert finding.key == f"t3_token:{failure.failed_at.isoformat()}"


def test_t3_token_keys_a_new_episode_differently() -> None:
    first = mint_failure(failed_at=FIXED_NOW - timedelta(days=1))
    second = mint_failure(failed_at=FIXED_NOW)

    [old] = t3_token(snapshot_probed(metadata_failure=first))
    [new] = t3_token(snapshot_probed(metadata_failure=second))

    assert old.key != new.key


def test_t3_token_clips_the_error_to_200_characters() -> None:
    [finding] = t3_token(snapshot_probed(metadata_failure=mint_failure("x" * 500)))

    assert finding.observed == "x" * 200


def test_t3_token_is_silent_without_a_stored_failure() -> None:
    assert t3_token(snapshot_probed()) == []


def test_t3_token_is_an_alert_only_check_and_runs_with_the_others() -> None:
    [finding] = [
        found
        for found in run_checks(snapshot_probed(metadata_failure=mint_failure()))
        if found.check is CheckName.T3_TOKEN
    ]

    assert action_of(finding, CONFIG) is WatchdogAction.ALERT


def test_thread_missing_reports_one_finding_per_task() -> None:
    findings = thread_missing(snapshot_probed(missing_threads={"T-0002": "th-b", "T-0001": "th-a"}))

    assert [finding.key for finding in findings] == [
        "thread_missing:T-0001:th-a",
        "thread_missing:T-0002:th-b",
    ]
    assert findings[0].task_id == "T-0001"
    assert findings[0].observed == "thread th-a not found"
    assert findings[0].threshold == "thread exists while a run is in flight"
    assert findings[0].source == "t3 thread show"


@pytest.mark.parametrize(("free", "finding_count"), [(1023, 1), (1024, 0), (1025, 0)])
def test_disk_low_fires_only_below_the_minimum(free: int, finding_count: int) -> None:
    assert len(disk_low(snapshot_probed(free_mb={"/factory/tasks": free}))) == finding_count


def test_disk_low_reports_each_path_once_per_utc_day() -> None:
    findings = disk_low(snapshot_probed(free_mb={"/b": 10, "/a": 20, "/c": 5000}))

    assert [finding.key for finding in findings] == [
        "disk_low:/a:2026-11-06",
        "disk_low:/b:2026-11-06",
    ]
    assert findings[0].observed == "20 MiB free on /a"
    assert findings[0].threshold == "min_free_mb 1024"
    assert findings[0].source == "disk usage"


def test_disk_low_uses_the_configured_minimum() -> None:
    config = FactoryConfig.model_validate(
        {
            "target": {"repo_url": "git@github.com:o/r.git"},
            "watchdog": {"checks": {"disk_low": {"min_free_mb": 50}}},
        }
    )
    snapshot = WatchdogSnapshot(
        now=FIXED_NOW, config=config, last_tick_at=FIXED_NOW, free_mb={"/a": 49, "/b": 50}
    )

    assert [finding.key for finding in disk_low(snapshot)] == ["disk_low:/a:2026-11-06"]


RUNNING_SHA = "a" * 40
OLDEST_SHA = "b" * 40


def lag_snapshot(
    landed_minutes_ago: int, *, running: str = RUNNING_SHA, missing: int = 1
) -> WatchdogSnapshot:
    lag = RunnerLag(running, OLDEST_SHA, FIXED_NOW - timedelta(minutes=landed_minutes_ago), missing)
    return WatchdogSnapshot(now=FIXED_NOW, config=CONFIG, last_tick_at=FIXED_NOW, runner_lag=lag)


def test_runner_stale_fresh_has_no_finding() -> None:
    snapshot = WatchdogSnapshot(now=FIXED_NOW, config=CONFIG, last_tick_at=FIXED_NOW)

    assert runner_stale(snapshot) == []


@pytest.mark.parametrize("landed_minutes_ago", [0, 119, 120])
def test_runner_stale_under_threshold_has_no_finding(landed_minutes_ago: int) -> None:
    assert runner_stale(lag_snapshot(landed_minutes_ago)) == []


def test_runner_stale_over_threshold_has_one_finding_per_episode() -> None:
    first = runner_stale(lag_snapshot(121))
    later = runner_stale(lag_snapshot(300, missing=2))
    after_update = runner_stale(lag_snapshot(121, running="c" * 40))

    assert len(first) == 1
    assert first[0].check is CheckName.RUNNER_STALE
    assert first[0].key == f"runner_stale:{RUNNING_SHA}:{OLDEST_SHA}"
    assert first[0].observed == (
        "running aaaaaaa lacks 1 runner commits on origin, oldest landed 121 min ago"
    )
    assert first[0].threshold == "120 min"
    assert [finding.key for finding in later] == [first[0].key]
    assert after_update[0].key != first[0].key


def test_runner_stale_is_an_alert_and_part_of_run_checks() -> None:
    snapshot = lag_snapshot(121)

    findings = [f for f in run_checks(snapshot) if f.check is CheckName.RUNNER_STALE]

    assert len(findings) == 1
    assert action_of(findings[0], CONFIG) is WatchdogAction.ALERT


def test_invalid_config_alert_keys_on_the_error_hash() -> None:
    alert = config_invalid_alert("x")

    assert alert.key == "config_invalid:" + hashlib.sha256(b"x").hexdigest()[:12]
    assert alert.subject == "factory.yaml invalid"
    assert alert.evidence == "x"
    assert alert.task_id is None
    assert config_invalid_alert("y").key != alert.key


def restart_at(at: datetime, exit_code: int = 137) -> DaemonRestart:
    return DaemonRestart(raw_at=at.isoformat(), at=at, exit_code=exit_code)


def restarts_snapshot(*restarts: DaemonRestart) -> WatchdogSnapshot:
    return WatchdogSnapshot(
        now=FIXED_NOW, config=CONFIG, last_tick_at=FIXED_NOW, daemon_restarts=restarts
    )


@pytest.mark.parametrize(
    ("hours_ago", "finding_count"),
    [(-1, 1), (0, 1), (1, 1), (24, 1), (25, 0), (48, 0)],
)
def test_daemon_restarted_counts_restarts_of_the_last_24_hours(
    hours_ago: int, finding_count: int
) -> None:
    snapshot = restarts_snapshot(restart_at(FIXED_NOW - timedelta(hours=hours_ago)))

    assert len(daemon_restarted(snapshot)) == finding_count


def test_daemon_restarted_has_one_finding_per_restart_keyed_by_its_raw_time() -> None:
    first = restart_at(FIXED_NOW - timedelta(hours=2), exit_code=1)
    second = DaemonRestart(
        raw_at="2026-11-06T11:00:00Z", at=FIXED_NOW - timedelta(hours=1), exit_code=137
    )

    findings = daemon_restarted(restarts_snapshot(first, second))

    assert [f.key for f in findings] == [
        f"daemon_restarted:{first.raw_at}",
        "daemon_restarted:2026-11-06T11:00:00Z",
    ]
    assert findings[0].check is CheckName.DAEMON_RESTARTED
    assert findings[0].task_id is None
    assert findings[1].observed == ("daemon restarted after exit code 137 at 2026-11-06T11:00:00Z")
    assert findings[1].source == "daemon_restarts.log"


def test_no_daemon_restarts_have_no_finding() -> None:
    assert daemon_restarted(restarts_snapshot()) == []


def test_daemon_restarted_is_an_alert_and_part_of_run_checks() -> None:
    snapshot = restarts_snapshot(restart_at(FIXED_NOW - timedelta(minutes=5)))

    findings = [f for f in run_checks(snapshot) if f.check is CheckName.DAEMON_RESTARTED]

    assert len(findings) == 1
    assert action_of(findings[0], CONFIG) is WatchdogAction.ALERT


PAUSE_UNTIL = FIXED_NOW + timedelta(minutes=30)
USAGE_PAUSE = UsagePause(
    until=PAUSE_UNTIL,
    hit_at=PAUSE_UNTIL - timedelta(minutes=60),
    task_id="T-0001",
    run_id="implement:1",
)


def paused_snapshot(
    pause: UsagePause | None, until: datetime | None = PAUSE_UNTIL
) -> WatchdogSnapshot:
    return dataclasses.replace(snapshot_with(), usage_pause=pause, usage_pause_until=until)


def test_usage_limit_pause_alert() -> None:
    [finding] = usage_limit_pause(paused_snapshot(USAGE_PAUSE))

    assert finding == Finding(
        check=CheckName.USAGE_LIMIT_PAUSE,
        task_id=None,
        observed="paused until 10:30 UTC (task T-0001)",
        threshold="usage_limit.pause_minutes 60",
        source="usage_pause.json",
        key=f"usage_limit_pause:{PAUSE_UNTIL.isoformat()}",
    )
    alert = alert_for_finding(finding, {})
    assert alert.subject == "watchdog: usage_limit_pause"
    assert alert.key == finding.key
    assert run_checks(paused_snapshot(USAGE_PAUSE)).count(finding) == 1


def test_usage_limit_pause_alert_is_absent_when_expired_or_missing() -> None:
    assert usage_limit_pause(paused_snapshot(USAGE_PAUSE, until=None)) == []
    assert usage_limit_pause(paused_snapshot(None, until=None)) == []


def test_usage_limit_pause_alert_names_an_unknown_task_for_an_unreadable_record() -> None:
    [finding] = usage_limit_pause(paused_snapshot(None))

    assert finding.observed == "paused until 10:30 UTC (task ?)"


def test_an_extended_usage_limit_pause_is_a_new_alert_key() -> None:
    later = USAGE_PAUSE.model_copy(update={"until": PAUSE_UNTIL + timedelta(minutes=5)})

    [first] = usage_limit_pause(paused_snapshot(USAGE_PAUSE))
    [second] = usage_limit_pause(paused_snapshot(later, later.until))

    assert first.key != second.key


def test_usage_limit_pause_action_follows_its_config() -> None:
    [finding] = usage_limit_pause(paused_snapshot(USAGE_PAUSE))

    assert action_of(finding, CONFIG) is WatchdogAction.ALERT
