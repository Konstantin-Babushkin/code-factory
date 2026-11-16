import json
import logging
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import pytest
from factories import make_task
from fakes import FAKE_NOW, FakeAgentIDE, FakeSourceControl, thread_state

from code_factory.models import (
    FactoryConfig,
    FieldSpec,
    FieldType,
    Outcome,
    ProducesSpec,
    RunLease,
    StageKind,
    StageSpec,
    TargetConfig,
    Task,
    ThreadSpec,
    ThreadStart,
    ThreadStatus,
)
from code_factory.ports import (
    AgentIDEError,
    AgentIDEOutcomeUnknown,
    AgentIDEUnavailable,
    ThreadNotFound,
    ThreadOnWrongBranch,
)
from code_factory.reports import REPORT_FILE, report_command
from code_factory.stages.agent import AgentExecutor
from code_factory.stages.registry import (
    Finished,
    RunError,
    RunIntent,
    Running,
    StageContext,
    StageSetupError,
)
from code_factory.status import Status

TASK_ID = "T-0001"
BRANCH = "cf/T-0001-sample-task"
CHECKOUT = Path("/repo")
SPEC = ThreadSpec(
    title="0001 think · Sample task",
    worktree_base="main",
    branch=BRANCH,
    task_id=TASK_ID,
    agent=None,
)
STAGE = StageSpec(
    name="think",
    kind=StageKind.AGENT,
    prompt="think.md",
    produces=ProducesSpec(name="idea", fields={"score": FieldSpec(type=FieldType.FLOAT)}),
)
MESSAGE = "do the work"
RUN_LOGGER = "code_factory.stages.agent_run"


def records(caplog: pytest.LogCaptureFixture, message: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.getMessage() == message]


@dataclass
class ScriptedIDE(FakeAgentIDE):
    start_error: AgentIDEError | None = None
    is_blind_to_threads: bool = False
    is_run_id_dropped: bool = False

    def find_thread(self, checkout: Path, branch: str, task_id: str) -> str | None:
        if self.is_blind_to_threads:
            return None
        return super().find_thread(checkout, branch, task_id)

    def start_thread(self, checkout: Path, message: str, spec: ThreadSpec) -> ThreadStart:
        if self.start_error is not None:
            raise self.start_error
        started = super().start_thread(checkout, message, spec)
        if self.is_run_id_dropped:
            return ThreadStart(thread_id=started.thread_id, run_id=None)
        return started


def config_of(checkout: Path | None = CHECKOUT) -> FactoryConfig:
    return FactoryConfig(target=TargetConfig(repo_url="git@github.com:o/r.git", checkout=checkout))


def lease_of(**fields: object) -> RunLease:
    return RunLease(id="think:1", run_dir="01-think", **fields)  # type: ignore[arg-type]


def task_of(thread_id: str | None) -> Task:
    task = make_task(Status.RUNNING, stage=STAGE.name, task_id=TASK_ID)
    return task.model_copy(update={"thread_id": thread_id})


def ctx_of(
    run_dir: Path,
    *,
    thread_id: str | None = None,
    run: RunLease | None = None,
    checkout: Path | None = CHECKOUT,
) -> StageContext:
    return StageContext(
        task=task_of(thread_id),
        stage=STAGE,
        run=run or lease_of(),
        run_dir=run_dir,
        message=MESSAGE,
        config=config_of(checkout),
        now=FAKE_NOW,
    )


def idle_thread(fake: FakeAgentIDE, thread_id: str, latest_run_id: str) -> None:
    fake.threads[BRANCH] = thread_id
    fake.states[thread_id] = deque(
        [thread_state(thread_id, ThreadStatus.IDLE, branch=BRANCH, latest_run_id=latest_run_id)]
    )


def started_fake() -> tuple[FakeAgentIDE, str]:
    fake = FakeAgentIDE()
    started = fake.start_thread(Path("/repo"), "go", SPEC)
    return fake, started.thread_id


