from pathlib import Path

from fakes import FakeAgentIDE, thread_state

from code_factory.models import ThreadSpec, ThreadStatus

BRANCH = "cf/T-0001-sample-task"
SPEC = ThreadSpec(title=f"{BRANCH} Sample task", worktree_base="main", branch=BRANCH, agent=None)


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
