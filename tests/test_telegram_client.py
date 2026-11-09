import json
import logging
import socket
from pathlib import Path

import pytest
from http_stub import Reply, serve
from redaction import assert_secret_absent

from code_factory.clients.telegram import TelegramClient
from code_factory.ports import Notifier, NotifierError

TOKEN = "123456:SECRET-TG-0001"
DESTINATION = "-1001234"
PROXY_VARIABLES = (
    "http_proxy",
    "HTTP_PROXY",
    "https_proxy",
    "HTTPS_PROXY",
    "all_proxy",
    "ALL_PROXY",
)


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in PROXY_VARIABLES:
        monkeypatch.delenv(name, raising=False)


def client_at(base_url: str, timeout_seconds: float = 2) -> TelegramClient:
    return TelegramClient(
        token=TOKEN,
        destination=DESTINATION,
        timeout_seconds=timeout_seconds,
        base_url=base_url,
    )


def closed_port_url() -> str:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return f"http://127.0.0.1:{port}"


def test_send_posts_chat_id_and_text_to_the_bot_api(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)

    with serve([Reply()]) as server:
        client_at(server.base_url).send("task T-0001 waiting")

    assert len(server.requests) == 1
    request = server.requests[0]
    assert request.path == f"/bot{TOKEN}/sendMessage"
    assert request.content_type == "application/json"
    assert json.loads(request.body) == {"chat_id": DESTINATION, "text": "task T-0001 waiting"}
    sent = [r for r in caplog.records if r.getMessage() == "telegram message sent"]
    assert len(sent) == 1
    assert vars(sent[0])["http_status"] == 200
    assert_secret_absent("task T-0001 waiting", records=caplog.records)
    assert_secret_absent(TOKEN, records=caplog.records)


FAILURE_REPLIES = {
    "unauthorized": (
        Reply(
            status=401,
            body=f'{{"ok": false, "error_code": 401, "description": "Unauthorized {TOKEN}"}}',
        ),
        "HTTP 401",
    ),
    "rejected": (
        Reply(status=200, body='{"ok": false, "description": "Bad Request: chat not found"}'),
        "chat not found",
    ),
    "not_json": (Reply(status=200, body="not json"), "unexpected reply"),
    "http_error_without_json": (Reply(status=502, body="<html>bad gateway</html>"), "HTTP 502"),
}


@pytest.mark.parametrize("case", list(FAILURE_REPLIES))
def test_send_failure_is_a_notifier_error_without_url_or_token(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, case: str
) -> None:
    reply, expected_text = FAILURE_REPLIES[case]
    caplog.set_level(logging.INFO)

    with serve([reply]) as server, pytest.raises(NotifierError) as raised:
        client_at(server.base_url).send("alert text")

    assert expected_text in str(raised.value)
    assert_no_leak(raised.value, caplog, tmp_path)


def test_send_reports_a_closed_port_as_unreachable(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)

    with pytest.raises(NotifierError) as raised:
        client_at(closed_port_url()).send("alert text")

    assert "unreachable" in str(raised.value)
    assert_no_leak(raised.value, caplog, tmp_path)


def test_send_reports_a_timeout(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)

    with serve([Reply(delay_seconds=1.0)]) as server, pytest.raises(NotifierError) as raised:
        client_at(server.base_url, timeout_seconds=0.2).send("alert text")

    assert "timed out" in str(raised.value)
    assert_no_leak(raised.value, caplog, tmp_path)


def test_send_failure_is_logged_without_the_alert_text(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)

    with serve([Reply(status=401, body="{}")]) as server, pytest.raises(NotifierError):
        client_at(server.base_url).send("ALERT-MARKER-0001")

    failed = [r for r in caplog.records if r.getMessage() == "telegram send failed"]
    assert len(failed) == 1
    assert vars(failed[0])["http_status"] == 401
    assert_secret_absent("ALERT-MARKER-0001", records=caplog.records)


def assert_no_leak(error: NotifierError, caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    assert_secret_absent(
        TOKEN,
        texts=[str(error), repr(error)],
        records=caplog.records,
        root=tmp_path / "store",
    )
    assert error.__cause__ is None
    assert error.__suppress_context__ is True


def test_from_environ_builds_a_client_from_the_token_variable() -> None:
    client = TelegramClient.from_environ({"TELEGRAM_BOT_TOKEN": "t"}, destination="d")

    notifier: Notifier = client

    assert notifier is client


@pytest.mark.parametrize("environ", [{}, {"TELEGRAM_BOT_TOKEN": ""}])
def test_from_environ_names_the_missing_variable_without_a_value(environ: dict[str, str]) -> None:
    with pytest.raises(NotifierError, match="TELEGRAM_BOT_TOKEN is not set"):
        TelegramClient.from_environ(environ, destination="d")


def test_telegram_client_is_a_notifier() -> None:
    notifier: Notifier = client_at("http://127.0.0.1:1")

    assert notifier is not None
