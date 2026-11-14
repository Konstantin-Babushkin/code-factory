import http.client
import json
import logging
import socket
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from http_stub import Reply, serve, serve_raw
from redaction import assert_secret_absent

from code_factory.clients.telegram import TelegramClient, to_telegram_html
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


@contextmanager
def full_backlog_url() -> Iterator[str]:
    # Linux drops new SYNs once the accept queue is full, so the next connect times out.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(0)
        port = listener.getsockname()[1]
        with socket.create_connection(("127.0.0.1", port)):
            yield f"http://127.0.0.1:{port}"


def test_send_posts_chat_id_and_html_text_to_the_bot_api(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)

    with serve([Reply()]) as server:
        client_at(server.base_url).send("task T-0001 waiting")

    assert len(server.requests) == 1
    request = server.requests[0]
    assert request.path == f"/bot{TOKEN}/sendMessage"
    assert request.content_type == "application/json"
    assert json.loads(request.body) == {
        "chat_id": DESTINATION,
        "text": "<b>task T-0001 waiting</b>",
        "parse_mode": "HTML",
    }
    sent = [r for r in caplog.records if r.getMessage() == "telegram message sent"]
    assert len(sent) == 1
    assert vars(sent[0])["http_status"] == 200
    assert_secret_absent("task T-0001 waiting", records=caplog.records)
    assert_secret_absent(TOKEN, records=caplog.records)


def test_the_first_line_is_bold_and_the_rest_is_plain() -> None:
    assert to_telegram_html("T-1 title\nplan waiting: approve or reject") == (
        "<b>T-1 title</b>\nplan waiting: approve or reject"
    )


def test_file_names_go_into_code_spans_so_telegram_does_not_link_them() -> None:
    text = to_telegram_html("T-1 title\nplan blocked: edit docs/guides/dogfood.md and spec.md")

    assert text.endswith("edit <code>docs/guides/dogfood.md</code> and <code>spec.md</code>")


def test_a_subject_with_a_file_name_is_not_wrapped_in_bold() -> None:
    assert to_telegram_html("T-1 fix spec.md\nx") == "T-1 fix <code>spec.md</code>\nx"


def test_urls_stay_tappable() -> None:
    text = to_telegram_html("T-1 title\nhuman_review waiting: https://github.com/o/r/pull/7")

    assert text.endswith("waiting: https://github.com/o/r/pull/7")


def test_markup_characters_are_escaped() -> None:
    assert to_telegram_html("a <b> & c\nx < y") == "<b>a &lt;b&gt; &amp; c</b>\nx &lt; y"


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


def failure_record(caplog: pytest.LogCaptureFixture) -> logging.LogRecord:
    (record,) = [r for r in caplog.records if r.getMessage() == "telegram send failed"]
    return record


def assert_no_leak(error: NotifierError, caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    assert_secret_absent(
        TOKEN,
        texts=[str(error), repr(error)],
        records=caplog.records,
        root=tmp_path / "store",
    )
    assert error.__cause__ is None
    assert error.__context__ is None


def test_from_environ_builds_a_client_from_the_token_variable() -> None:
    client = TelegramClient.from_environ({"TELEGRAM_BOT_TOKEN": "t"}, destination="d")

    notifier: Notifier = client

    assert notifier is client


@pytest.mark.parametrize("environ", [{}, {"TELEGRAM_BOT_TOKEN": ""}, {"TELEGRAM_BOT_TOKEN": " \n"}])
def test_from_environ_names_the_missing_variable_without_a_value(environ: dict[str, str]) -> None:
    with pytest.raises(NotifierError, match="TELEGRAM_BOT_TOKEN is not set"):
        TelegramClient.from_environ(environ, destination="d")


def test_telegram_client_is_a_notifier() -> None:
    notifier: Notifier = client_at("http://127.0.0.1:1")

    assert notifier is not None


def test_from_environ_strips_whitespace_around_the_token() -> None:
    environ = {"TELEGRAM_BOT_TOKEN": f" {TOKEN}\n"}

    with serve([Reply()]) as server:
        TelegramClient.from_environ(
            environ, destination=DESTINATION, base_url=server.base_url
        ).send("x")

    assert [request.path for request in server.requests] == [f"/bot{TOKEN}/sendMessage"]


@pytest.mark.parametrize(
    "token",
    [
        "123456:SECRET-TG-0002\n",
        "123456:SECRET TG 0003",
        "123456:SECRET-TG\x000004",
        "123456:SECRET-TG\n0005",
    ],
    ids=["trailing-newline", "space", "nul", "embedded-newline"],
)
def test_send_with_a_malformed_token_is_a_notifier_error_without_the_token(
    caplog: pytest.LogCaptureFixture, token: str
) -> None:
    caplog.set_level(logging.INFO)
    client = TelegramClient(
        token=token, destination=DESTINATION, timeout_seconds=2, base_url=closed_port_url()
    )

    with pytest.raises(NotifierError) as raised:
        client.send("x")

    assert "InvalidURL" in str(raised.value)
    assert_secret_absent(
        "SECRET", texts=[str(raised.value), repr(raised.value)], records=caplog.records
    )
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


def test_send_to_a_bad_base_url_is_a_notifier_error_without_the_token(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)

    with pytest.raises(NotifierError) as raised:
        client_at("notaurl").send("x")

    assert "ValueError" in str(raised.value)
    assert_no_leak(raised.value, caplog, tmp_path)


def test_send_reports_a_truncated_body_without_the_token(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    reply = b'HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{"ok"'

    with serve_raw(reply) as url, pytest.raises(NotifierError) as raised:
        client_at(url).send("x")

    assert "IncompleteRead" in str(raised.value)
    assert vars(failure_record(caplog))["error_type"] == "IncompleteRead"
    assert_no_leak(raised.value, caplog, tmp_path)


def test_send_reports_a_connection_reset_mid_body_without_the_token(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(logging.INFO)
    reply = b'HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{"ok"'
    headers_read = threading.Event()
    original_begin = http.client.HTTPResponse.begin

    def begin(response: http.client.HTTPResponse) -> None:
        original_begin(response)
        headers_read.set()

    # reset only once headers are parsed, so it lands mid-body instead of in urlopen
    monkeypatch.setattr(http.client.HTTPResponse, "begin", begin)

    with serve_raw(reply, reset_after=headers_read) as url, pytest.raises(NotifierError) as raised:
        client_at(url).send("x")

    assert str(raised.value).startswith("notification failed: telegram request failed:")
    assert vars(failure_record(caplog))["error_type"] == "ConnectionResetError"
    assert_no_leak(raised.value, caplog, tmp_path)


def test_http_error_with_a_truncated_body_is_a_notifier_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    reply = b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 100\r\n\r\n<html"

    with serve_raw(reply) as url, pytest.raises(NotifierError) as raised:
        client_at(url).send("x")

    assert "HTTP 502" in str(raised.value)
    assert "no description" in str(raised.value)
    assert_no_leak(raised.value, caplog, tmp_path)


@pytest.mark.skipif(sys.platform != "linux", reason="needs Linux SYN drop on a full backlog")
def test_send_reports_a_connect_timeout(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)

    with full_backlog_url() as url, pytest.raises(NotifierError) as raised:
        client_at(url, timeout_seconds=0.3).send("x")

    assert "timed out" in str(raised.value)
    assert_no_leak(raised.value, caplog, tmp_path)
