import json
import logging
import os
from collections.abc import Callable
from pathlib import Path

import pytest
from redaction import assert_secret_absent
from stubs import DispatchStub, Route, Stub, make_dispatch_stub, make_stub, stub_env, write_script

from code_factory.clients.github import GitHubClient
from code_factory.models import CheckState, PrCheck, PrRef, PrState
from code_factory.ports import CodeHost, CodeHostError, PrAlreadyExists

GH_FIXTURES = Path(__file__).parent / "fixtures" / "gh"
CLI_PR_URL = "https://github.com/cli/cli/pull/1"


def fixture_text(name: str) -> str:
    return (GH_FIXTURES / name).read_text(encoding="utf-8")


def client_with(
    stub: Stub | DispatchStub, checkout: Path, secrets: tuple[str, ...] = ()
) -> GitHubClient:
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


def test_update_pr_body_edits_the_pr_with_the_body_on_stdin(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh")

    client_with(stub, checkout).update_pr_body(CLI_PR_URL, "body text\nline 2\n")

    assert stub.argv() == ["pr", "edit", CLI_PR_URL, "--body-file=-"]
    assert stub.stdin() == "body text\nline 2\n"
    assert stub.cwd() == checkout


@pytest.mark.parametrize(
    "bad_url",
    ["not-a-url", "https://x-access-token:abc@github.com/o/r/pull/1", "--web"],
)
def test_update_pr_body_rejects_a_bad_url_before_calling_gh(
    tmp_path: Path, checkout: Path, bad_url: str
) -> None:
    stub = make_stub(tmp_path / "bin", "gh")

    with pytest.raises(CodeHostError, match="not a pull request URL"):
        client_with(stub, checkout).update_pr_body(bad_url, "body")

    assert not stub.script.with_name("gh.argv").exists()


def test_update_pr_body_surfaces_a_missing_pull_request(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(
        tmp_path / "bin",
        "gh",
        stderr=fixture_text("err_pr_not_found.txt"),
        exit_code=1,
    )

    with pytest.raises(CodeHostError) as raised:
        client_with(stub, checkout).update_pr_body(CLI_PR_URL, "body")

    assert raised.value.operation == "pr edit"


def test_pr_state_reports_a_missing_gh_program(tmp_path: Path, checkout: Path) -> None:
    client = GitHubClient(
        (str(tmp_path / "no-such-gh"),), checkout=checkout, env=stub_env(), timeout_seconds=5
    )

    with pytest.raises(CodeHostError, match="cannot start"):
        client.pr_state(CLI_PR_URL)


def test_pr_state_names_a_missing_checkout(tmp_path: Path) -> None:
    client = client_with(make_stub(tmp_path / "bin", "gh"), tmp_path / "removed")

    with pytest.raises(CodeHostError, match="working directory not found"):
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


HEAD = "cf/T-0001"
CREATED_URL = "https://github.com/Konstantin-Babushkin/code-factory-smoke/pull/4"
GH_TOKEN_VALUE = "SECRET-GH-0002"


def create_with(client: GitHubClient, *, title: str = "cf/T-0001 Add retry cap") -> PrRef:
    return client.create_draft_pr(base="main", head=HEAD, title=title, body="body text\nline 2\n")


def test_create_draft_pr_returns_the_url_gh_prints(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(
        tmp_path / "bin",
        "gh",
        stdout=fixture_text("pr_create_ok.txt"),
        stderr="Creating draft pull request for cf/T-0001 into main in o/r\n",
    )

    created = create_with(client_with(stub, checkout))

    assert created == PrRef(url=CREATED_URL)
    assert stub.argv() == [
        "pr",
        "create",
        "--draft",
        "--base=main",
        "--head=cf/T-0001",
        "--title=cf/T-0001 Add retry cap",
        "--body-file=-",
    ]
    assert stub.cwd() == checkout.resolve()


def test_create_draft_pr_sends_the_body_on_stdin_exactly(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=fixture_text("pr_create_ok.txt"))

    create_with(client_with(stub, checkout))

    assert stub.stdin() == "body text\nline 2\n"


def test_create_draft_pr_keeps_a_dash_title_as_one_argument(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=fixture_text("pr_create_ok.txt"))

    create_with(client_with(stub, checkout), title="-x")

    assert "--title=-x" in stub.argv()


def test_create_draft_pr_takes_the_last_non_empty_stdout_line(
    tmp_path: Path, checkout: Path
) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=f"progress line\n{CREATED_URL}\n\n")

    assert create_with(client_with(stub, checkout)) == PrRef(url=CREATED_URL)


def test_create_draft_pr_rejects_output_without_a_url(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout="oops")

    with pytest.raises(CodeHostError, match="no pull request URL") as raised:
        create_with(client_with(stub, checkout))

    assert "oops" not in str(raised.value)


def test_create_draft_pr_reports_an_existing_pull_request(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stderr=fixture_text("err_pr_exists.txt"), exit_code=1)

    with pytest.raises(PrAlreadyExists) as raised:
        create_with(client_with(stub, checkout))

    assert raised.value.head == HEAD
    assert raised.value.url == CREATED_URL


def test_create_draft_pr_classifies_by_message_text_not_exit_code(
    tmp_path: Path, checkout: Path
) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stderr=fixture_text("err_pr_exists.txt"), exit_code=4)

    with pytest.raises(PrAlreadyExists) as raised:
        create_with(client_with(stub, checkout))

    assert raised.value.url == CREATED_URL


def test_create_draft_pr_reports_an_existing_pull_request_without_a_url(
    tmp_path: Path, checkout: Path
) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stderr="pull request already exists", exit_code=1)

    with pytest.raises(PrAlreadyExists) as raised:
        create_with(client_with(stub, checkout))

    assert raised.value.url is None


