import hashlib

import pytest
from cf.add import AddArgs, parse_add_args, start_key, start_payload
from cf.errors import CliError, UsageError
from cf.jsonvalue import Json, ShapeError


def test_add_needs_a_repo_and_a_title() -> None:
    with pytest.raises(UsageError):
        parse_add_args(["radar"])


def test_add_reads_the_brief_id_and_json_overrides() -> None:
    args = parse_add_args(
        ["radar", "Title", "--brief", "-", "--id", "T-0200", "--set", 'a={"b":1}', "--set", "n=2"]
    )
    assert args == AddArgs("radar", "Title", "-", "T-0200", (("a", {"b": 1}), ("n", 2)))


def test_add_without_flags_has_no_brief() -> None:
    assert parse_add_args(["radar", "Title"]) == AddArgs("radar", "Title")


def test_an_unknown_flag_is_named_in_the_error() -> None:
    with pytest.raises(CliError, match="unknown flag --nope"):
        parse_add_args(["radar", "Title", "--nope"])


@pytest.mark.parametrize("flag", ["--brief", "--id", "--set"])
def test_a_flag_without_its_value_is_a_usage_error(flag: str) -> None:
    with pytest.raises(UsageError):
        parse_add_args(["radar", "Title", flag])


def test_an_override_that_is_not_json_is_a_shape_error() -> None:
    with pytest.raises(ShapeError):
        parse_add_args(["radar", "Title", "--set", "a=not json"])


def test_the_payload_drops_the_debt_config_applies_overrides_and_adds_the_id() -> None:
    config: dict[str, Json] = {"debt": {"x": 1}, "keep": True, "a": 0}
    args = parse_add_args(["radar", "T", "--brief", "f", "--id", "T-1", "--set", "a=5"])
    assert start_payload(args, "brief text", config) == {
        "repo": "radar",
        "title": "T",
        "brief": "brief text",
        "config": {"keep": True, "a": 5},
        "id": "T-1",
    }
    assert "debt" in config


def test_the_payload_has_no_id_unless_given() -> None:
    payload = start_payload(AddArgs("r", "t"), "b", {})
    assert payload == {"repo": "r", "title": "t", "brief": "b", "config": {}}


def test_the_start_key_is_stable_per_repo_title_and_brief() -> None:
    digest = hashlib.sha256(b"radar\nTitle\nbrief").hexdigest()[:12]
    assert start_key("radar", "Title", "brief") == f"cf/radar/{digest}/"
    assert start_key("radar", "Title", "brief2") != start_key("radar", "Title", "brief")
    assert start_key("radar", "Title2", "brief") != start_key("radar", "Title", "brief")


def test_an_override_value_may_contain_an_equals_sign() -> None:
    args = parse_add_args(["radar", "T", "--set", 'url="a=b"'])
    assert args.overrides == (("url", "a=b"),)


@pytest.mark.parametrize("value", ["x", "=1", ""])
def test_an_override_without_a_key_or_equals_sign_needs_key_json(value: str) -> None:
    with pytest.raises(CliError, match="--set needs key=json"):
        parse_add_args(["radar", "Title", "--set", value])


def test_the_debt_config_cannot_be_overridden() -> None:
    with pytest.raises(CliError, match="--set cannot override debt"):
        parse_add_args(["radar", "Title", "--set", "debt={}"])
