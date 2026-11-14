import base64
import copy
import hashlib
import json
import logging
import socket
import stat
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs

import pytest
from http_stub import RecordedRequest, Reply, serve
from redaction import assert_secret_absent
from stubs import DispatchStub, Route, make_dispatch_stub, stub_env

from code_factory.clients.t3 import T3Client
from code_factory.models import MetadataFailure, Organize
from code_factory.ports import (
    AgentIDEError,
    AgentIDEUnavailable,
    ThreadMetadataUnavailable,
    ThreadNotFound,
)

MCP_FIXTURES = Path(__file__).parent / "fixtures" / "t3" / "mcp"
NOW = datetime(2026, 11, 12, 9, 0, tzinfo=UTC)
THREAD = "mcp:00000000-0000-4000-8000-000000000001"
TITLE = "0000 implement · recorded fixture"
CLIENT_NAME = "code-factory-test"
OLD_TOKEN = "stored-token-secret-0001"
NEW_TOKEN = "access-token-placeholder"
OLD_SESSION = "session-old"
OLD_CLIENT_NAME = "code-factory-old"
NEW_SESSION = "session-new"
MCP_SESSION = "mcp-session-1"
REGISTER_PATH = "/oauth/mcp/register"
DECISION_PATH = "/oauth/mcp/decision"
TOKEN_PATH = "/oauth/mcp/token"
MINT_PATHS = [REGISTER_PATH, DECISION_PATH, TOKEN_PATH]


def mcp_text(name: str) -> str:
    return (MCP_FIXTURES / name).read_text(encoding="utf-8")


INIT = Reply(body=mcp_text("initialize_response.json"), headers={"mcp-session-id": MCP_SESSION})
RENAME_OK = Reply(body=mcp_text("rename_response.json"))
SETTLE_OK = Reply(body=mcp_text("settle_response.json"))
UNAUTHORIZED = Reply(status=401, body=mcp_text("unauthorized_401.json"))
MINT = [
    Reply(status=201, body=mcp_text("register_response.json")),
    Reply(body=mcp_text("decision_response.json")),
    Reply(body=mcp_text("token_response.json")),
]


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


@dataclass
class Rig:
    client: T3Client
    token_file: Path
    cli: DispatchStub
    clock: Clock

    def stored(self) -> dict[str, object]:
        loaded: dict[str, object] = json.loads(self.token_file.read_text(encoding="utf-8"))
        return loaded

    def store_token(
        self,
        *,
        expires_in: timedelta,
        session_id: str | None = OLD_SESSION,
        client_name: str | None = None,
    ) -> None:
        payload: dict[str, object] = {
            "access_token": OLD_TOKEN,
            "expires_at": (NOW + expires_in).isoformat(),
            "session_id": session_id,
            "client_id": "old-client",
        }
        if client_name is not None:
            payload["client_name"] = client_name
        self.token_file.write_text(json.dumps(payload), encoding="utf-8")


def make_rig(
    tmp_path: Path,
    base_url: str,
    *,
    session_label: str = CLIENT_NAME,
    revoke_exit: int = 0,
    extra_sessions: Sequence[tuple[str, str]] = (),
) -> Rig:
    sessions = json.loads(mcp_text("session_list.json"))
    sessions[1]["sessionId"] = NEW_SESSION
    sessions[1]["client"]["label"] = session_label
    for extra_id, extra_label in extra_sessions:
        extra = copy.deepcopy(sessions[1])
        extra["sessionId"] = extra_id
        extra["client"]["label"] = extra_label
        sessions.append(extra)
    cli = make_dispatch_stub(
        tmp_path / "bin",
        "t3",
        [
            Route("auth pairing create *", stdout=mcp_text("pairing_create.json")),
            Route("auth session list *", stdout=json.dumps(sessions)),
            Route(
                "auth session revoke *",
                stdout=f"Revoked session {OLD_SESSION}.\n" if revoke_exit == 0 else "",
                stderr="" if revoke_exit == 0 else "boom",
                exit_code=revoke_exit,
            ),
        ],
    )
    clock = Clock()
    tasks_dir = tmp_path / "tasks"
    tasks_dir.mkdir()
    client = T3Client(
        (str(cli.script),),
        env=stub_env(),
        timeout_seconds=5,
        server_url=base_url,
        token_file=tasks_dir / "t3_mcp_token.json",
        clock=clock,
        client_name=lambda: CLIENT_NAME,
    )
    return Rig(client, tasks_dir / "t3_mcp_token.json", cli, clock)