def test_fake_records_the_latest_run_of_a_started_and_a_sent_thread() -> None:
    fake, thread = started_fake()
    assert fake.latest_runs[thread] == "run-1"

    fake.send(thread, "again")

    assert fake.latest_runs[thread] == "run-2"


def test_fake_finish_makes_the_thread_idle_on_its_latest_run_and_start_branch() -> None:
    fake, thread = started_fake()
    fake.send(thread, "again")

    fake.finish(thread)

    state = fake.show(thread)
    assert (state.status, state.latest_run_id, state.branch) == (
        ThreadStatus.IDLE,
        "run-2",
        BRANCH,
    )


def test_fake_finish_can_wait_for_an_answer_with_a_last_message() -> None:
    fake, thread = started_fake()

    fake.finish(thread, ThreadStatus.WAITING_FOR_ANSWER, "Which DB?")

    state = fake.show(thread)
    assert (state.status, state.last_message) == (ThreadStatus.WAITING_FOR_ANSWER, "Which DB?")


def test_thread_state_helper_still_builds_scripted_states() -> None:
    state = thread_state("thread-1", ThreadStatus.BUSY, branch=BRANCH, latest_run_id="run-9")
    assert state.latest_run_id == "run-9"


def test_prepare_reads_the_baseline_run_of_an_existing_thread(tmp_path: Path) -> None:
    fake = FakeAgentIDE()
    idle_thread(fake, "thread-1", "run-3")

    intent = AgentExecutor(fake, FakeSourceControl()).prepare(
        ctx_of(tmp_path, thread_id="thread-1")
    )

    assert intent == RunIntent("run-3")


def test_prepare_without_a_thread_has_no_baseline(tmp_path: Path) -> None:
    assert AgentExecutor(FakeAgentIDE(), FakeSourceControl()).prepare(
        ctx_of(tmp_path)
    ) == RunIntent(None)


def test_prepare_without_a_checkout_is_a_setup_error(tmp_path: Path) -> None:
    with pytest.raises(StageSetupError):
        AgentExecutor(FakeAgentIDE(), FakeSourceControl()).prepare(ctx_of(tmp_path, checkout=None))


def test_start_without_a_thread_and_nothing_found_starts_one_thread(tmp_path: Path) -> None:
    fake = FakeAgentIDE()

    started = AgentExecutor(fake, FakeSourceControl()).start(ctx_of(tmp_path))

    assert len(fake.started) == 1
    assert (fake.started[0].message, fake.started[0].spec.branch) == (MESSAGE, BRANCH)
    assert started.run.agent_run_id == "run-1"
    assert (started.facts.thread_id, started.facts.branch) == ("thread-1", BRANCH)
    assert started.run.heartbeat_at == FAKE_NOW
    assert started.facts.worktree is not None


def test_start_titles_the_new_thread_with_the_task_number_and_the_started_stage(
    tmp_path: Path,
) -> None:
    fake = FakeAgentIDE()

    AgentExecutor(fake, FakeSourceControl()).start(ctx_of(tmp_path))

    assert fake.started[0].spec.title == "0001 think · Sample task"
    assert fake.started[0].spec.task_id == TASK_ID


def test_start_adopts_a_thread_found_on_the_task_branch(tmp_path: Path) -> None:
    fake = FakeAgentIDE()
    idle_thread(fake, "thread-9", "run-7")

    started = AgentExecutor(fake, FakeSourceControl()).start(ctx_of(tmp_path))

    assert fake.started == []
    assert fake.sent == []
    assert started.facts.thread_id == "thread-9"
    assert started.run.agent_run_id == "run-7"


def test_start_adopts_the_thread_of_a_branch_taken_race(tmp_path: Path) -> None:
    fake = ScriptedIDE(is_blind_to_threads=True)
    idle_thread(fake, "thread-9", "run-7")

    started = AgentExecutor(fake, FakeSourceControl()).start(ctx_of(tmp_path))

    assert fake.started == []
    assert (started.facts.thread_id, started.run.agent_run_id) == ("thread-9", "run-7")