def test_create_draft_pr_surfaces_other_failures(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stderr="boom", exit_code=1)

    with pytest.raises(CodeHostError, match="boom") as raised:
        create_with(client_with(stub, checkout))

    assert not isinstance(raised.value, PrAlreadyExists)


def test_create_draft_pr_logs_the_url_and_branch_but_never_title_or_body(
    tmp_path: Path, checkout: Path, caplog: pytest.LogCaptureFixture
) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=fixture_text("pr_create_ok.txt"))
    caplog.set_level(logging.INFO)

    client_with(stub, checkout).create_draft_pr(
        base="main", head=HEAD, title="TITLE-MARKER-0001", body="BODY-MARKER-0001"
    )

    created = [r for r in caplog.records if r.getMessage() == "draft pull request created"]
    assert len(created) == 1
    assert vars(created[0])["pr_url"] == CREATED_URL
    assert vars(created[0])["branch"] == HEAD
    assert_secret_absent("BODY-MARKER-0001", records=caplog.records)
    assert_secret_absent("TITLE-MARKER-0001", records=caplog.records)


def test_find_pr_returns_none_when_gh_lists_nothing(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=fixture_text("pr_list_empty.json"))

    assert client_with(stub, checkout).find_pr(HEAD) is None


def test_find_pr_returns_the_first_listed_pull_request(
    tmp_path: Path, checkout: Path, caplog: pytest.LogCaptureFixture
) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=fixture_text("pr_list_hit.json"))
    caplog.set_level(logging.INFO)

    found = client_with(stub, checkout).find_pr(HEAD)

    assert found == PrRef(url="https://github.com/cli/cli/pull/14885")
    assert stub.argv() == ["pr", "list", f"--head={HEAD}", "--state=all", "--json=url"]
    lookups = [r for r in caplog.records if r.getMessage() == "pull request lookup"]
    assert len(lookups) == 1
    assert vars(lookups[0])["count"] == 2
    assert vars(lookups[0])["branch"] == HEAD


