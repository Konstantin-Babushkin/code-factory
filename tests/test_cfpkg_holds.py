from datetime import UTC, datetime

import pytest
from cf.holds import (
    Hold,
    format_hold_line,
    hold_banner,
    hold_key,
    hold_value,
    parse_holds,
)
from cf.jsonvalue import ShapeError
from cf.model import StoreEntry
from cf.pause import pause_until, pause_value
from cf.repos import is_valid_repo_name, repo_name_from_url


def test_a_hold_is_stored_under_the_repo_with_a_millisecond_utc_timestamp() -> None:
    now = datetime(2026, 11, 26, 10, 0, 1, 234567, tzinfo=UTC)
    assert hold_key("radar") == "cf/hold/radar"
    assert hold_value(now, "live test failed") == {
        "since": "2026-11-26T10:00:01.234Z",
        "reason": "live test failed",
        "pr": None,
        "revertPr": None,
        "runId": None,
    }


def test_holds_are_read_back_from_store_entries() -> None:
    entries = [
        StoreEntry(
            "cf/hold/radar",
            {"since": "s", "reason": "r", "pr": "https://x/7", "revertPr": "https://x/8"},
        ),
        StoreEntry("cf/hold/other", {"since": "t", "reason": "q", "pr": None}),
    ]
    assert parse_holds(entries) == [
        Hold("radar", "s", "r", "https://x/7", "https://x/8"),
        Hold("other", "t", "q", None, None),
    ]


def test_a_hold_that_is_not_an_object_is_a_shape_error() -> None:
    with pytest.raises(ShapeError, match="cf/hold/radar"):
        parse_holds([StoreEntry("cf/hold/radar", "off")])


def test_a_hold_line_and_banner() -> None:
    hold = Hold("radar", "s", "live test failed", "https://x/7", None)
    assert (
        format_hold_line(hold) == "  radar  since s  live test failed  pr=https://x/7  revert=None"
    )
    assert hold_banner("radar", "why") == "radar on hold: why"


def test_a_pause_ends_after_the_given_minutes_and_has_a_default_reason() -> None:
    now = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    until = pause_until(now, 90)
    assert until == "2026-11-26T11:30:00+00:00"
    assert pause_value(until, []) == {"until": until, "reason": "manual"}
    assert pause_value(until, ["deploy", "window"]) == {"until": until, "reason": "deploy window"}


@pytest.mark.parametrize(
    ("name", "is_valid"),
    [
        ("radar", True),
        ("a.b_c-d", True),
        ("A1", True),
        ("", False),
        ("a b", False),
        ("../x", False),
        ("a/b", False),
        ("a\n", False),
    ],
)
def test_a_repo_name_is_letters_digits_dot_underscore_dash(name: str, is_valid: bool) -> None:
    assert is_valid_repo_name(name) is is_valid


@pytest.mark.parametrize(
    ("url", "name"),
    [
        ("https://github.com/org/foo.git", "foo"),
        ("https://github.com/org/foo", "foo"),
        ("https://github.com/org/foo/", "foo"),
        ("git@github.com:org/bar.git", "bar"),
        ("git@github.com:bar", "bar"),
        ("/local/path/baz.git/", "baz"),
        ("foo.git.git", "foo.git"),
        ("https://x/fooX/", "fooX"),
    ],
)
def test_the_repo_name_is_the_last_url_segment_without_dot_git(url: str, name: str) -> None:
    assert repo_name_from_url(url) == name