def wrong_branch_thread(fake: FakeAgentIDE, thread_id: str) -> None:
    fake.threads[BRANCH] = thread_id
    fake.states[thread_id] = deque(
        [thread_state(thread_id, ThreadStatus.IDLE, branch="cf/unrelated", latest_run_id="run-7")]
    )


def test_start_refuses_to_adopt_a_found_thread_on_another_branch(tmp_path: Path) -> None:
    fake = FakeAgentIDE()
    wrong_branch_thread(fake, "thread-9")

    with pytest.raises(ThreadOnWrongBranch, match="cf/unrelated"):
        AgentExecutor(fake, FakeSourceControl()).start(ctx_of(tmp_path))

    assert fake.started == []
    assert fake.sent == []


def test_start_refuses_to_adopt_a_branch_taken_thread_on_another_branch(tmp_path: Path) -> None:
    fake = ScriptedIDE(is_blind_to_threads=True)
    wrong_branch_thread(fake, "thread-9")

    with pytest.raises(ThreadOnWrongBranch, match="cf/unrelated"):
        AgentExecutor(fake, FakeSourceControl()).start(ctx_of(tmp_path))

    assert fake.started == []
    assert fake.sent == []


def test_start_keeps_a_thread_start_without_a_run_id_for_poll_to_adopt(tmp_path: Path) -> None:
    fake = ScriptedIDE(is_run_id_dropped=True)

    started = AgentExecutor(fake, FakeSourceControl()).start(ctx_of(tmp_path))

    assert started.run.agent_run_id is None
    assert started.facts.thread_id == "thread-1"


def test_start_sends_when_the_thread_still_shows_the_baseline_run(tmp_path: Path) -> None:
    fake = FakeAgentIDE()
    idle_thread(fake, "thread-1", "run-3")
    run = lease_of(baseline_run_id="run-3")

    started = AgentExecutor(fake, FakeSourceControl()).start(
        ctx_of(tmp_path, thread_id="thread-1", run=run)
    )

    assert [sent.message for sent in fake.sent] == [MESSAGE]
    assert started.run.agent_run_id == "run-1"
    assert started.facts.thread_id == "thread-1"


def test_start_adopts_a_run_that_appeared_after_the_baseline(tmp_path: Path) -> None:
    fake = FakeAgentIDE()
    idle_thread(fake, "thread-1", "run-4")
    run = lease_of(baseline_run_id="run-3")

    started = AgentExecutor(fake, FakeSourceControl()).start(
        ctx_of(tmp_path, thread_id="thread-1", run=run)
    )

    assert fake.sent == []
    assert started.run.agent_run_id == "run-4"


