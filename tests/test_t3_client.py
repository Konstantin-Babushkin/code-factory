import json
import logging
import shlex
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest
from redaction import assert_secret_absent
from stubs import DispatchStub, Route, Stub, make_dispatch_stub, make_stub, stub_env, write_script

from code_factory.clients.t3 import T3Client
from code_factory.models import (
    AgentChoice,
    SendReceipt,
    ThreadSpec,
    ThreadStart,
    ThreadState,
    ThreadStatus,
)
from code_factory.ports import (
    AgentIDE,
    AgentIDEError,
    AgentIDEOutcomeUnknown,
    AgentIDEUnavailable,
    ThreadBranchTaken,
    ThreadLookupUncertain,
    ThreadNotFound,
)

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


CHECKOUT = Path("/factory/repos/spike")
BRANCH = "cf/T-0001"
TASK_ID = "T-0001"
MESSAGE = "MESSAGE-BODY-MARKER please implement the thing"
OTHER_THREAD = "mcp:00000000-0000-4000-8000-000000000002"
LIST_CALL = ["thread", "list", f"--project={CHECKOUT}", "--json"]
START_ROUTE = Route("thread start *", stdout=fixture_text("thread_start.json"))
EMPTY_LIST_ROUTE = Route("thread list *", stdout="[]")


def list_json(*titles: str) -> str:
    return json.dumps(
        [
            {"threadId": f"mcp:{index}", "title": title, "status": "idle"}
            for index, title in enumerate(titles)
        ]
    )


def show_json(branch: str | None) -> str:
    shown = json.loads(fixture_text("thread_show_idle.json"))
    shown["thread"]["branch"] = branch
    return json.dumps(shown)


def unknown_status_show_json() -> str:
    shown = json.loads(fixture_text("thread_show_idle.json"))
    shown["thread"]["status"] = "weird-status"
    return json.dumps(shown)


def dispatch(tmp_path: Path, *routes: Route) -> tuple[DispatchStub, T3Client]:
    stub = make_dispatch_stub(tmp_path / "bin", "t3", routes)
    return stub, T3Client((str(stub.script),), env=stub_env(), timeout_seconds=5)


def spec(agent: AgentChoice | None = None, worktree_base: str = "main") -> ThreadSpec:
    return ThreadSpec(
        title="0001 discuss · Sample task",
        worktree_base=worktree_base,
        branch=BRANCH,
        task_id=TASK_ID,
        agent=agent,
    )


def lookup_record(records: list[logging.LogRecord]) -> logging.LogRecord:
    return next(record for record in records if record.getMessage() == "t3 thread lookup")


def test_find_thread_with_no_threads_is_none_after_one_list_call(tmp_path: Path) -> None:
    stub, client = dispatch(tmp_path, EMPTY_LIST_ROUTE)

    assert client.find_thread(CHECKOUT, BRANCH, TASK_ID) is None
    assert stub.calls() == [LIST_CALL]


def test_find_thread_still_finds_a_legacy_branch_first_title_on_that_branch(
    tmp_path: Path,
) -> None:
    stub, client = dispatch(
        tmp_path,
        Route("thread list *", stdout=list_json("operator thread", f"{BRANCH} discuss")),
        Route("thread show mcp:1 *", stdout=show_json(BRANCH)),
    )

    assert client.find_thread(CHECKOUT, BRANCH, TASK_ID) == "mcp:1"
    assert stub.calls() == [LIST_CALL, ["thread", "show", "mcp:1", "--json", "--messages=1"]]


def test_find_thread_rejects_a_legacy_branch_first_title_whose_thread_is_on_another_branch(
    tmp_path: Path,
) -> None:
    stub, client = dispatch(
        tmp_path,
        Route("thread list *", stdout=list_json(f"{BRANCH} discuss")),
        Route("thread show mcp:0 *", stdout=show_json("cf/unrelated")),
    )

    assert client.find_thread(CHECKOUT, BRANCH, TASK_ID) is None
    assert stub.calls() == [LIST_CALL, ["thread", "show", "mcp:0", "--json", "--messages=1"]]