def test_find_pr_rejects_a_listed_url_that_is_not_a_pull_request(
    tmp_path: Path, checkout: Path
) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout='[{"url": "https://evil.example/x"}]')

    with pytest.raises(CodeHostError, match="not a pull request URL"):
        client_with(stub, checkout).find_pr(HEAD)


def test_find_pr_rejects_an_unexpected_output_shape(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout='{"url": "x"}')

    with pytest.raises(CodeHostError, match="unexpected output shape"):
        client_with(stub, checkout).find_pr(HEAD)


def test_find_pr_surfaces_a_gh_failure(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stderr="no repo", exit_code=1)

    with pytest.raises(CodeHostError, match="no repo"):
        client_with(stub, checkout).find_pr(HEAD)


def env_recording_gh(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    write_script(directory / "gh", 'env > "${0%/*}/gh.env"; echo "[]"')
    return directory


def test_from_environ_passes_path_home_and_gh_token_only(tmp_path: Path, checkout: Path) -> None:
    bin_dir = env_recording_gh(tmp_path / "bin")
    environ = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": str(tmp_path / "home"),
        "GH_TOKEN": GH_TOKEN_VALUE,
        "EDITOR": "vi",
    }

    GitHubClient.from_environ(environ, checkout=checkout).find_pr(HEAD)

    seen = (bin_dir / "gh.env").read_text(encoding="utf-8").splitlines()
    assert f"GH_TOKEN={GH_TOKEN_VALUE}" in seen
    assert f"HOME={tmp_path / 'home'}" in seen
    assert not any(line.startswith("EDITOR=") for line in seen)


def test_from_environ_without_gh_token_leaves_it_out_of_the_child_env(
    tmp_path: Path, checkout: Path
) -> None:
    bin_dir = env_recording_gh(tmp_path / "bin")
    environ = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path / "home")}

    GitHubClient.from_environ(environ, checkout=checkout).find_pr(HEAD)

    seen = (bin_dir / "gh.env").read_text(encoding="utf-8").splitlines()
    assert not any(line.startswith("GH_TOKEN") for line in seen)


def test_from_environ_ignores_an_empty_gh_token(tmp_path: Path, checkout: Path) -> None:
    bin_dir = env_recording_gh(tmp_path / "bin")
    environ = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": "/h", "GH_TOKEN": ""}

    GitHubClient.from_environ(environ, checkout=checkout).find_pr(HEAD)

    seen = (bin_dir / "gh.env").read_text(encoding="utf-8").splitlines()
    assert not any(line.startswith("GH_TOKEN") for line in seen)


def failing_gh_client(tmp_path: Path, checkout: Path) -> GitHubClient:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_script(bin_dir / "gh", 'echo "HTTP 401: bad credentials $GH_TOKEN" >&2; exit 1')
    environ = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "GH_TOKEN": GH_TOKEN_VALUE,
    }
    return GitHubClient.from_environ(environ, checkout=checkout)


def create_operation(client: GitHubClient) -> object:
    return client.create_draft_pr(base="main", head=HEAD, title="t", body="BODY-MARKER-0001")


def find_operation(client: GitHubClient) -> object:
    return client.find_pr(HEAD)


def state_operation(client: GitHubClient) -> object:
    return client.pr_state(CLI_PR_URL)


def update_operation(client: GitHubClient) -> object:
    client.update_pr_body(CLI_PR_URL, "BODY-MARKER-0001")
    return None


def checks_operation(client: GitHubClient) -> object:
    return client.pr_checks(CLI_PR_URL)


def merge_operation(client: GitHubClient) -> object:
    client.merge_pr(CLI_PR_URL)
    return None


def mark_ready_operation(client: GitHubClient) -> object:
    client.mark_ready(CLI_PR_URL)
    return None