def paths(requests: list[RecordedRequest]) -> list[str]:
    return [request.path for request in requests]


def call_params(request: RecordedRequest) -> object:
    return json.loads(request.body)["params"]


def recorded_params(name: str) -> object:
    return json.loads(mcp_text(name))["params"]


def when(value: object) -> datetime:
    return datetime.fromisoformat(str(value))


def unused_url() -> str:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{probe.getsockname()[1]}"


def test_rename_thread_calls_t3_thread_update_with_the_recorded_arguments(tmp_path: Path) -> None:
    with serve([INIT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=20))

        rig.client.rename_thread(THREAD, TITLE)

    initialize, call = server.requests
    assert call_params(call) == recorded_params("rename_request.json")
    assert json.loads(initialize.body)["method"] == "initialize"
    assert call.headers["authorization"] == f"Bearer {OLD_TOKEN}"
    assert call.headers["mcp-session-id"] == MCP_SESSION
    assert "text/event-stream" in call.headers["accept"]


@pytest.mark.parametrize(
    ("action", "request_fixture", "reply_fixture"),
    [
        (Organize.SETTLE, "settle_request.json", "settle_response.json"),
        (Organize.MARK_UNREAD, "mark_unread_request.json", "mark_unread_response.json"),
        (Organize.ARCHIVE, "archive_request.json", "archive_response.json"),
    ],
)
def test_organize_thread_calls_t3_thread_organize_with_the_recorded_arguments(
    tmp_path: Path, action: Organize, request_fixture: str, reply_fixture: str
) -> None:
    with serve([INIT, Reply(body=mcp_text(reply_fixture))]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=20))

        rig.client.organize_thread(THREAD, action)

    assert call_params(server.requests[1]) == recorded_params(request_fixture)


def test_the_mcp_session_is_initialized_once_and_reused(tmp_path: Path) -> None:
    with serve([INIT, RENAME_OK, SETTLE_OK]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=20))

        rig.client.rename_thread(THREAD, TITLE)
        rig.client.organize_thread(THREAD, Organize.SETTLE)

    methods = [json.loads(request.body)["method"] for request in server.requests]
    assert methods == ["initialize", "tools/call", "tools/call"]


def test_a_stale_mcp_session_is_initialized_again_and_the_call_retried(tmp_path: Path) -> None:
    fresh = Reply(body=INIT.body, headers={"mcp-session-id": "mcp-session-2"})
    with serve([INIT, Reply(status=404, body=""), fresh, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=20))

        rig.client.rename_thread(THREAD, TITLE)

    assert len(server.requests) == 4
    assert server.requests[3].headers["mcp-session-id"] == "mcp-session-2"


def test_a_stored_valid_token_is_reused_without_registering(tmp_path: Path) -> None:
    with serve([INIT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=20))

        rig.client.rename_thread(THREAD, TITLE)

    assert paths(server.requests) == ["/mcp", "/mcp"]
    assert rig.cli.calls() == []


def test_a_token_inside_the_three_day_window_is_reminted_and_the_old_session_revoked(
    tmp_path: Path,
) -> None:
    with serve([*MINT, INIT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=2))

        rig.client.rename_thread(THREAD, TITLE)

    assert paths(server.requests) == [*MINT_PATHS, "/mcp", "/mcp"]
    assert server.requests[-1].headers["authorization"] == f"Bearer {NEW_TOKEN}"
    assert ["auth", "session", "revoke", OLD_SESSION] in rig.cli.calls()
    assert rig.stored()["access_token"] == NEW_TOKEN
    assert rig.stored()["session_id"] == NEW_SESSION


def test_an_expired_token_is_reminted(tmp_path: Path) -> None:
    with serve([*MINT, INIT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=-1))

        rig.client.rename_thread(THREAD, TITLE)

    assert paths(server.requests) == [*MINT_PATHS, "/mcp", "/mcp"]
    assert when(rig.stored()["expires_at"]) == NOW + timedelta(seconds=2592000)