def test_find_thread_matches_task_number_title(tmp_path: Path) -> None:
    stub, client = dispatch(
        tmp_path,
        Route("thread list *", stdout=list_json("operator thread", "0009 implement · some work")),
        Route("thread show mcp:1 *", stdout=show_json(BRANCH)),
    )

    assert client.find_thread(CHECKOUT, BRANCH, "T-0009") == "mcp:1"
    assert stub.calls() == [LIST_CALL, ["thread", "show", "mcp:1", "--json", "--messages=1"]]


def test_find_thread_skips_a_same_number_session_thread_on_another_branch(
    tmp_path: Path,
) -> None:
    stub, client = dispatch(
        tmp_path,
        Route(
            "thread list *",
            stdout=list_json("0001 ai_review session · work", "0001 implement · work"),
        ),
        Route("thread show mcp:0 *", stdout=show_json(f"{BRANCH}-session-1")),
        Route("thread show mcp:1 *", stdout=show_json(BRANCH)),
    )

    assert client.find_thread(CHECKOUT, BRANCH, TASK_ID) == "mcp:1"
    assert len(stub.calls()) == 3


def test_find_thread_never_shows_the_same_thread_twice(tmp_path: Path) -> None:
    stub, client = dispatch(
        tmp_path,
        Route("thread list *", stdout=list_json("0001 ai_review session · work", "other")),
        Route("thread show *", stdout=show_json("cf/other")),
    )

    assert client.find_thread(CHECKOUT, BRANCH, TASK_ID) is None
    shown = [call[2] for call in stub.calls() if call[1] == "show"]
    assert sorted(shown) == ["mcp:0", "mcp:1"]


def test_find_thread_matches_the_shown_branch_when_the_title_does_not(tmp_path: Path) -> None:
    stub, client = dispatch(
        tmp_path,
        Route("thread list *", stdout=list_json("operator thread")),
        Route("thread show mcp:0 *", stdout=show_json(BRANCH)),
    )

    assert client.find_thread(CHECKOUT, BRANCH, TASK_ID) == "mcp:0"
    assert stub.calls() == [LIST_CALL, ["thread", "show", "mcp:0", "--json", "--messages=1"]]


def test_find_thread_does_not_match_a_branch_that_only_shares_a_prefix(tmp_path: Path) -> None:
    _, client = dispatch(
        tmp_path,
        Route("thread list *", stdout=list_json(f"{BRANCH}1 other")),
        Route("thread show *", stdout=show_json(f"{BRANCH}1")),
    )

    assert client.find_thread(CHECKOUT, BRANCH, TASK_ID) is None


def test_find_thread_skips_a_thread_that_vanished_between_list_and_show(tmp_path: Path) -> None:
    _, client = dispatch(
        tmp_path,
        Route("thread list *", stdout=list_json("a", "b")),
        Route("thread show mcp:0 *", stderr="Thread mcp:0 is no longer available.", exit_code=1),
        Route("thread show mcp:1 *", stdout=show_json(BRANCH)),
    )

    assert client.find_thread(CHECKOUT, BRANCH, TASK_ID) == "mcp:1"


def unreadable_routes(last_branch: str) -> tuple[Route, ...]:
    return (
        Route("thread list *", stdout=list_json("a", "b", "c")),
        Route("thread show mcp:0 *", stderr="boom", exit_code=1),
        Route("thread show mcp:1 *", stdout=unknown_status_show_json()),
        Route("thread show mcp:2 *", stdout=show_json(last_branch)),
    )


def test_find_thread_skips_an_unreadable_thread_and_still_matches_a_later_one(
    tmp_path: Path,
) -> None:
    _, client = dispatch(tmp_path, *unreadable_routes(BRANCH))

    assert client.find_thread(CHECKOUT, BRANCH, TASK_ID) == "mcp:2"