def test_start_turn_sent_logs_task_and_stage(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeAgentIDE()
    idle_thread(fake, "thread-1", "run-3")
    ctx = ctx_of(tmp_path, thread_id="thread-1", run=lease_of(baseline_run_id="run-3"))
    caplog.set_level(logging.INFO, logger=RUN_LOGGER)

    AgentExecutor(fake, FakeSourceControl()).start(ctx)

    sent = records(caplog, "turn sent")
    assert len(sent) == 1
    fields = vars(sent[0])
    assert fields["task_id"] == TASK_ID
    assert fields["stage"] == STAGE.name
    assert fields["attempt"] == ctx.task.attempt
    assert fields["run_id"] == "think:1"
    assert fields["thread_id"] == "thread-1"
    assert fields["agent_run_id"] == "run-1"


def test_start_run_adopted_logs_task_and_stage(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeAgentIDE()
    idle_thread(fake, "thread-1", "run-4")
    ctx = ctx_of(tmp_path, thread_id="thread-1", run=lease_of(baseline_run_id="run-3"))
    caplog.set_level(logging.INFO, logger=RUN_LOGGER)

    AgentExecutor(fake, FakeSourceControl()).start(ctx)

    adopted = records(caplog, "run adopted")
    assert len(adopted) == 1
    fields = vars(adopted[0])
    assert fields["task_id"] == TASK_ID
    assert fields["stage"] == STAGE.name
    assert fields["attempt"] == ctx.task.attempt
    assert fields["agent_run_id"] == "run-4"


def test_start_writes_nothing_when_the_lease_already_has_its_run(tmp_path: Path) -> None:
    fake = FakeAgentIDE()
    idle_thread(fake, "thread-1", "run-4")
    run = lease_of(baseline_run_id="run-3", agent_run_id="run-4")

    started = AgentExecutor(fake, FakeSourceControl()).start(
        ctx_of(tmp_path, thread_id="thread-1", run=run)
    )

    assert fake.sent == []
    assert fake.started == []
    assert started.run.agent_run_id == "run-4"


def test_start_lets_an_unknown_send_outcome_reach_the_caller(tmp_path: Path) -> None:
    fake = FakeAgentIDE()
    idle_thread(fake, "thread-1", "run-3")
    fake.error = AgentIDEOutcomeUnknown("thread send", "timed out")
    run = lease_of(baseline_run_id="run-3", sent_at=FAKE_NOW)

    with pytest.raises(AgentIDEOutcomeUnknown):
        AgentExecutor(fake, FakeSourceControl()).start(
            ctx_of(tmp_path, thread_id="thread-1", run=run)
        )


def test_start_lets_an_unknown_thread_start_outcome_reach_the_caller(tmp_path: Path) -> None:
    fake = ScriptedIDE(start_error=AgentIDEOutcomeUnknown("thread start", "timed out"))

    with pytest.raises(AgentIDEOutcomeUnknown):
        AgentExecutor(fake, FakeSourceControl()).start(ctx_of(tmp_path))


def test_start_lets_an_unavailable_show_reach_the_caller(tmp_path: Path) -> None:
    fake = FakeAgentIDE()
    idle_thread(fake, "thread-1", "run-3")
    fake.error = AgentIDEUnavailable("thread show", "server down")
    run = lease_of(baseline_run_id="run-3")

    with pytest.raises(AgentIDEUnavailable):
        AgentExecutor(fake, FakeSourceControl()).start(
            ctx_of(tmp_path, thread_id="thread-1", run=run)
        )
    assert fake.sent == []


VALID_REPORT = {"outcome": "ok", "score": 0.5}
LINK = "https://t3.example/thread-1"


def polling_ide(
    status: ThreadStatus,
    latest_run_id: str | None,
    *,
    last_message: str | None = None,
    link: str | None = None,
) -> FakeAgentIDE:
    fake = FakeAgentIDE()
    fake.threads[BRANCH] = "thread-1"
    state = thread_state(
        "thread-1", status, branch=BRANCH, latest_run_id=latest_run_id, last_message=last_message
    )
    fake.states["thread-1"] = deque([state.model_copy(update={"link": link})])
    return fake


def poll_ctx(run_dir: Path, **lease_fields: object) -> StageContext:
    fields = {"agent_run_id": "run-2", "sent_at": FAKE_NOW, **lease_fields}
    return ctx_of(run_dir, thread_id="thread-1", run=lease_of(**fields))


def write_report(run_dir: Path, body: str) -> None:
    (run_dir / REPORT_FILE).write_text(body, encoding="utf-8")


def test_poll_busy_run_keeps_running_with_the_thread_heartbeat(tmp_path: Path) -> None:
    fake = polling_ide(ThreadStatus.BUSY, "run-2")

    result = AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path))

    assert isinstance(result, Running)
    assert result.run.heartbeat_at == FAKE_NOW
    assert result.facts.branch == BRANCH
    assert result.facts.worktree is not None


def test_poll_idle_thread_of_an_older_run_means_our_turn_has_not_started(tmp_path: Path) -> None:
    fake = polling_ide(ThreadStatus.IDLE, "run-1")

    result = AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path))

    assert isinstance(result, Running)
    assert fake.sent == []


def test_poll_adopts_the_latest_run_when_start_returned_no_run_id(tmp_path: Path) -> None:
    fake = polling_ide(ThreadStatus.BUSY, "run-5")

    result = AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path, agent_run_id=None))

    assert isinstance(result, Running)
    assert result.run.agent_run_id == "run-5"


