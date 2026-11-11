import json
import socket
from datetime import UTC, datetime
from pathlib import Path

import pytest
from http_stub import Reply, serve
from redaction import assert_secret_absent
from stubs import Route, make_dispatch_stub, stub_env

from code_factory.clients.t3 import T3Client
from code_factory.models import AnsweredQuestion
from code_factory.ports import AgentIDEError, AgentIDEUnavailable, ThreadNotFound

THREAD_ID = "mcp:00000000-0000-4000-8000-000000000001"
TOKEN = "SECRET-READ-TOKEN-" + "x" * 40
TOKEN_ROUTE = Route("auth session issue *", stdout=f"INFO (#30): Migrations ran\n{TOKEN}\n")


def user_input(answer: str | None, completed_at: str) -> dict[str, object]:
    item: dict[str, object] = {
        "type": "user_input_request",
        "status": "completed",
        "completedAt": completed_at,
        "questions": [
            {
                "id": "q",
                "options": [{"label": "Approve"}, {"label": "Reject"}],
                "multiSelect": False,
            }
        ],
    }
    if answer is not None:
        item["questionAnswer"] = {"answers": {"Approve the spec?": answer}}
    return {"position": 3, "item": item}


def transcript(*entries: dict[str, object]) -> str:
    other = {"position": 1, "item": {"type": "assistant_message", "text": "hello"}}
    return json.dumps({"threadId": THREAD_ID, "items": [other, *entries]})


def client_for(tmp_path: Path, server_url: str, routes: list[Route] | None = None) -> T3Client:
    stub = make_dispatch_stub(tmp_path / "bin", "t3", routes or [TOKEN_ROUTE])
    return T3Client(
        (str(stub.script),),
        env=stub_env(),
        timeout_seconds=5,
        secrets=(),
        server_url=server_url,
    )


def test_answered_questions_are_typed_and_ordered_by_completion(tmp_path: Path) -> None:
    body = transcript(
        user_input("Reject", "2026-11-11T08:50:00.000Z"),
        user_input("Approve", "2026-11-11T08:49:41.508Z"),
    )

    with serve([Reply(body=body)]) as server:
        answered = client_for(tmp_path, server.base_url).answered_questions(THREAD_ID)

    assert answered == [
        AnsweredQuestion(
            options=["Approve", "Reject"],
            answers={"Approve the spec?": "Approve"},
            completed_at=datetime(2026, 11, 11, 8, 49, 41, 508000, tzinfo=UTC),
        ),
        AnsweredQuestion(
            options=["Approve", "Reject"],
            answers={"Approve the spec?": "Reject"},
            completed_at=datetime(2026, 11, 11, 8, 50, tzinfo=UTC),
        ),
    ]


def test_the_request_carries_the_scoped_token_and_the_protocol_header(tmp_path: Path) -> None:
    with serve([Reply(body=transcript())]) as server:
        client_for(tmp_path, server.base_url).answered_questions(THREAD_ID)

    [request] = server.requests
    assert (
        request.path
        == "/api/orchestration/threads/mcp%3A00000000-0000-4000-8000-000000000001/transcript"
    )
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert request.headers["x-t3-orchestration-protocol"] == "2"


def test_an_unanswered_question_and_other_items_are_not_decisions(tmp_path: Path) -> None:
    with serve([Reply(body=transcript(user_input(None, "2026-11-11T08:49:41.508Z")))]) as server:
        answered = client_for(tmp_path, server.base_url).answered_questions(THREAD_ID)

    assert answered == []


def test_a_missing_thread_is_thread_not_found(tmp_path: Path) -> None:
    with serve([Reply(status=404, body="{}")]) as server, pytest.raises(ThreadNotFound):
        client_for(tmp_path, server.base_url).answered_questions(THREAD_ID)


def test_a_server_error_is_an_agent_ide_error_without_the_token(tmp_path: Path) -> None:
    with serve([Reply(status=500, body="boom")]) as server, pytest.raises(AgentIDEError) as caught:
        client_for(tmp_path, server.base_url).answered_questions(THREAD_ID)

    assert "HTTP 500" in str(caught.value)
    assert_secret_absent(TOKEN, texts=[str(caught.value)])


def test_an_unexpected_body_is_an_agent_ide_error(tmp_path: Path) -> None:
    with (
        serve([Reply(body='{"unexpected": true}')]) as server,
        pytest.raises(AgentIDEError) as caught,
    ):
        client_for(tmp_path, server.base_url).answered_questions(THREAD_ID)

    assert "unexpected output shape" in str(caught.value)


def test_an_unreachable_server_is_unavailable_and_never_names_the_token(tmp_path: Path) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{probe.getsockname()[1]}"

    with pytest.raises(AgentIDEUnavailable) as caught:
        client_for(tmp_path, url).answered_questions(THREAD_ID)

    assert_secret_absent(TOKEN, texts=[str(caught.value)])


TOKEN_FAILURES = {
    "the command fails": Route("auth session issue *", stderr="denied", exit_code=1),
    "the output has no token": Route("auth session issue *", stdout="INFO only a log line\n"),
}


@pytest.mark.parametrize("case", list(TOKEN_FAILURES))
def test_no_token_means_no_request(case: str, tmp_path: Path) -> None:
    with serve([Reply(body=transcript())]) as server, pytest.raises(AgentIDEError):
        client_for(tmp_path, server.base_url, [TOKEN_FAILURES[case]]).answered_questions(THREAD_ID)

    assert server.requests == []