def test_the_mint_registers_pairs_decides_and_exchanges_with_a_pkce_s256_challenge(
    tmp_path: Path,
) -> None:
    with serve([*MINT, INIT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url)

        rig.client.rename_thread(THREAD, TITLE)

    register, decision, token = server.requests[:3]
    form = parse_qs(token.body.decode())
    verifier = form["code_verifier"][0]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    sent = json.loads(decision.body)
    assert json.loads(register.body)["client_name"] == CLIENT_NAME
    assert sent["authorization"]["code_challenge"] == challenge.rstrip(b"=").decode()
    assert sent["authorization"]["code_challenge_method"] == "S256"
    assert sent["decision"] == {
        "_tag": "pairing-code",
        "access": "full-access",
        "code": "PAIRINGCODE1",
    }
    assert token.content_type == "application/x-www-form-urlencoded"
    assert form["code"] == ["auth-code-placeholder"]
    assert form["client_id"] == ["client-id-placeholder"]
    assert rig.cli.calls()[0] == ["auth", "pairing", "create", "--json", f"--label={CLIENT_NAME}"]


def test_each_mint_registers_a_unique_client_name(tmp_path: Path) -> None:
    with serve([*MINT, INIT, RENAME_OK, *MINT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url)
        client = T3Client(
            (str(rig.cli.script),),
            env=stub_env(),
            timeout_seconds=5,
            server_url=server.base_url,
            token_file=rig.token_file,
            clock=rig.clock,
        )

        client.rename_thread(THREAD, TITLE)
        rig.clock.now = NOW + timedelta(days=31)
        client.rename_thread(THREAD, TITLE)

    names = [
        json.loads(request.body)["client_name"]
        for request in server.requests
        if request.path == REGISTER_PATH
    ]
    assert len(names) == 2
    assert names[0] != names[1]
    assert all(name.startswith("code-factory-") for name in names)


def test_a_401_drops_the_token_mints_once_and_retries_the_call_once(tmp_path: Path) -> None:
    with serve([INIT, UNAUTHORIZED, *MINT, INIT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=20))

        rig.client.rename_thread(THREAD, TITLE)

    assert paths(server.requests) == ["/mcp", "/mcp", *MINT_PATHS, "/mcp", "/mcp"]
    assert server.requests[-1].headers["authorization"] == f"Bearer {NEW_TOKEN}"
    assert not any("revoke" in call for call in rig.cli.calls())


def test_a_second_401_is_an_error_naming_the_refused_token(tmp_path: Path) -> None:
    with serve([INIT, UNAUTHORIZED, *MINT, INIT, UNAUTHORIZED]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=20))

        with pytest.raises(AgentIDEError) as caught:
            rig.client.rename_thread(THREAD, TITLE)

    assert "T3 refused the MCP token" in str(caught.value)
    assert len(server.requests) == 7


def test_a_json_rpc_error_is_an_agent_ide_error_with_clipped_text(tmp_path: Path) -> None:
    with serve([INIT, Reply(body=mcp_text("invalid_action_error.json"))]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=20))

        with pytest.raises(AgentIDEError) as caught:
            rig.client.organize_thread(THREAD, Organize.SETTLE)

    assert not isinstance(caught.value, ThreadNotFound)
    assert "Invalid parameters" in caught.value.detail
    assert len(caught.value.detail) <= 200


def test_an_is_error_result_is_an_agent_ide_error(tmp_path: Path) -> None:
    failure = json.loads(mcp_text("archive_unknown_thread_error.json"))
    failure["result"]["content"][0]["text"] = '{"code":"internal","message":"disk on fire"}'
    with serve([INIT, Reply(body=json.dumps(failure))]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=20))

        with pytest.raises(AgentIDEError) as caught:
            rig.client.organize_thread(THREAD, Organize.ARCHIVE)

    assert not isinstance(caught.value, ThreadNotFound)
    assert "disk on fire" in caught.value.detail


def test_a_thread_not_found_failure_is_thread_not_found(tmp_path: Path) -> None:
    with serve([INIT, Reply(body=mcp_text("archive_unknown_thread_error.json"))]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=20))

        with pytest.raises(ThreadNotFound) as caught:
            rig.client.organize_thread(THREAD, Organize.ARCHIVE)

    assert caught.value.thread_id == THREAD


def test_a_reply_that_is_not_json_is_an_unexpected_output_shape(tmp_path: Path) -> None:
    with serve([INIT, Reply(body="<html>")]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=20))

        with pytest.raises(AgentIDEError) as caught:
            rig.client.rename_thread(THREAD, TITLE)

    assert "unexpected output shape" in str(caught.value)


def test_an_http_error_status_on_the_call_is_an_agent_ide_error(tmp_path: Path) -> None:
    with serve([INIT, Reply(status=500, body="")]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=20))

        with pytest.raises(AgentIDEError) as caught:
            rig.client.rename_thread(THREAD, TITLE)

    assert "HTTP 500" in str(caught.value)


