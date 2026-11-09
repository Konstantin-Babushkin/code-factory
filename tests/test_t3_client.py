import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest
from redaction import assert_secret_absent
from stubs import Stub, make_stub, stub_env, write_script

from code_factory.clients.t3 import T3Client
from code_factory.models import ThreadState, ThreadStatus
from code_factory.ports import AgentIDEError, AgentIDEUnavailable, ThreadNotFound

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


def show_with(
    tmp_path: Path, overrides: dict[str, object], messages: list[str] | None = None
) -> ThreadState:
    shown = json.loads(fixture_text("thread_show_idle.json"))
    shown["thread"].update(overrides)
    if messages is not None:
        shown["messages"] = [{"role": "assistant", "runId": "r", "text": text} for text in messages]
    stub = make_stub(tmp_path / "bin", "t3", stdout=json.dumps(shown))
    return client_with(stub).show(THREAD_ID)


def overrides(status: str, active_run_id: str | None, pending: int) -> dict[str, object]:
    return {"status": status, "activeRunId": active_run_id, "pendingRequestCount": pending}


MAPPING_ROWS = [
    pytest.param(
        "running", None, 1, ThreadStatus.WAITING_FOR_ANSWER, id="pending request wins over running"
    ),
    pytest.param(
        "waiting", None, 0, ThreadStatus.WAITING_FOR_ANSWER, id="waiting is waiting_for_answer"
    ),
    pytest.param(
        "failed", None, 1, ThreadStatus.WAITING_FOR_ANSWER, id="pending request wins over failed"
    ),
    pytest.param("failed", None, 0, ThreadStatus.FAILED, id="failed is failed"),
    pytest.param("interrupted", None, 0, ThreadStatus.FAILED, id="interrupted is failed"),
    pytest.param("cancelled", None, 0, ThreadStatus.FAILED, id="cancelled is failed"),
    pytest.param("rolled_back", None, 0, ThreadStatus.FAILED, id="rolled_back is failed"),
    pytest.param("idle", "run:2", 0, ThreadStatus.BUSY, id="active run makes idle busy"),
    pytest.param("preparing", None, 0, ThreadStatus.BUSY, id="preparing is busy"),
    pytest.param("queued", None, 0, ThreadStatus.BUSY, id="queued is busy"),
    pytest.param("starting", None, 0, ThreadStatus.BUSY, id="starting is busy"),
    pytest.param("running", None, 0, ThreadStatus.BUSY, id="running is busy"),
    pytest.param("idle", None, 0, ThreadStatus.IDLE, id="idle is idle"),
    pytest.param("completed", None, 0, ThreadStatus.IDLE, id="completed is idle"),
]


@pytest.mark.parametrize(("status", "active_run_id", "pending", "expected"), MAPPING_ROWS)
def test_status_mapping(
    tmp_path: Path, status: str, active_run_id: str | None, pending: int, expected: ThreadStatus
) -> None:
    state = show_with(tmp_path, overrides(status, active_run_id, pending))

    assert state.status is expected


def test_status_mapping_rejects_an_unknown_status_instead_of_defaulting(tmp_path: Path) -> None:
    with pytest.raises(AgentIDEError) as caught:
        show_with(tmp_path, overrides("exploded", None, 0))

    assert "unknown thread status" in str(caught.value)
    assert "exploded" in str(caught.value)


def test_status_mapping_clips_and_redacts_an_unknown_status(tmp_path: Path) -> None:
    shown = json.loads(fixture_text("thread_show_idle.json"))
    shown["thread"]["status"] = "SECRET-T3-0003" + "x" * 100
    stub = make_stub(tmp_path / "bin", "t3", stdout=json.dumps(shown))

    with pytest.raises(AgentIDEError) as caught:
        client_with(stub, secrets=("SECRET-T3-0003",)).show(THREAD_ID)

    assert "SECRET-T3-0003" not in str(caught.value)
    assert len(caught.value.detail) < 80