@pytest.mark.parametrize(
    "operation",
    [
        create_operation,
        find_operation,
        state_operation,
        update_operation,
        checks_operation,
        merge_operation,
        mark_ready_operation,
    ],
    ids=["create", "find", "state", "update_pr_body", "pr_checks", "merge_pr", "mark_ready"],
)
def test_gh_failures_never_hold_the_gh_token_or_the_body(
    tmp_path: Path,
    checkout: Path,
    caplog: pytest.LogCaptureFixture,
    operation: Callable[[GitHubClient], object],
) -> None:
    client = failing_gh_client(tmp_path, checkout)
    caplog.set_level(logging.INFO)

    with pytest.raises(CodeHostError) as raised:
        operation(client)

    assert "***" in str(raised.value)
    assert_secret_absent(
        GH_TOKEN_VALUE,
        texts=[str(raised.value), repr(raised.value)],
        records=caplog.records,
        root=tmp_path / "store",
    )
    assert_secret_absent("BODY-MARKER-0001", texts=[str(raised.value)], records=caplog.records)


def test_github_client_is_a_code_host(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=fixture_text("pr_list_empty.json"))

    host: CodeHost = client_with(stub, checkout)

    assert host.find_pr(HEAD) is None


def checks_json(bucket: str) -> str:
    return json.dumps([{"name": "ci / build", "bucket": bucket}])


@pytest.mark.parametrize(
    ("bucket", "expected"),
    [
        ("pass", CheckState.PASSED),
        ("skipping", CheckState.SKIPPED),
        ("fail", CheckState.FAILED),
        ("cancel", CheckState.FAILED),
        ("pending", CheckState.PENDING),
    ],
)
def test_pr_checks_maps_buckets(
    tmp_path: Path, checkout: Path, bucket: str, expected: CheckState
) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=checks_json(bucket))

    checks = client_with(stub, checkout).pr_checks(CLI_PR_URL)

    assert checks == [PrCheck(name="ci / build", state=expected)]
    assert stub.argv() == ["pr", "checks", CLI_PR_URL, "--json=name,bucket"]
    assert stub.cwd() == checkout.resolve()


def test_pr_checks_reads_a_recorded_all_pass_run(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=fixture_text("pr_checks_all_pass.json"))

    checks = client_with(stub, checkout).pr_checks(CLI_PR_URL)

    assert len(checks) == 6
    assert {check.state for check in checks} == {CheckState.PASSED}


def test_pr_checks_reads_a_recorded_run_with_one_failure(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=fixture_text("pr_checks_one_failed.json"))

    checks = client_with(stub, checkout).pr_checks(CLI_PR_URL)

    failed = [check.name for check in checks if check.state == CheckState.FAILED]
    assert failed == ["build (windows-latest)"]
    assert {check.state for check in checks} == {
        CheckState.PASSED,
        CheckState.SKIPPED,
        CheckState.FAILED,
    }


@pytest.mark.parametrize("exit_code", [1, 8])
def test_pr_checks_exit_codes_that_carry_json_are_not_errors(
    tmp_path: Path, checkout: Path, exit_code: int
) -> None:
    stub = make_stub(
        tmp_path / "bin",
        "gh",
        stdout=checks_json("pending" if exit_code == 8 else "fail"),
        exit_code=exit_code,
    )

    checks = client_with(stub, checkout).pr_checks(CLI_PR_URL)

    expected = CheckState.PENDING if exit_code == 8 else CheckState.FAILED
    assert checks == [PrCheck(name="ci / build", state=expected)]


def test_pr_checks_exit_8_with_pending_json_is_not_an_error(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=checks_json("pending"), exit_code=8)

    assert client_with(stub, checkout).pr_checks(CLI_PR_URL) == [
        PrCheck(name="ci / build", state=CheckState.PENDING)
    ]


def test_pr_checks_with_no_checks_reported_is_an_empty_list(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stderr=fixture_text("err_no_checks.txt"), exit_code=1)

    assert client_with(stub, checkout).pr_checks(CLI_PR_URL) == []


