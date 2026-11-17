import os
import uuid
from pathlib import Path

import pytest

from code_factory.clients.github import PR_URL, GitHubClient
from code_factory.models import PrRef, PrState
from code_factory.ports import CodeHostError, PrAlreadyExists
from code_factory.process import ProcessResult, run

pytestmark = pytest.mark.smoke

TARGET_ENV = "CF_SMOKE_TARGET_REPO"
BRANCH_PREFIX = "cf-smoke-gh-"
BASE = "main"
BODY = "cf-smoke body\n"
CALL_TIMEOUT_SECONDS = 120.0
GIT_IDENTITY = ("-c", "user.name=cf-smoke", "-c", "user.email=cf-smoke@invalid")


def target_repo() -> str:
    repo = os.environ.get(TARGET_ENV, "")
    if not repo:
        pytest.skip(f"{TARGET_ENV} not set")
    return repo


def child_env() -> dict[str, str]:
    env = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def sh(*argv: str, cwd: Path, stdin_text: str | None = None) -> ProcessResult:
    return run(argv, cwd=cwd, env=child_env(), timeout=CALL_TIMEOUT_SECONDS, stdin_text=stdin_text)


def must(*argv: str, cwd: Path) -> ProcessResult:
    result = sh(*argv, cwd=cwd)
    assert result.returncode == 0, f"{argv[0]} {argv[1]} failed: {result.stderr.strip()}"
    return result


def raw_create(checkout: Path, head: str) -> ProcessResult:
    return sh(
        "gh",
        "pr",
        "create",
        "--draft",
        f"--base={BASE}",
        f"--head={head}",
        f"--title={head} smoke",
        "--body-file=-",
        cwd=checkout,
        stdin_text=BODY,
    )


def escaped(text: str) -> str:
    return text.replace("\n", "\\n")


def close_open_prs(checkout: Path, head: str) -> None:
    listed = sh(
        "gh",
        "pr",
        "list",
        f"--head={head}",
        "--state=open",
        "--json=url",
        "--jq=.[].url",
        cwd=checkout,
    )
    if listed.returncode != 0:
        print(f"SMOKE CLEANUP pr list failed: {listed.stderr.strip()}")
        return
    for url in listed.stdout.split():
        closed = sh("gh", "pr", "close", url, cwd=checkout)
        if closed.returncode != 0:
            print(f"SMOKE CLEANUP pr close {url} failed: {closed.stderr.strip()}")


def delete_remote_branch(checkout: Path, head: str) -> None:
    deleted = sh("git", "push", "--quiet", "origin", "--delete", head, cwd=checkout)
    if deleted.returncode != 0:
        print(f"SMOKE CLEANUP branch delete failed: {deleted.stderr.strip()}")


def clean_up(checkout: Path, head: str) -> None:
    for step in (close_open_prs, delete_remote_branch):
        try:
            step(checkout, head)
        except Exception as error:
            print(f"SMOKE CLEANUP {step.__name__} failed: {error}")


def make_branch(checkout: Path, head: str) -> None:
    must("git", "switch", "--quiet", "-c", head, cwd=checkout)
    (checkout / f"smoke-{head}.md").write_text(f"{head}\n", encoding="utf-8")
    must("git", "add", "--all", cwd=checkout)
    must("git", *GIT_IDENTITY, "commit", "--quiet", "-m", "cf smoke", cwd=checkout)


def test_gh_draft_pr_lifecycle_against_target_repo(tmp_path: Path) -> None:
    repo = target_repo()
    checkout = tmp_path / "repo"
    must("git", "clone", "--quiet", repo, str(checkout), cwd=tmp_path)
    head = f"{BRANCH_PREFIX}{uuid.uuid4().hex[:8]}"
    make_branch(checkout, head)
    try:
        must(
            "git", "push", "--quiet", "origin", f"refs/heads/{head}:refs/heads/{head}", cwd=checkout
        )
        client = GitHubClient.from_environ(os.environ, checkout=checkout)
        assert client.find_pr(head) is None

        created = raw_create(checkout, head)
        assert created.returncode == 0, created.stderr.strip()
        lines = created.stdout.strip().splitlines()
        assert len(lines) == 1, f"gh pr create stdout: {created.stdout!r}"
        assert PR_URL.fullmatch(lines[0]) is not None
        url_a = lines[0]
        print(f"SMOKE PROBE gh_pr_create stdout={escaped(created.stdout)}")

        again = raw_create(checkout, head)
        assert again.returncode != 0
        assert "already exists" in again.stderr
        assert url_a in again.stderr
        print(f"SMOKE PROBE gh_pr_exists exit={again.returncode} stderr={escaped(again.stderr)}")

        with pytest.raises(PrAlreadyExists) as exists:
            client.create_draft_pr(base=BASE, head=head, title=f"{head} smoke", body=BODY)
        assert exists.value.url == url_a

        must("gh", "pr", "close", url_a, cwd=checkout)
        assert client.pr_state(url_a) == PrState.CLOSED

        url_b = client.create_draft_pr(base=BASE, head=head, title=f"{head} smoke", body=BODY).url
        assert url_b != url_a
        print(f"SMOKE PROBE gh_closed_pr_does_not_block new_url={url_b}")

        assert client.find_pr(head) == PrRef(url=url_b)
        print("SMOKE PROBE gh_pr_list_newest_first ok")
    finally:
        clean_up(checkout, head)


def test_gh_pr_checks_ready_and_squash_merge_against_target_repo(tmp_path: Path) -> None:
    repo = target_repo()
    checkout = tmp_path / "repo"
    must("git", "clone", "--quiet", repo, str(checkout), cwd=tmp_path)
    head = f"{BRANCH_PREFIX}{uuid.uuid4().hex[:8]}"
    make_branch(checkout, head)
    try:
        must(
            "git", "push", "--quiet", "origin", f"refs/heads/{head}:refs/heads/{head}", cwd=checkout
        )
        client = GitHubClient.from_environ(os.environ, checkout=checkout)
        url = client.create_draft_pr(base=BASE, head=head, title=f"{head} smoke", body=BODY).url

        checks = sh("gh", "pr", "checks", url, "--json=name,bucket", cwd=checkout)
        print(
            f"SMOKE PROBE gh_pr_checks exit={checks.returncode} "
            f"stdout={escaped(checks.stdout)} stderr={escaped(checks.stderr)}"
        )
        assert checks.returncode == 1
        assert not checks.stdout.strip()
        assert "no checks reported" in checks.stderr
        assert client.pr_checks(url) == []

        first_ready = sh("gh", "pr", "ready", url, cwd=checkout)
        second_ready = sh("gh", "pr", "ready", url, cwd=checkout)
        print(
            f"SMOKE PROBE gh_pr_ready first_exit={first_ready.returncode} "
            f"second_exit={second_ready.returncode} second_stderr={escaped(second_ready.stderr)}"
        )
        assert first_ready.returncode == 0, first_ready.stderr.strip()
        assert second_ready.returncode == 0, second_ready.stderr.strip()

        client.merge_pr(url)
        assert client.pr_state(url) == PrState.MERGED

        again = sh("gh", "pr", "merge", url, "--squash", cwd=checkout)
        print(
            f"SMOKE PROBE gh_pr_merge_merged exit={again.returncode} stderr={escaped(again.stderr)}"
        )
        assert again.returncode != 0
        with pytest.raises(CodeHostError):
            client.merge_pr(url)
    finally:
        clean_up(checkout, head)
