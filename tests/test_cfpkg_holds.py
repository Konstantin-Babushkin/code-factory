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
from cf.jsonvalue import Json, ShapeError
from cf.model import StoreEntry
from cf.pause import format_pause_line, pause_until, pause_value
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
    assert format_hold_line(hold) == "  radar  since s  live test failed  pr=https://x/7"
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


PAUSE_NOW = datetime(2026, 11, 28, 17, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("until", "expected"),
    [
        ("2026-11-28T17:30:00+00:00", "paused until 2026-11-28T17:30:00+00:00  deploy"),
        ("2026-11-28T12:15:57+00:00", "pause expired 2026-11-28T12:15:57+00:00  deploy"),
        ("2026-11-28T17:00:00+00:00", "pause expired 2026-11-28T17:00:00+00:00  deploy"),
        ("2026-11-28T18:00:00+01:00", "pause expired 2026-11-28T18:00:00+01:00  deploy"),
        ("2026-11-28T17:30:00Z", "paused until 2026-11-28T17:30:00Z  deploy"),
    ],
)
def test_a_pause_is_live_only_while_until_is_in_the_future(until: str, expected: str) -> None:
    entries = [StoreEntry("cf/pause", {"until": until, "reason": "deploy"})]

    assert format_pause_line(entries, PAUSE_NOW) == expected


def test_no_pause_key_is_not_paused() -> None:
    entries = [StoreEntry("cf/pause-x", {"until": "x", "reason": "no"})]

    assert format_pause_line(entries, PAUSE_NOW) == "not paused"


@pytest.mark.parametrize(
    "value",
    [{"reason": "deploy"}, {"until": "soon", "reason": "deploy"}, {"until": "2026-11-28T17:30:00"}],
)
def test_a_pause_without_a_usable_until_is_a_shape_error(value: Json) -> None:
    with pytest.raises(ShapeError):
        format_pause_line([StoreEntry("cf/pause", value)], PAUSE_NOW)


@pytest.mark.parametrize(
    ("pr", "revert_pr", "suffix"),
    [
        (None, None, ""),
        ("https://x/7", None, "  pr=https://x/7"),
        (None, "https://x/8", "  revert=https://x/8"),
        ("https://x/7", "https://x/8", "  pr=https://x/7  revert=https://x/8"),
    ],
)
def test_a_hold_line_prints_pr_and_revert_only_when_set(
    pr: str | None, revert_pr: str | None, suffix: str
) -> None:
    hold = Hold("radar", "s", "why", pr, revert_pr)
    assert format_hold_line(hold) == f"  radar  since s  why{suffix}"
