import json
import logging
from pathlib import Path

import pytest
from redaction import assert_secret_absent
from stubs import Stub, make_stub, stub_env

from code_factory.clients.github import GitHubClient
from code_factory.models import PrState
from code_factory.ports import CodeHostError

GH_FIXTURES = Path(__file__).parent / "fixtures" / "gh"
CLI_PR_URL = "https://github.com/cli/cli/pull/1"


def fixture_text(name: str) -> str:
    return (GH_FIXTURES / name).read_text(encoding="utf-8")


def client_with(stub: Stub, checkout: Path, secrets: tuple[str, ...] = ()) -> GitHubClient:
    return GitHubClient(
        (str(stub.script),),
        checkout=checkout,
        env=stub_env(),
        timeout_seconds=5,
        secrets=secrets,
    )


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    path = tmp_path / "checkout"
    path.mkdir()
    return path


@pytest.mark.parametrize(
    ("fixture", "expected"),
    [
        ("pr_view_open_draft.json", PrState.OPEN),
        ("pr_view_changes_requested.json", PrState.CHANGES_REQUESTED),
        ("pr_view_closed.json", PrState.CLOSED),
        ("pr_view_merged.json", PrState.MERGED),
    ],
)
def test_pr_state_maps_recorded_gh_views(
    tmp_path: Path, checkout: Path, fixture: str, expected: PrState
) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=fixture_text(fixture))

    assert client_with(stub, checkout).pr_state(CLI_PR_URL) == expected


def test_pr_state_asks_gh_for_state_and_review_decision_from_the_checkout(
    tmp_path: Path, checkout: Path
) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=fixture_text("pr_view_open_draft.json"))

    client_with(stub, checkout).pr_state(CLI_PR_URL)

    assert stub.argv() == ["pr", "view", CLI_PR_URL, "--json=state,reviewDecision"]
    assert stub.cwd() == checkout.resolve()


@pytest.mark.parametrize(
    ("state", "review_decision", "expected"),
    [
        ("MERGED", "CHANGES_REQUESTED", PrState.MERGED),
        ("CLOSED", "CHANGES_REQUESTED", PrState.CLOSED),
        ("OPEN", "", PrState.OPEN),
        ("OPEN", "APPROVED", PrState.OPEN),
        ("OPEN", "REVIEW_REQUIRED", PrState.OPEN),
        ("OPEN", None, PrState.OPEN),
        ("OPEN", "CHANGES_REQUESTED", PrState.CHANGES_REQUESTED),
    ],
)
def test_pr_state_checks_state_before_review_decision(
    tmp_path: Path,
    checkout: Path,
    state: str,
    review_decision: str | None,
    expected: PrState,
) -> None:
    reply = json.dumps({"state": state, "reviewDecision": review_decision})
    stub = make_stub(tmp_path / "bin", "gh", stdout=reply)

    assert client_with(stub, checkout).pr_state(CLI_PR_URL) == expected


def test_pr_state_rejects_an_unknown_state(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout='{"state": "DRAFT", "reviewDecision": ""}')

    with pytest.raises(CodeHostError, match="unknown pull request state DRAFT"):
        client_with(stub, checkout).pr_state(CLI_PR_URL)


def test_pr_state_rejects_an_unexpected_output_shape(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout="<html>")

    with pytest.raises(CodeHostError, match="unexpected output shape"):
        client_with(stub, checkout).pr_state(CLI_PR_URL)


@pytest.mark.parametrize(
    "bad_url",
    ["not-a-url", "https://x-access-token:abc@github.com/o/r/pull/1", "--web"],
)
def test_pr_state_rejects_a_bad_url_before_calling_gh(
    tmp_path: Path, checkout: Path, bad_url: str
) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=fixture_text("pr_view_open_draft.json"))

    with pytest.raises(CodeHostError, match="not a pull request URL"):
        client_with(stub, checkout).pr_state(bad_url)

    assert not stub.script.with_name("gh.argv").exists()


def test_pr_state_surfaces_a_missing_pull_request(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(
        tmp_path / "bin",
        "gh",
        stderr=fixture_text("err_pr_not_found.txt"),
        exit_code=1,
    )

    with pytest.raises(CodeHostError, match="Could not resolve to a PullRequest"):
        client_with(stub, checkout).pr_state(CLI_PR_URL)


def test_pr_state_reports_a_missing_gh_program(tmp_path: Path, checkout: Path) -> None:
    client = GitHubClient(
        (str(tmp_path / "no-such-gh"),), checkout=checkout, env=stub_env(), timeout_seconds=5
    )

    with pytest.raises(CodeHostError, match="cannot start"):
        client.pr_state(CLI_PR_URL)


def test_pr_state_error_never_holds_the_gh_token(
    tmp_path: Path, checkout: Path, caplog: pytest.LogCaptureFixture
) -> None:
    stub = make_stub(
        tmp_path / "bin", "gh", stderr="HTTP 401: bad credentials SECRET-GH-0002", exit_code=1
    )
    caplog.set_level(logging.INFO)

    with pytest.raises(CodeHostError) as raised:
        client_with(stub, checkout, secrets=("SECRET-GH-0002",)).pr_state(CLI_PR_URL)

    assert "***" in str(raised.value)
    assert_secret_absent(
        "SECRET-GH-0002",
        texts=[str(raised.value)],
        records=caplog.records,
        root=tmp_path / "store",
    )