def test_find_thread_with_no_match_after_an_unreadable_thread_is_lookup_uncertain(
    tmp_path: Path,
) -> None:
    _, client = dispatch(tmp_path, *unreadable_routes("cf/other"))

    with pytest.raises(ThreadLookupUncertain) as caught:
        client.find_thread(CHECKOUT, BRANCH, TASK_ID)

    assert not isinstance(caught.value, AgentIDEUnavailable)
    assert caught.value.thread_ids == ("mcp:0", "mcp:1")
    assert caught.value.branch == BRANCH


def test_find_thread_propagates_unavailable_from_show(tmp_path: Path) -> None:
    stub, client = dispatch(
        tmp_path,
        Route("thread list *", stdout=list_json("a", "b")),
        Route("thread show mcp:0 *", stderr=fixture_text("err_server_down.txt"), exit_code=1),
        Route("thread show mcp:1 *", stdout=show_json(BRANCH)),
    )

    with pytest.raises(AgentIDEUnavailable):
        client.find_thread(CHECKOUT, BRANCH, TASK_ID)

    assert ["thread", "show", "mcp:1", "--json", "--messages=1"] not in stub.calls()


def test_find_thread_logs_a_warning_naming_each_unreadable_thread(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _, client = dispatch(tmp_path, *unreadable_routes(BRANCH))

    with caplog.at_level(logging.INFO):
        client.find_thread(CHECKOUT, BRANCH, TASK_ID)

    recs = [
        record
        for record in caplog.records
        if record.levelno == logging.WARNING and record.getMessage() == "t3 thread unreadable"
    ]
    assert [vars(r)["thread_id"] for r in recs] == ["mcp:0", "mcp:1"]
    assert all(vars(r)["branch"] == BRANCH for r in recs)


def test_find_thread_shows_at_most_fifty_untitled_threads_and_logs_both_counts(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    stub, client = dispatch(
        tmp_path,
        Route("thread list *", stdout=list_json(*[f"other {index}" for index in range(60)])),
        Route("thread show *", stdout=show_json("cf/other")),
    )

    with caplog.at_level(logging.INFO):
        assert client.find_thread(CHECKOUT, BRANCH, TASK_ID) is None

    assert len(stub.calls()) == 1 + 50
    record = lookup_record(caplog.records)
    assert (vars(record)["count"], vars(record)["scanned"], vars(record)["branch"]) == (
        60,
        50,
        BRANCH,
    )


def test_find_thread_matches_a_numbered_thread_older_than_the_scan_limit(tmp_path: Path) -> None:
    titles = [f"other {index}" for index in range(60)]
    titles[55] = "0001 implement · work"
    stub, client = dispatch(
        tmp_path,
        Route("thread list *", stdout=list_json(*titles)),
        Route("thread show mcp:55 *", stdout=show_json(BRANCH)),
    )

    assert client.find_thread(CHECKOUT, BRANCH, TASK_ID) == "mcp:55"
    assert stub.calls() == [LIST_CALL, ["thread", "show", "mcp:55", "--json", "--messages=1"]]


def test_find_thread_matches_a_legacy_branch_title_older_than_the_scan_limit(
    tmp_path: Path,
) -> None:
    titles = [f"other {index}" for index in range(60)]
    titles[57] = f"{BRANCH} discuss"
    stub, client = dispatch(
        tmp_path,
        Route("thread list *", stdout=list_json(*titles)),
        Route("thread show mcp:57 *", stdout=show_json(BRANCH)),
    )

    assert client.find_thread(CHECKOUT, BRANCH, TASK_ID) == "mcp:57"
    assert stub.calls() == [LIST_CALL, ["thread", "show", "mcp:57", "--json", "--messages=1"]]


def test_find_thread_with_an_unknown_project_is_an_error_not_unavailable(tmp_path: Path) -> None:
    _, client = dispatch(
        tmp_path,
        Route("thread list *", stderr=fixture_text("err_project_missing.txt"), exit_code=1),
    )

    with pytest.raises(AgentIDEError) as caught:
        client.find_thread(CHECKOUT, BRANCH, TASK_ID)

    assert not isinstance(caught.value, AgentIDEUnavailable)


def test_start_thread_on_a_free_branch_sends_the_message_on_stdin(tmp_path: Path) -> None:
    stub, client = dispatch(tmp_path, EMPTY_LIST_ROUTE, START_ROUTE)

    started = client.start_thread(CHECKOUT, MESSAGE, spec())

    assert started == ThreadStart(thread_id=OTHER_THREAD, run_id="run:thread:mcp%3A0002:ordinal:1")
    assert stub.calls()[1] == [
        "thread",
        "start",
        str(CHECKOUT),
        "-",
        "--title=0001 discuss · Sample task",
        "--worktree=main",
        f"--branch={BRANCH}",
        "--json",
    ]
    assert stub.stdin_of(1) == MESSAGE


def test_start_thread_with_an_agent_choice_adds_provider_and_model_before_json(
    tmp_path: Path,
) -> None:
    stub, client = dispatch(tmp_path, EMPTY_LIST_ROUTE, START_ROUTE)

    client.start_thread(CHECKOUT, MESSAGE, spec(AgentChoice("claudeAgent", "claude-sonnet-5-5")))

    assert stub.calls()[1][-3:] == [
        "--provider=claudeAgent",
        "--model=claude-sonnet-5-5",
        "--json",
    ]


def test_start_thread_without_a_run_id_returns_none_run_id(tmp_path: Path) -> None:
    started_without_run = json.dumps(
        {"threadId": OTHER_THREAD, "projectId": "p-0001", "runId": None}
    )
    _, client = dispatch(
        tmp_path, EMPTY_LIST_ROUTE, Route("thread start *", stdout=started_without_run)
    )

    assert client.start_thread(CHECKOUT, MESSAGE, spec()).run_id is None


def test_start_thread_keeps_a_dash_leading_worktree_base_as_one_argument(tmp_path: Path) -> None:
    stub, client = dispatch(tmp_path, EMPTY_LIST_ROUTE, START_ROUTE)

    client.start_thread(CHECKOUT, MESSAGE, spec(worktree_base="-x"))

    assert "--worktree=-x" in stub.calls()[1]


def test_start_thread_on_a_taken_branch_raises_without_calling_start(tmp_path: Path) -> None:
    stub, client = dispatch(
        tmp_path,
        Route("thread list *", stdout=list_json(f"{BRANCH} discuss")),
        Route("thread show mcp:0 *", stdout=show_json(BRANCH)),
        START_ROUTE,
    )

    with pytest.raises(ThreadBranchTaken) as caught:
        client.start_thread(CHECKOUT, MESSAGE, spec())

    assert (caught.value.branch, caught.value.thread_id) == (BRANCH, "mcp:0")
    assert [call[1] for call in stub.calls()] == ["list", "show"]


@pytest.mark.parametrize(
    "stdout",
    [
        pytest.param("not json", id="not json"),
        pytest.param('{"projectId": "p"}', id="no thread id"),
    ],
)
def test_start_thread_output_shape_error_is_an_agent_ide_error(tmp_path: Path, stdout: str) -> None:
    _, client = dispatch(tmp_path, EMPTY_LIST_ROUTE, Route("thread start *", stdout=stdout))

    with pytest.raises(AgentIDEError, match="unexpected output shape"):
        client.start_thread(CHECKOUT, MESSAGE, spec())


def test_send_passes_the_message_on_stdin_and_returns_the_run_id(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    stub, client = dispatch(
        tmp_path, Route("thread send *", stdout=fixture_text("thread_send.json"))
    )

    with caplog.at_level(logging.INFO):
        receipt = client.send("mcp:1", MESSAGE)

    assert receipt == SendReceipt(run_id="run:thread:mcp%3A0001:ordinal:4")
    assert stub.calls() == [["thread", "send", "mcp:1", "-", "--json"]]
    assert stub.stdin_of(0) == MESSAGE
    sent = next(record for record in caplog.records if record.getMessage() == "t3 message sent")
    assert (vars(sent)["delivery"], vars(sent)["thread_id"]) == ("started", "mcp:1")


def test_send_to_an_unknown_thread_is_thread_not_found(tmp_path: Path) -> None:
    _, client = dispatch(
        tmp_path, Route("thread send *", stderr=fixture_text("err_send_not_found.txt"), exit_code=1)
    )

    with pytest.raises(ThreadNotFound) as caught:
        client.send("nope", MESSAGE)

    assert caught.value.thread_id == "nope"


def test_send_output_shape_error_is_an_agent_ide_error(tmp_path: Path) -> None:
    _, client = dispatch(tmp_path, Route("thread send *", stdout="{}"))

    with pytest.raises(AgentIDEError, match="unexpected output shape"):
        client.send("mcp:1", MESSAGE)


def test_start_and_send_keep_the_message_out_of_argv_and_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    stub, client = dispatch(
        tmp_path,
        EMPTY_LIST_ROUTE,
        START_ROUTE,
        Route("thread send *", stdout=fixture_text("thread_send.json")),
    )

    with caplog.at_level(logging.DEBUG):
        client.start_thread(CHECKOUT, MESSAGE, spec())
        client.send(OTHER_THREAD, MESSAGE)

    assert all(MESSAGE not in arg for call in stub.calls() for arg in call)
    assert all("--wait" not in arg for call in stub.calls() for arg in call)
    assert all(MESSAGE not in str(vars(record)) for record in caplog.records)


def find_attempt(client: T3Client) -> object:
    return client.find_thread(CHECKOUT, BRANCH, TASK_ID)


def start_attempt(client: T3Client) -> object:
    return client.start_thread(CHECKOUT, MESSAGE, spec())


def send_attempt(client: T3Client) -> object:
    return client.send("mcp:1", MESSAGE)


@pytest.mark.parametrize(
    ("operation", "attempt"),
    [("list", find_attempt), ("start", start_attempt), ("send", send_attempt)],
)
def test_find_start_and_send_failures_redact_a_known_secret(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    operation: str,
    attempt: Callable[[T3Client], object],
) -> None:
    secret = "SECRET-T3-0002"
    failing = Route(f"thread {operation} *", stderr=f"denied {secret}", exit_code=1)
    stub = make_dispatch_stub(tmp_path / "bin", "t3", [failing, EMPTY_LIST_ROUTE, START_ROUTE])
    client = T3Client((str(stub.script),), env=stub_env(), timeout_seconds=5, secrets=(secret,))

    with caplog.at_level(logging.DEBUG), pytest.raises(AgentIDEError) as caught:
        attempt(client)

    assert_secret_absent(
        secret, texts=[str(caught.value)], records=caplog.records, root=tmp_path / "store"
    )


def test_t3_client_is_an_agent_ide(tmp_path: Path) -> None:
    stub = make_stub(tmp_path / "bin", "t3")

    ide: AgentIDE = T3Client((str(stub.script),), env=stub_env(), timeout_seconds=5)

    assert ide is not None


def hanging_client(tmp_path: Path, hung_call: str) -> T3Client:
    (tmp_path / "bin").mkdir()
    script = write_script(
        tmp_path / "bin" / "t3",
        f'case "$1 $2" in\n  {shlex.quote(hung_call)}) exec sleep 30 ;;\n  *) echo "[]" ;;\nesac',
    )
    return T3Client((str(script),), env=stub_env(), timeout_seconds=0.5)


@pytest.mark.parametrize(
    ("operation", "attempt", "context"),
    [
        (
            "thread start",
            lambda client: client.start_thread(CHECKOUT, MESSAGE, spec()),
            {"branch": BRANCH},
        ),
        ("thread send", lambda client: client.send(THREAD_ID, MESSAGE), {"thread_id": THREAD_ID}),
    ],
    ids=["thread-start", "thread-send"],
)
def test_a_timeout_on_a_mutating_call_is_outcome_unknown(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    operation: str,
    attempt: Callable[[T3Client], object],
    context: dict[str, str],
) -> None:
    client = hanging_client(tmp_path, operation)

    with caplog.at_level(logging.INFO), pytest.raises(AgentIDEOutcomeUnknown) as caught:
        attempt(client)

    assert not isinstance(caught.value, AgentIDEUnavailable)
    assert caught.value.operation == operation
    unknown = [r for r in caplog.records if r.getMessage() == "t3 call outcome unknown"]
    assert len(unknown) == 1
    assert vars(unknown[0])["result"] == operation
    for key, value in context.items():
        assert vars(unknown[0])[key] == value
    assert_secret_absent(MESSAGE, records=caplog.records)


def test_a_timeout_on_project_add_is_unavailable_because_it_is_safe_to_repeat(
    tmp_path: Path,
) -> None:
    client = hanging_client(tmp_path, "project add")

    with pytest.raises(AgentIDEUnavailable) as caught:
        client.ensure_project(CHECKOUT)

    assert not isinstance(caught.value, AgentIDEOutcomeUnknown)


def test_a_timeout_on_thread_list_stays_unavailable(tmp_path: Path) -> None:
    client = hanging_client(tmp_path, "thread list")

    with pytest.raises(AgentIDEUnavailable) as caught:
        client.find_thread(CHECKOUT, BRANCH, TASK_ID)

    assert not isinstance(caught.value, AgentIDEOutcomeUnknown)


def test_send_with_a_missing_binary_is_unavailable(tmp_path: Path) -> None:
    client = T3Client((str(tmp_path / "missing-t3"),), env=stub_env(), timeout_seconds=5)

    with pytest.raises(AgentIDEUnavailable):
        client.send(THREAD_ID, MESSAGE)


def test_ping_runs_the_recorded_thread_list_and_ignores_the_body(tmp_path: Path) -> None:
    stub = make_stub(tmp_path / "bin", "t3", stdout=fixture_text("thread_list.json"))

    client_with(stub).ping(Path("/factory/repos/r"))

    assert stub.argv() == ["thread", "list", "--project=/factory/repos/r", "--json"]


def test_ping_with_the_server_down_is_unavailable(tmp_path: Path) -> None:
    stub = make_stub(
        tmp_path / "bin", "t3", stderr=fixture_text("err_server_down.txt"), exit_code=1
    )

    with pytest.raises(AgentIDEUnavailable):
        client_with(stub).ping(Path("/factory/repos/r"))


def test_ping_timeout_is_unavailable(tmp_path: Path) -> None:
    (tmp_path / "bin").mkdir()
    script = write_script(tmp_path / "bin" / "t3", "exec sleep 30")
    client = T3Client((str(script),), env=stub_env(), timeout_seconds=0.5)

    with pytest.raises(AgentIDEUnavailable):
        client.ping(Path("/factory/repos/r"))


def test_ping_with_a_missing_project_is_a_plain_ide_error(tmp_path: Path) -> None:
    stub = make_stub(
        tmp_path / "bin", "t3", stderr=fixture_text("err_project_missing.txt"), exit_code=1
    )

    with pytest.raises(AgentIDEError) as caught:
        client_with(stub).ping(Path("/factory/repos/r"))

    assert not isinstance(caught.value, AgentIDEUnavailable)


def test_find_thread_with_a_non_list_output_is_a_shape_error(tmp_path: Path) -> None:
    _, client = dispatch(tmp_path, Route("thread list *", stdout="{}"))

    with pytest.raises(AgentIDEError, match="unexpected output shape"):
        client.find_thread(CHECKOUT, BRANCH, TASK_ID)