@pytest.mark.parametrize(
    ("fixture", "status", "has_active_run"),
    [
        ("thread_show_busy.json", ThreadStatus.BUSY, True),
        ("thread_show_waiting.json", ThreadStatus.WAITING_FOR_ANSWER, False),
        ("thread_show_failed.json", ThreadStatus.FAILED, False),
        ("thread_show_preparing.json", ThreadStatus.BUSY, False),
    ],
)
def test_derived_show_fixtures_map_to_their_status(
    tmp_path: Path, fixture: str, status: ThreadStatus, has_active_run: bool
) -> None:
    stub = make_stub(tmp_path / "bin", "t3", stdout=fixture_text(fixture))

    state = client_with(stub).show(THREAD_ID)

    assert state.status is status
    assert (state.active_run_id is not None) is has_active_run


def test_show_of_a_preparing_thread_has_no_branch_or_worktree(tmp_path: Path) -> None:
    stub = make_stub(tmp_path / "bin", "t3", stdout=fixture_text("thread_show_preparing.json"))

    state = client_with(stub).show(THREAD_ID)

    assert state.branch is None
    assert state.worktree_path is None


def test_show_without_messages_has_no_last_message(tmp_path: Path) -> None:
    assert show_with(tmp_path, {}, messages=[]).last_message is None


def test_show_takes_the_last_of_several_messages(tmp_path: Path) -> None:
    assert show_with(tmp_path, {}, messages=["one", "two", "three"]).last_message == "three"


def test_show_of_a_gone_thread_is_thread_not_found(tmp_path: Path) -> None:
    stub = make_stub(
        tmp_path / "bin", "t3", stderr="Thread nope is no longer available.\n", exit_code=1
    )

    with pytest.raises(ThreadNotFound) as caught:
        client_with(stub).show("nope")

    assert caught.value.thread_id == "nope"


def test_show_with_the_server_down_is_unavailable(tmp_path: Path) -> None:
    stub = make_stub(
        tmp_path / "bin", "t3", stderr=fixture_text("err_server_down.txt"), exit_code=1
    )

    with pytest.raises(AgentIDEUnavailable):
        client_with(stub).show(THREAD_ID)


def test_show_timeout_is_unavailable(tmp_path: Path) -> None:
    (tmp_path / "bin").mkdir()
    script = write_script(tmp_path / "bin" / "t3", "exec sleep 30")
    client = T3Client((str(script),), env=stub_env(), timeout_seconds=0.5)

    with pytest.raises(AgentIDEUnavailable):
        client.show(THREAD_ID)


def test_show_with_a_missing_binary_is_unavailable(tmp_path: Path) -> None:
    client = T3Client((str(tmp_path / "missing-t3"),), env=stub_env(), timeout_seconds=5)

    with pytest.raises(AgentIDEUnavailable):
        client.show(THREAD_ID)


def test_show_output_shape_error_never_echoes_stdout(tmp_path: Path) -> None:
    stub = make_stub(tmp_path / "bin", "t3", stdout="MESSAGE-TEXT-MARKER not json")

    with pytest.raises(AgentIDEError) as caught:
        client_with(stub).show(THREAD_ID)

    assert "MESSAGE-TEXT-MARKER" not in str(caught.value)
    assert "unexpected output shape" in str(caught.value)


def test_show_without_updated_at_is_a_shape_error(tmp_path: Path) -> None:
    shown = json.loads(fixture_text("thread_show_idle.json"))
    del shown["thread"]["updatedAt"]
    stub = make_stub(tmp_path / "bin", "t3", stdout=json.dumps(shown))

    with pytest.raises(AgentIDEError, match="unexpected output shape"):
        client_with(stub).show(THREAD_ID)


def test_show_with_a_naive_updated_at_is_a_shape_error(tmp_path: Path) -> None:
    shown = json.loads(fixture_text("thread_show_idle.json"))
    shown["thread"]["updatedAt"] = "2026-11-06T04:36:29.652"
    stub = make_stub(tmp_path / "bin", "t3", stdout=json.dumps(shown))

    with pytest.raises(AgentIDEError, match="unexpected output shape"):
        client_with(stub).show(THREAD_ID)


def test_show_failure_redacts_a_known_secret(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "SECRET-T3-0001"
    stub = make_stub(tmp_path / "bin", "t3", stderr=f"boom {secret} boom", exit_code=1)

    with caplog.at_level(logging.DEBUG), pytest.raises(AgentIDEError) as caught:
        client_with(stub, secrets=(secret,)).show(THREAD_ID)

    assert_secret_absent(
        secret, texts=[str(caught.value)], records=caplog.records, root=tmp_path / "store"
    )
    assert "***" in str(caught.value)
