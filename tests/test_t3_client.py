import json
from datetime import UTC, datetime
from pathlib import Path

from stubs import Stub, make_stub, stub_env

from code_factory.clients.t3 import T3Client
from code_factory.models import ThreadState, ThreadStatus

T3_FIXTURES = Path(__file__).parent / "fixtures" / "t3"
THREAD_ID = "mcp:00000000-0000-4000-8000-000000000001"


def fixture_text(name: str) -> str:
    return (T3_FIXTURES / name).read_text(encoding="utf-8")


def client_with(stub: Stub, secrets: tuple[str, ...] = ()) -> T3Client:
    return T3Client((str(stub.script),), env=stub_env(), timeout_seconds=5, secrets=secrets)


def test_show_returns_a_typed_thread_state_from_a_recorded_show(tmp_path: Path) -> None:
    stub = make_stub(tmp_path / "bin", "t3", stdout=fixture_text("thread_show_idle.json"))
    shown = json.loads(fixture_text("thread_show_idle.json"))

    state = client_with(stub).show(THREAD_ID)

    assert state == ThreadState(
        thread_id=THREAD_ID,
        status=ThreadStatus.IDLE,
        last_activity=datetime(2026, 11, 6, 4, 36, 29, 652000, tzinfo=UTC),
        last_message=shown["messages"][0]["text"],
        branch="cf/spike-1",
        worktree_path=Path("/home/factory/.t3/worktrees/spike/cf-spike-1"),
        latest_run_id=shown["thread"]["latestRunId"],
        active_run_id=None,
        link=shown["thread"]["link"],
    )


def test_show_asks_for_json_and_the_latest_message_only(tmp_path: Path) -> None:
    stub = make_stub(tmp_path / "bin", "t3", stdout=fixture_text("thread_show_idle.json"))

    client_with(stub).show(THREAD_ID)

    assert stub.argv() == ["thread", "show", THREAD_ID, "--json", "--messages=1"]