def test_pr_checks_other_exit_1_without_json_is_a_code_host_error(
    tmp_path: Path, checkout: Path
) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stderr="HTTP 502: bad gateway", exit_code=1)

    with pytest.raises(CodeHostError, match="bad gateway") as raised:
        client_with(stub, checkout).pr_checks(CLI_PR_URL)

    assert raised.value.operation == "pr checks"


def test_pr_checks_unknown_exit_code_is_a_code_host_error(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=checks_json("pass"), exit_code=4)

    with pytest.raises(CodeHostError) as raised:
        client_with(stub, checkout).pr_checks(CLI_PR_URL)

    assert raised.value.operation == "pr checks"


def test_pr_checks_unknown_bucket_is_a_code_host_error(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=checks_json("mystery"))

    with pytest.raises(CodeHostError, match="unknown check bucket mystery"):
        client_with(stub, checkout).pr_checks(CLI_PR_URL)


def test_pr_checks_rejects_an_unexpected_output_shape(tmp_path: Path, checkout: Path) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout="<html>")

    with pytest.raises(CodeHostError, match="unexpected output shape"):
        client_with(stub, checkout).pr_checks(CLI_PR_URL)


@pytest.mark.parametrize(
    "bad_url",
    ["not-a-url", "https://x-access-token:abc@github.com/o/r/pull/1", "--web"],
)
def test_pr_checks_rejects_a_bad_url_before_calling_gh(
    tmp_path: Path, checkout: Path, bad_url: str
) -> None:
    stub = make_stub(tmp_path / "bin", "gh", stdout=checks_json("pass"))

    with pytest.raises(CodeHostError, match="not a pull request URL"):
        client_with(stub, checkout).pr_checks(bad_url)

    assert not stub.script.with_name("gh.argv").exists()


def merge_stub(tmp_path: Path, routes: list[Route] | None = None) -> DispatchStub:
    return make_dispatch_stub(tmp_path / "bin", "gh", routes or [Route("pr *")])


def is_draft_json(is_draft: bool) -> str:
    return json.dumps({"isDraft": is_draft})


def test_mark_ready_readies_a_draft_pr(
    tmp_path: Path, checkout: Path, caplog: pytest.LogCaptureFixture
) -> None:
    stub = merge_stub(
        tmp_path, [Route("pr view *", stdout=is_draft_json(True)), Route("pr ready *")]
    )
    caplog.set_level(logging.INFO)

    client_with(stub, checkout).mark_ready(CLI_PR_URL)

    assert stub.calls() == [
        ["pr", "view", CLI_PR_URL, "--json=isDraft"],
        ["pr", "ready", CLI_PR_URL],
    ]
    readied = [r for r in caplog.records if r.getMessage() == "pull request marked ready"]
    assert len(readied) == 1
    assert vars(readied[0])["pr_url"] == CLI_PR_URL


def test_mark_ready_leaves_an_already_ready_pr_alone(tmp_path: Path, checkout: Path) -> None:
    stub = merge_stub(
        tmp_path, [Route("pr view *", stdout=is_draft_json(False)), Route("pr ready *")]
    )

    client_with(stub, checkout).mark_ready(CLI_PR_URL)

    assert stub.calls() == [["pr", "view", CLI_PR_URL, "--json=isDraft"]]


def test_mark_ready_does_not_ready_when_the_view_fails(tmp_path: Path, checkout: Path) -> None:
    stub = merge_stub(
        tmp_path, [Route("pr view *", stderr="boom", exit_code=1), Route("pr ready *")]
    )

    with pytest.raises(CodeHostError, match="boom") as raised:
        client_with(stub, checkout).mark_ready(CLI_PR_URL)

    assert raised.value.operation == "pr view"
    assert stub.calls() == [["pr", "view", CLI_PR_URL, "--json=isDraft"]]


