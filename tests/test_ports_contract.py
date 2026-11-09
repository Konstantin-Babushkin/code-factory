import json
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fakes import FakeAgentIDE, SentMessage, StartedThread
from stubs import Route, make_dispatch_stub, stub_env

from code_factory.clients.t3 import T3Client
from code_factory.models import ThreadSpec, ThreadState, ThreadStatus
from code_factory.ports import AgentIDE, ThreadBranchTaken, ThreadNotFound

T3_FIXTURES = Path(__file__).parent / "fixtures" / "t3"
CHECKOUT = Path("/factory/repos/spike")
BRANCH = "cf/T-0001"
SPEC = ThreadSpec(f"{BRANCH} discuss", "main", BRANCH)
KNOWN_THREAD_ID = "mcp:00000000-0000-4000-8000-000000000001"
ALREADY_EXISTS_STDERR = "ProjectAlreadyExistsError: project already exists"


def t3_fixture(name: str) -> str:
    return (T3_FIXTURES / name).read_text(encoding="utf-8")


def idle_thread_state() -> ThreadState:
    shown = json.loads(t3_fixture("thread_show_idle.json"))
    return ThreadState(
        thread_id=KNOWN_THREAD_ID,
        status=ThreadStatus.IDLE,
        last_activity=datetime(2026, 11, 6, 4, 36, 29, 652000, tzinfo=UTC),
        last_message=shown["messages"][0]["text"],
        branch="cf/spike-1",
        worktree_path=Path("/home/factory/.t3/worktrees/spike/cf-spike-1"),
        latest_run_id=shown["thread"]["latestRunId"],
        active_run_id=None,
        link=shown["thread"]["link"],
    )


@dataclass(frozen=True)
class IdeWorld:
    branch_holder: str | None = None
    shown: ThreadState | None = None


IdeBuilder = Callable[[IdeWorld], AgentIDE]


def fake_ide(world: IdeWorld) -> FakeAgentIDE:
    ide = FakeAgentIDE()
    if world.branch_holder is not None:
        ide.threads[BRANCH] = world.branch_holder
    if world.shown is not None:
        ide.states[world.shown.thread_id] = deque([world.shown])
    return ide


@pytest.fixture(params=["fake", "t3-stub"])
def build_ide(request: pytest.FixtureRequest, tmp_path: Path) -> IdeBuilder:
    if request.param == "fake":
        return fake_ide

    def build(world: IdeWorld) -> AgentIDE:
        listed = (
            [{"threadId": world.branch_holder, "title": SPEC.title}] if world.branch_holder else []
        )
        routes = [
            Route("thread list *", stdout=json.dumps(listed)),
            Route("thread start *", stdout=t3_fixture("thread_start.json")),
            Route("thread show nope *", stderr=t3_fixture("err_thread_gone.txt"), exit_code=1),
            Route("thread send nope *", stderr=t3_fixture("err_send_not_found.txt"), exit_code=1),
            Route("project add *", stderr=ALREADY_EXISTS_STDERR, exit_code=1),
        ]
        if world.shown is not None:
            routes += [
                Route(
                    f"thread show {world.shown.thread_id} *",
                    stdout=t3_fixture("thread_show_idle.json"),
                ),
                Route(
                    f"thread send {world.shown.thread_id} *",
                    stdout=t3_fixture("thread_send.json"),
                ),
            ]
        stub = make_dispatch_stub(tmp_path / "bin", "t3", routes)
        return T3Client((str(stub.script),), env=stub_env(), timeout_seconds=5)

    return build


def test_a_free_branch_has_no_thread_and_a_thread_can_be_started(build_ide: IdeBuilder) -> None:
    ide = build_ide(IdeWorld())

    assert ide.find_thread(CHECKOUT, BRANCH) is None
    started = ide.start_thread(CHECKOUT, "go", SPEC)

    assert started.thread_id != ""


def test_a_taken_branch_is_found_and_cannot_start_a_second_thread(build_ide: IdeBuilder) -> None:
    ide = build_ide(IdeWorld(branch_holder="mcp:taken"))

    assert ide.find_thread(CHECKOUT, BRANCH) == "mcp:taken"
    with pytest.raises(ThreadBranchTaken) as taken:
        ide.start_thread(CHECKOUT, "go", SPEC)

    assert taken.value.branch == BRANCH
    assert taken.value.thread_id == "mcp:taken"


def test_show_returns_the_scripted_thread_state(build_ide: IdeBuilder) -> None:
    expected = idle_thread_state()
    ide = build_ide(IdeWorld(shown=expected))

    assert ide.show(KNOWN_THREAD_ID) == expected


def test_an_unknown_thread_cannot_be_shown_or_sent_to(build_ide: IdeBuilder) -> None:
    ide = build_ide(IdeWorld())

    with pytest.raises(ThreadNotFound) as shown:
        ide.show("nope")
    with pytest.raises(ThreadNotFound) as sent:
        ide.send("nope", "x")

    assert shown.value.thread_id == "nope"
    assert sent.value.thread_id == "nope"


def test_send_to_a_known_thread_returns_a_run_id(build_ide: IdeBuilder) -> None:
    ide = build_ide(IdeWorld(shown=idle_thread_state()))

    receipt = ide.send(KNOWN_THREAD_ID, "continue")

    assert receipt.run_id != ""


def test_ensure_project_is_safe_to_repeat(build_ide: IdeBuilder) -> None:
    ide = build_ide(IdeWorld())

    ide.ensure_project(CHECKOUT)
    ide.ensure_project(CHECKOUT)


def test_fakes_implement_the_ports_and_record_what_they_were_asked() -> None:
    ide: AgentIDE = FakeAgentIDE()
    shown = idle_thread_state()
    assert isinstance(ide, FakeAgentIDE)
    ide.states[shown.thread_id] = deque([shown])

    started = ide.start_thread(CHECKOUT, "go", SPEC)
    ide.send(shown.thread_id, "continue")

    assert ide.started == [StartedThread(CHECKOUT, "go", SPEC)]
    assert ide.sent == [SentMessage(shown.thread_id, "continue")]
    assert started.thread_id in ide.states