def test_a_refused_connection_is_unavailable(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, unused_url())
    rig.store_token(expires_in=timedelta(days=20))

    with pytest.raises(AgentIDEUnavailable):
        rig.client.rename_thread(THREAD, TITLE)


def test_a_failed_mint_saves_the_failure_and_raises_metadata_unavailable(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    with serve([Reply(status=500, body="boom")]) as server:
        rig = make_rig(tmp_path, server.base_url)

        with pytest.raises(ThreadMetadataUnavailable):
            rig.client.rename_thread(THREAD, TITLE)

    stored = rig.stored()
    assert when(stored["mint_failed_at"]) == NOW
    assert when(stored["last_attempt_at"]) == NOW
    assert stored["mint_attempts"] == 1
    assert "500" in str(stored["last_error"])
    assert any(record.getMessage() == "t3 token mint failed" for record in caplog.records)


def test_a_second_call_within_an_hour_makes_no_request(tmp_path: Path) -> None:
    with serve([Reply(status=500, body="boom")]) as server:
        rig = make_rig(tmp_path, server.base_url)
        with pytest.raises(ThreadMetadataUnavailable):
            rig.client.rename_thread(THREAD, TITLE)
        rig.clock.now = NOW + timedelta(minutes=59)

        with pytest.raises(ThreadMetadataUnavailable):
            rig.client.rename_thread(THREAD, TITLE)

    assert len(server.requests) == 1


def test_a_call_after_an_hour_retries_the_mint_and_keeps_the_first_failure_time(
    tmp_path: Path,
) -> None:
    with serve([Reply(status=500, body="boom")]) as server:
        rig = make_rig(tmp_path, server.base_url)
        with pytest.raises(ThreadMetadataUnavailable):
            rig.client.rename_thread(THREAD, TITLE)
        rig.clock.now = NOW + timedelta(minutes=61)

        with pytest.raises(ThreadMetadataUnavailable):
            rig.client.rename_thread(THREAD, TITLE)

    stored = rig.stored()
    assert len(server.requests) == 2
    assert stored["mint_attempts"] == 2
    assert when(stored["mint_failed_at"]) == NOW
    assert when(stored["last_attempt_at"]) == NOW + timedelta(minutes=61)


def test_a_successful_mint_clears_the_failure_fields(tmp_path: Path) -> None:
    with serve([Reply(status=500, body="boom"), *MINT, INIT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url)
        with pytest.raises(ThreadMetadataUnavailable):
            rig.client.rename_thread(THREAD, TITLE)
        rig.clock.now = NOW + timedelta(hours=2)

        rig.client.rename_thread(THREAD, TITLE)

    stored = rig.stored()
    assert stored["mint_failed_at"] is None
    assert stored["last_error"] is None
    assert stored["mint_attempts"] == 0
    assert rig.client.metadata_failure() is None


def test_the_token_file_mode_is_owner_read_write_only(tmp_path: Path) -> None:
    with serve([*MINT, INIT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url)

        rig.client.rename_thread(THREAD, TITLE)

    assert stat.S_IMODE(rig.token_file.stat().st_mode) == 0o600


def test_a_failure_record_file_is_also_owner_only(tmp_path: Path) -> None:
    with serve([Reply(status=500, body="boom")]) as server:
        rig = make_rig(tmp_path, server.base_url)
        with pytest.raises(ThreadMetadataUnavailable):
            rig.client.rename_thread(THREAD, TITLE)

    assert stat.S_IMODE(rig.token_file.stat().st_mode) == 0o600


def test_the_token_never_appears_in_an_error_or_a_log_record(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    echo = {"jsonrpc": "2.0", "id": 2, "error": {"code": -32000, "message": f"bad {OLD_TOKEN}"}}
    with serve([INIT, Reply(body=json.dumps(echo))]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=20))

        with pytest.raises(AgentIDEError) as caught:
            rig.client.rename_thread(THREAD, TITLE)

    assert_secret_absent(OLD_TOKEN, texts=[str(caught.value)], records=caplog.records)


def test_a_mint_secret_never_appears_in_the_saved_failure_or_the_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    rejected = Reply(status=400, body="invalid code auth-code-placeholder")
    with serve([*MINT[:2], rejected]) as server:
        rig = make_rig(tmp_path, server.base_url)

        with pytest.raises(ThreadMetadataUnavailable) as caught:
            rig.client.rename_thread(THREAD, TITLE)

    assert_secret_absent(
        "auth-code-placeholder",
        texts=[str(caught.value)],
        records=caplog.records,
        root=rig.token_file.parent,
    )


def test_the_new_session_is_found_by_its_unique_label(tmp_path: Path) -> None:
    with serve([*MINT, INIT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url)

        rig.client.rename_thread(THREAD, TITLE)

    assert ["auth", "session", "list", "--json"] in rig.cli.calls()
    assert rig.stored()["session_id"] == NEW_SESSION


def test_a_session_that_is_not_found_by_label_is_stored_as_unknown(tmp_path: Path) -> None:
    with serve([*MINT, INIT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url, session_label="someone-else")

        rig.client.rename_thread(THREAD, TITLE)

    assert rig.stored()["session_id"] is None


def test_an_old_token_without_a_session_id_is_not_revoked_and_warns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    with serve([*MINT, INIT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=1), session_id=None)

        rig.client.rename_thread(THREAD, TITLE)

    assert not any("revoke" in call for call in rig.cli.calls())
    assert any(
        record.getMessage() == "t3 token old session not revoked" for record in caplog.records
    )


def test_an_old_token_without_a_session_id_is_looked_up_by_label_and_revoked(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    with serve([*MINT, INIT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url, extra_sessions=[(OLD_SESSION, OLD_CLIENT_NAME)])
        rig.store_token(expires_in=timedelta(days=1), session_id=None, client_name=OLD_CLIENT_NAME)

        rig.client.rename_thread(THREAD, TITLE)

    messages = [record.getMessage() for record in caplog.records]
    assert ["auth", "session", "revoke", OLD_SESSION] in rig.cli.calls()
    assert "t3 token old session found by label" in messages
    assert "t3 token old session not revoked" not in messages


def test_an_old_token_whose_session_is_still_not_found_is_not_revoked_and_warns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    with serve([*MINT, INIT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url)
        rig.store_token(expires_in=timedelta(days=1), session_id=None, client_name=OLD_CLIENT_NAME)

        rig.client.rename_thread(THREAD, TITLE)

    assert not any("revoke" in call for call in rig.cli.calls())
    assert any(
        record.getMessage() == "t3 token old session not revoked" for record in caplog.records
    )
    assert rig.stored()["access_token"] == NEW_TOKEN


def test_the_minted_client_name_is_stored(tmp_path: Path) -> None:
    with serve([*MINT, INIT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url)

        rig.client.rename_thread(THREAD, TITLE)

    assert rig.stored()["client_name"] == CLIENT_NAME


def test_a_failed_revoke_only_logs_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    with serve([*MINT, INIT, RENAME_OK]) as server:
        rig = make_rig(tmp_path, server.base_url, revoke_exit=1)
        rig.store_token(expires_in=timedelta(days=1))

        rig.client.rename_thread(THREAD, TITLE)

    assert any(
        record.getMessage() == "t3 token old session revoke failed" for record in caplog.records
    )
    assert rig.stored()["access_token"] == NEW_TOKEN


def test_metadata_failure_is_none_without_a_token_file(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, unused_url())

    assert rig.client.metadata_failure() is None


def test_metadata_failure_reports_the_stored_episode(tmp_path: Path) -> None:
    with serve([Reply(status=500, body="boom")]) as server:
        rig = make_rig(tmp_path, server.base_url)
        with pytest.raises(ThreadMetadataUnavailable):
            rig.client.rename_thread(THREAD, TITLE)

    failure = rig.client.metadata_failure()
    assert isinstance(failure, MetadataFailure)
    assert failure.failed_at == NOW
    assert failure.attempts == 1
    assert "500" in failure.last_error


def test_an_unreadable_token_file_has_no_metadata_failure_and_warns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    rig = make_rig(tmp_path, unused_url())
    rig.token_file.write_text("not json", encoding="utf-8")

    assert rig.client.metadata_failure() is None
    assert any(record.levelno == logging.WARNING for record in caplog.records)


def test_a_client_without_a_token_file_raises_metadata_unavailable(tmp_path: Path) -> None:
    cli = make_dispatch_stub(tmp_path / "bin", "t3", [])
    client = T3Client((str(cli.script),), env=stub_env(), timeout_seconds=5)

    with pytest.raises(ThreadMetadataUnavailable):
        client.rename_thread(THREAD, TITLE)

    assert client.metadata_failure() is None