def test_poll_run_adopted_logs_task_and_stage(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fake = polling_ide(ThreadStatus.BUSY, "run-5")
    ctx = poll_ctx(tmp_path, agent_run_id=None)
    caplog.set_level(logging.INFO, logger=RUN_LOGGER)

    AgentExecutor(fake, FakeSourceControl()).poll(ctx)

    adopted = records(caplog, "run adopted")
    assert len(adopted) == 1
    fields = vars(adopted[0])
    assert fields["task_id"] == TASK_ID
    assert fields["stage"] == STAGE.name
    assert fields["attempt"] == ctx.task.attempt
    assert fields["agent_run_id"] == "run-5"


def test_poll_does_not_adopt_the_baseline_run_as_ours(tmp_path: Path) -> None:
    fake = polling_ide(ThreadStatus.IDLE, "run-3")

    result = AgentExecutor(fake, FakeSourceControl()).poll(
        poll_ctx(tmp_path, agent_run_id=None, baseline_run_id="run-3")
    )

    assert isinstance(result, Running)
    assert result.run.agent_run_id is None


def test_poll_idle_run_with_a_valid_report_finishes(tmp_path: Path) -> None:
    fake = polling_ide(ThreadStatus.IDLE, "run-2")
    write_report(tmp_path, json.dumps(VALID_REPORT))

    result = AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path))

    assert isinstance(result, Finished)
    assert result.report.outcome is Outcome.OK
    assert result.report.model_dump()["score"] == 0.5
    assert fake.sent == []


def test_poll_idle_run_without_a_report_is_nudged_once(tmp_path: Path) -> None:
    fake = polling_ide(ThreadStatus.IDLE, "run-2")

    result = AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path))

    assert len(fake.sent) == 1
    assert fake.sent[0].message.endswith(report_command(TASK_ID, STAGE.name))
    assert isinstance(result, Running)
    assert result.run.nudged is True
    assert result.run.agent_run_id == "run-1"


def test_poll_idle_nudge_run_without_a_report_is_an_error(tmp_path: Path) -> None:
    fake = polling_ide(ThreadStatus.IDLE, "run-9")

    result = AgentExecutor(fake, FakeSourceControl()).poll(
        poll_ctx(tmp_path, agent_run_id="run-9", nudged=True)
    )

    assert result == RunError("no report after nudge")
    assert fake.sent == []


@pytest.mark.parametrize(
    "body",
    ["not json", json.dumps({"outcome": "ok"})],
    ids=["bad-json", "missing-required-field"],
)
def test_poll_invalid_report_counts_as_no_report_and_warns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, body: str
) -> None:
    fake = polling_ide(ThreadStatus.IDLE, "run-2")
    write_report(tmp_path, body)

    with caplog.at_level(logging.WARNING):
        result = AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path))

    assert isinstance(result, Running)
    assert result.run.nudged is True
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING] == [
        "report invalid"
    ]


def test_poll_waiting_thread_without_a_report_asks_the_thread_question(tmp_path: Path) -> None:
    fake = polling_ide(
        ThreadStatus.WAITING_FOR_ANSWER, "run-2", last_message="Which DB?", link=LINK
    )

    result = AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path))

    assert isinstance(result, Finished)
    assert result.report.outcome is Outcome.QUESTIONS
    assert result.report.questions is not None
    assert "Which DB?" in result.report.questions
    assert LINK in result.report.questions
    assert fake.sent == []


@pytest.mark.parametrize("outcome", ["ok", "fail", "needs_human"])
def test_poll_waiting_thread_keeps_a_final_report_the_agent_already_made(
    tmp_path: Path, outcome: str
) -> None:
    fake = polling_ide(ThreadStatus.WAITING_FOR_ANSWER, "run-2", last_message="Approve the spec?")
    write_report(tmp_path, json.dumps({**VALID_REPORT, "outcome": outcome}))

    result = AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path))

    assert isinstance(result, Finished)
    assert result.report.outcome is Outcome(outcome)
    assert result.report.questions is None


