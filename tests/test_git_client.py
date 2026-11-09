import logging
import os
from dataclasses import dataclass
from pathlib import Path

import pytest

from code_factory.clients.git import PROGRAM, GitClient
from code_factory.models import Clean
from code_factory.process import run

BRANCH = "cf/T-0001"


@dataclass(frozen=True)
class Repos:
    origin: Path
    checkout: Path
    worktree: Path
    env: dict[str, str]


def git(path: Path, env: dict[str, str], *args: str) -> str:
    result = run(("git", "-C", str(path), *args), cwd=None, env=env, timeout=30)
    assert result.returncode == 0, f"git {args} failed: {result.stderr}"
    return result.stdout.strip()


def commit_file(path: Path, env: dict[str, str], name: str, text: str, message: str) -> None:
    (path / name).write_text(text, encoding="utf-8")
    git(path, env, "add", name)
    git(path, env, "commit", "--message", message)


@pytest.fixture
def repos(tmp_path: Path) -> Repos:
    home = tmp_path / "home"
    home.mkdir()
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text(
        "[user]\n\tname = Factory Test\n\temail = factory@example.test\n"
        "[init]\n\tdefaultBranch = main\n",
        encoding="utf-8",
    )
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": str(gitconfig),
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    origin = tmp_path / "origin.git"
    checkout = tmp_path / "checkout"
    worktree = tmp_path / "wt"
    git(tmp_path, env, "init", "--bare", str(origin))
    git(tmp_path, env, "clone", str(origin), str(checkout))
    commit_file(checkout, env, "a.txt", "one\ntwo\n", "chore: seed")
    git(checkout, env, "push", "origin", "main")
    git(checkout, env, "worktree", "add", "-b", BRANCH, str(worktree), "main")
    return Repos(origin=origin, checkout=checkout, worktree=worktree, env=env)


@pytest.fixture
def client(repos: Repos) -> GitClient:
    return GitClient(PROGRAM, env=repos.env, timeout_seconds=30)


def test_rebase_replays_the_branch_onto_a_moved_base_and_returns_clean(
    repos: Repos, client: GitClient
) -> None:
    commit_file(repos.worktree, repos.env, "b.txt", "branch\n", "feat: branch work")
    commit_file(repos.checkout, repos.env, "c.txt", "main\n", "feat: main work")

    outcome = client.rebase(repos.worktree, "main")

    assert outcome == Clean()
    git(repos.worktree, repos.env, "merge-base", "--is-ancestor", "main", "HEAD")
    assert not client.rebase_in_progress(repos.worktree)
    assert (repos.worktree / "b.txt").exists()
    assert (repos.worktree / "c.txt").exists()


def test_rebase_with_nothing_new_on_the_base_leaves_head_unchanged(
    repos: Repos, client: GitClient
) -> None:
    commit_file(repos.worktree, repos.env, "b.txt", "branch\n", "feat: branch work")
    head_before = git(repos.worktree, repos.env, "rev-parse", "HEAD")

    outcome = client.rebase(repos.worktree, "main")

    assert outcome == Clean()
    assert git(repos.worktree, repos.env, "rev-parse", "HEAD") == head_before


def test_clean_rebase_logs_its_result(
    repos: Repos, client: GitClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="code_factory"):
        client.rebase(repos.worktree, "main")

    finished = [r for r in caplog.records if r.getMessage() == "git rebase finished"]
    assert [vars(r)["result"] for r in finished] == ["clean"]