def test_mark_ready_rejects_an_unexpected_view_shape(tmp_path: Path, checkout: Path) -> None:
    stub = merge_stub(tmp_path, [Route("pr view *", stdout="<html>"), Route("pr ready *")])

    with pytest.raises(CodeHostError, match="unexpected output shape"):
        client_with(stub, checkout).mark_ready(CLI_PR_URL)

    assert stub.calls() == [["pr", "view", CLI_PR_URL, "--json=isDraft"]]


def test_mark_ready_failure_is_a_code_host_error_and_redacts_secrets(
    tmp_path: Path, checkout: Path, caplog: pytest.LogCaptureFixture
) -> None:
    stub = merge_stub(
        tmp_path,
        [
            Route("pr view *", stdout=is_draft_json(True)),
            Route("pr ready *", stderr="not allowed SECRET-GH-0003", exit_code=1),
        ],
    )
    caplog.set_level(logging.INFO)

    with pytest.raises(CodeHostError) as raised:
        client_with(stub, checkout, secrets=("SECRET-GH-0003",)).mark_ready(CLI_PR_URL)

    assert raised.value.operation == "pr ready"
    assert "***" in str(raised.value)
    assert_secret_absent("SECRET-GH-0003", texts=[str(raised.value)], records=caplog.records)
    assert not [r for r in caplog.records if r.getMessage() == "pull request marked ready"]


@pytest.mark.parametrize(
    "bad_url",
    ["not-a-url", "https://x-access-token:abc@github.com/o/r/pull/1", "--web"],
)
def test_mark_ready_rejects_a_bad_url_before_calling_gh(
    tmp_path: Path, checkout: Path, bad_url: str
) -> None:
    stub = merge_stub(tmp_path)

    with pytest.raises(CodeHostError, match="not a pull request URL"):
        client_with(stub, checkout).mark_ready(bad_url)

    assert stub.calls() == []


def test_merge_pr_squash_merges_without_touching_the_draft_flag(
    tmp_path: Path, checkout: Path, caplog: pytest.LogCaptureFixture
) -> None:
    stub = merge_stub(tmp_path)
    caplog.set_level(logging.INFO)

    client_with(stub, checkout).merge_pr(CLI_PR_URL)

    assert stub.calls() == [["pr", "merge", CLI_PR_URL, "--squash"]]
    merged = [r for r in caplog.records if r.getMessage() == "pull request merged"]
    assert len(merged) == 1
    assert vars(merged[0])["pr_url"] == CLI_PR_URL


def test_merge_pr_failure_is_a_code_host_error_and_redacts_secrets(
    tmp_path: Path, checkout: Path, caplog: pytest.LogCaptureFixture
) -> None:
    stub = merge_stub(
        tmp_path,
        [Route("pr merge *", stderr="merge blocked SECRET-GH-0002", exit_code=1), Route("pr *")],
    )
    caplog.set_level(logging.INFO)

    with pytest.raises(CodeHostError) as raised:
        client_with(stub, checkout, secrets=("SECRET-GH-0002",)).merge_pr(CLI_PR_URL)

    assert raised.value.operation == "pr merge"
    assert "***" in str(raised.value)
    assert_secret_absent("SECRET-GH-0002", texts=[str(raised.value)], records=caplog.records)
    assert not [r for r in caplog.records if r.getMessage() == "pull request merged"]


@pytest.mark.parametrize(
    "bad_url",
    ["not-a-url", "https://x-access-token:abc@github.com/o/r/pull/1", "--web"],
)
def test_merge_pr_rejects_a_bad_url_before_calling_gh(
    tmp_path: Path, checkout: Path, bad_url: str
) -> None:
    stub = merge_stub(tmp_path)

    with pytest.raises(CodeHostError, match="not a pull request URL"):
        client_with(stub, checkout).merge_pr(bad_url)

    assert stub.calls() == []
