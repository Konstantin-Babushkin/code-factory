import json
from pathlib import Path
from urllib.parse import parse_qs

import pytest
from pydantic import BaseModel, TypeAdapter

from code_factory.clients.t3 import (
    ORGANIZE_TOOL,
    RENAME_TOOL,
    _DecisionReply,
    _PairingOutput,
    _RegisterReply,
    _RpcReply,
    _SessionItem,
    _TokenReply,
    decision_body,
    initialize_body,
    organize_body,
    register_body,
    rename_body,
    token_form,
)
from code_factory.models import Organize

MCP_FIXTURES = Path(__file__).parent / "fixtures" / "t3" / "mcp"
THREAD = "mcp:00000000-0000-4000-8000-000000000001"


def recorded(name: str) -> str:
    return (MCP_FIXTURES / name).read_text(encoding="utf-8")


def key_tree(value: object) -> object:
    if isinstance(value, dict):
        return {key: key_tree(inner) for key, inner in value.items()}
    if isinstance(value, list):
        return [key_tree(inner) for inner in value]
    return None


@pytest.mark.parametrize(
    ("fixture", "model"),
    [
        ("register_response.json", _RegisterReply),
        ("pairing_create.json", _PairingOutput),
        ("decision_response.json", _DecisionReply),
        ("token_response.json", _TokenReply),
        ("initialize_response.json", _RpcReply),
        ("rename_response.json", _RpcReply),
        ("settle_response.json", _RpcReply),
        ("mark_unread_response.json", _RpcReply),
        ("archive_response.json", _RpcReply),
        ("archive_unknown_thread_error.json", _RpcReply),
        ("invalid_action_error.json", _RpcReply),
        ("missing_session_error.json", _RpcReply),
    ],
)
def test_a_recorded_payload_parses_with_the_client_model(
    fixture: str, model: type[BaseModel]
) -> None:
    model.model_validate_json(recorded(fixture))


def test_the_recorded_session_list_parses_with_the_client_model() -> None:
    sessions = TypeAdapter(list[_SessionItem]).validate_json(recorded("session_list.json"))

    assert [session.client.label for session in sessions] == ["desktop-ui", "cf-record-t0009"]


def test_the_recorded_results_carry_the_flags_the_client_branches_on() -> None:
    renamed = _RpcReply.model_validate_json(recorded("rename_response.json"))
    missing = _RpcReply.model_validate_json(recorded("archive_unknown_thread_error.json"))
    invalid = _RpcReply.model_validate_json(recorded("invalid_action_error.json"))

    assert renamed.result is not None
    assert renamed.result.is_error is False
    assert missing.result is not None
    assert missing.result.is_error is True
    assert "was not found" in missing.result.content[0].text
    assert invalid.error is not None
    assert "Invalid parameters" in invalid.error.message


def test_the_pairing_output_exposes_the_code() -> None:
    assert _PairingOutput.model_validate_json(recorded("pairing_create.json")).credential == (
        "PAIRINGCODE1"
    )


def test_the_decision_reply_carries_the_authorization_code_in_the_redirect() -> None:
    reply = _DecisionReply.model_validate_json(recorded("decision_response.json"))

    assert "code=auth-code-placeholder" in reply.redirect_to


def test_the_register_body_has_the_recorded_keys() -> None:
    assert key_tree(register_body("n")) == key_tree(json.loads(recorded("register_request.json")))


def test_the_decision_body_has_the_recorded_keys() -> None:
    body = decision_body(client_id="c", challenge="h", state="s", resource="r", pairing_code="p")

    assert key_tree(body) == key_tree(json.loads(recorded("decision_request.json")))


def test_the_token_form_has_the_recorded_keys() -> None:
    form = token_form(code="c", client_id="i", verifier="v", resource="r")

    assert set(form) == set(parse_qs(recorded("token_request.txt")))


def test_the_initialize_body_has_the_recorded_keys() -> None:
    assert key_tree(initialize_body(1)) == key_tree(json.loads(recorded("initialize_request.json")))


def test_the_rename_body_has_the_recorded_keys_and_arguments() -> None:
    sent = json.loads(json.dumps(rename_body(10, THREAD, "t")))

    assert key_tree(sent) == key_tree(json.loads(recorded("rename_request.json")))
    assert sent["params"] == {
        "name": RENAME_TOOL,
        "arguments": {"action": "rename", "threadId": THREAD, "title": "t"},
    }


@pytest.mark.parametrize(
    ("action", "fixture"),
    [
        (Organize.SETTLE, "settle_request.json"),
        (Organize.MARK_UNREAD, "mark_unread_request.json"),
        (Organize.ARCHIVE, "archive_request.json"),
    ],
)
def test_the_organize_body_has_the_recorded_keys_and_arguments(
    action: Organize, fixture: str
) -> None:
    sent = json.loads(json.dumps(organize_body(12, THREAD, action)))
    recorded_body = json.loads(recorded(fixture))

    assert key_tree(sent) == key_tree(recorded_body)
    assert sent["params"] == {
        "name": ORGANIZE_TOOL,
        "arguments": {"action": action.value, "threadId": THREAD},
    }
    assert sent["params"]["arguments"] == recorded_body["params"]["arguments"]