def test_poll_keeps_a_final_report_when_a_later_human_run_made_the_thread_latest(
    tmp_path: Path,
) -> None:
    fake = polling_ide(ThreadStatus.IDLE, "run-4")
    write_report(tmp_path, json.dumps({**VALID_REPORT, "outcome": "ok"}))

    result = AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path, agent_run_id="run-1"))

    assert isinstance(result, Finished)
    assert result.report.outcome is Outcome.OK


def test_poll_keeps_a_final_report_when_a_later_run_is_waiting_for_a_click(
    tmp_path: Path,
) -> None:
    fake = polling_ide(ThreadStatus.WAITING_FOR_ANSWER, "run-4", last_message="Approve?")
    write_report(tmp_path, json.dumps({**VALID_REPORT, "outcome": "ok"}))

    result = AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path, agent_run_id="run-1"))

    assert isinstance(result, Finished)
    assert result.report.outcome is Outcome.OK


def test_poll_waits_while_a_later_human_run_is_still_busy_even_with_a_report(
    tmp_path: Path,
) -> None:
    fake = polling_ide(ThreadStatus.BUSY, "run-4")
    write_report(tmp_path, json.dumps({**VALID_REPORT, "outcome": "ok"}))

    result = AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path, agent_run_id="run-1"))

    assert isinstance(result, Running)


def test_poll_without_a_report_still_waits_when_a_later_run_is_latest(tmp_path: Path) -> None:
    fake = polling_ide(ThreadStatus.IDLE, "run-4")

    result = AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path, agent_run_id="run-1"))

    assert isinstance(result, Running)


def test_poll_waiting_thread_prefers_the_question_the_agent_reported(tmp_path: Path) -> None:
    fake = polling_ide(ThreadStatus.WAITING_FOR_ANSWER, "run-2", last_message="Which DB?")
    write_report(
        tmp_path, json.dumps({**VALID_REPORT, "outcome": "questions", "questions": "Which cache?"})
    )

    result = AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path))

    assert isinstance(result, Finished)
    assert result.report.questions == "Which cache?"


def test_poll_waiting_thread_fills_a_reported_question_without_text(tmp_path: Path) -> None:
    fake = polling_ide(ThreadStatus.WAITING_FOR_ANSWER, "run-2", last_message="Which DB?")
    write_report(tmp_path, json.dumps({**VALID_REPORT, "outcome": "questions"}))

    result = AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path))

    assert isinstance(result, Finished)
    assert result.report.questions is not None
    assert "Which DB?" in result.report.questions
    assert result.report.model_dump()["score"] == 0.5


def test_poll_failed_run_is_an_error_not_an_exception(tmp_path: Path) -> None:
    fake = polling_ide(ThreadStatus.FAILED, "run-2")

    assert AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path)) == RunError(
        "agent run failed"
    )


def test_poll_vanished_thread_is_an_error_not_an_exception(tmp_path: Path) -> None:
    fake = polling_ide(ThreadStatus.BUSY, "run-2")
    fake.error = ThreadNotFound("thread show", "thread-1")

    assert AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path)) == RunError(
        "thread not found"
    )


def test_poll_lets_an_unavailable_ide_reach_the_caller(tmp_path: Path) -> None:
    fake = polling_ide(ThreadStatus.BUSY, "run-2")
    fake.error = AgentIDEUnavailable("thread show", "server down")

    with pytest.raises(AgentIDEUnavailable):
        AgentExecutor(fake, FakeSourceControl()).poll(poll_ctx(tmp_path))


def test_cancel_makes_no_ide_call_and_says_so(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fake = polling_ide(ThreadStatus.BUSY, "run-2")
    fake.error = AgentIDEUnavailable("thread show", "must not be touched")

    with caplog.at_level(logging.WARNING):
        AgentExecutor(fake, FakeSourceControl()).cancel(poll_ctx(tmp_path))

    assert fake.error is not None
    assert [r.getMessage() for r in caplog.records] == ["agent ide has no interrupt"]
