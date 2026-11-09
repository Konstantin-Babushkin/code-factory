import logging
import os
import uuid

import pytest
from redaction import assert_secret_absent

from code_factory.clients.telegram import TELEGRAM_API, TOKEN_ENV, TelegramClient
from code_factory.ports import NotifierError

pytestmark = pytest.mark.smoke

CHAT_ID_ENV = "CF_SMOKE_TELEGRAM_CHAT_ID"
FAKE_TOKEN = "000000:cf-smoke-invalid-token"
TOKEN_URL_PATH = "/bot"


def smoke_chat_id() -> str:
    chat_id = os.environ.get(CHAT_ID_ENV, "")
    if not chat_id or not os.environ.get(TOKEN_ENV):
        pytest.skip(f"{TOKEN_ENV} and {CHAT_ID_ENV} not set")
    return chat_id


def test_telegram_send_reaches_the_test_chat() -> None:
    client = TelegramClient.from_environ(os.environ, destination=smoke_chat_id())

    client.send(f"cf-smoke {uuid.uuid4().hex[:8]}: Phase 2 Telegram client smoke")

    print("SMOKE PROBE telegram_send ok")


def test_telegram_bad_token_error_hides_the_token(caplog: pytest.LogCaptureFixture) -> None:
    client = TelegramClient(
        token=FAKE_TOKEN,
        destination=smoke_chat_id(),
        timeout_seconds=10,
        base_url=TELEGRAM_API,
    )
    caplog.set_level(logging.DEBUG)

    with pytest.raises(NotifierError) as caught:
        client.send("x")

    text = str(caught.value)
    assert_secret_absent(FAKE_TOKEN, texts=[text], records=caplog.records)
    assert TOKEN_URL_PATH not in text
    assert all(TOKEN_URL_PATH not in str(vars(record)) for record in caplog.records)
    print(f"SMOKE PROBE telegram_bad_token error_text={text}")
