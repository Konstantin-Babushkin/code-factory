import os
from pathlib import Path

import pytest
from shell import ProcessResult, run

MAKEFILE = Path(__file__).parents[1] / "Makefile"
GIT_ENV = {
    "PATH": os.environ["PATH"],
    "HOME": "/nonexistent",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}


def git(cwd: Path, *arguments: str) -> str:
    result = run(("git", *arguments), cwd=cwd, env=GIT_ENV, timeout=30)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def commit(repo: Path, name: str) -> str:
    (repo / name).write_text(name, encoding="utf-8")
    git(repo, "add", name)
    git(repo, "commit", "-m", name)
    return git(repo, "rev-parse", "HEAD")


def worktree_new(clone: Path, *arguments: str) -> ProcessResult:
    return run(
        ("make", "-s", "-f", str(MAKEFILE), "worktree.new", *arguments),
        cwd=clone,
        env=GIT_ENV,
        timeout=60,
    )


class Repos:
    def __init__(self, root: Path) -> None:
        self.origin = root / "origin.git"
        self.clone = root / "clone"
        seed = root / "seed"
        seed.mkdir()
        git(seed, "init", "-b", "main")
        self.stale_main = commit(seed, "first")
        git(root, "init", "--bare", "-b", "main", str(self.origin))
        git(seed, "push", str(self.origin), "main")
        git(root, "clone", str(self.origin), str(self.clone))
        self.fresh_main = commit(seed, "second")
        git(seed, "push", str(self.origin), "main")


@pytest.fixture
def repos(tmp_path: Path) -> Repos:
    return Repos(tmp_path)


def test_new_worktree_starts_at_fetched_origin_main_not_stale_local_main(repos: Repos) -> None:
    result = worktree_new(repos.clone, "SLUG=x")

    worktree = repos.clone / ".claude/worktrees/x"
    assert result.returncode == 0, result.stderr
    assert git(repos.clone, "rev-parse", "main") == repos.stale_main
    assert git(worktree, "rev-parse", "HEAD") == repos.fresh_main
    assert git(worktree, "branch", "--show-current") == "agent/x"
    assert "from origin/main" in result.stdout


def test_new_worktree_records_no_landing_branch(repos: Repos) -> None:
    result = worktree_new(repos.clone, "SLUG=x")

    assert result.returncode == 0, result.stderr
    assert "lands on" not in result.stdout
    configured = run(
        ("git", "config", "--get-regexp", "worktree.base"),
        cwd=repos.clone / ".claude/worktrees/x",
        env=GIT_ENV,
        timeout=30,
    )
    assert configured.returncode == 1


def test_new_worktree_works_when_the_root_is_on_a_detached_head(repos: Repos) -> None:
    git(repos.clone, "checkout", "--detach")

    result = worktree_new(repos.clone, "SLUG=x")

    assert result.returncode == 0, result.stderr
    assert git(repos.clone / ".claude/worktrees/x", "rev-parse", "HEAD") == repos.fresh_main


@pytest.mark.parametrize("target", ["worktree.land", "worktree.bootstrap"])
def test_removed_targets_are_not_defined(repos: Repos, target: str) -> None:
    result = run(
        ("make", "-s", "-f", str(MAKEFILE), target, "SLUG=x", "MSG=m"),
        cwd=repos.clone,
        env=GIT_ENV,
        timeout=60,
    )

    assert result.returncode != 0
    assert "No rule to make target" in result.stderr


def test_base_argument_overrides_the_start_ref(repos: Repos) -> None:
    result = worktree_new(repos.clone, "SLUG=x", "BASE=main")

    assert result.returncode == 0, result.stderr
    assert git(repos.clone / ".claude/worktrees/x", "rev-parse", "HEAD") == repos.stale_main


def test_failed_fetch_creates_nothing(repos: Repos) -> None:
    git(repos.clone, "remote", "set-url", "origin", str(repos.origin) + ".gone")

    result = worktree_new(repos.clone, "SLUG=x")

    assert result.returncode != 0
    assert not (repos.clone / ".claude/worktrees/x").exists()
    assert git(repos.clone, "branch", "--list", "agent/x") == ""


def test_unknown_start_ref_creates_nothing(repos: Repos) -> None:
    result = worktree_new(repos.clone, "SLUG=x", "BASE=origin/nope")

    assert result.returncode != 0
    assert "No such start ref" in result.stdout
    assert not (repos.clone / ".claude/worktrees/x").exists()
    assert git(repos.clone, "branch", "--list", "agent/x") == ""


def test_bad_slug_is_still_rejected(repos: Repos) -> None:
    result = worktree_new(repos.clone, "SLUG=a/b")

    assert result.returncode != 0
    assert "Bad SLUG" in result.stdout


def test_phony_line_declares_worktree_new_and_factory_build_as_separate_targets() -> None:
    first_line = MAKEFILE.read_text(encoding="utf-8").splitlines()[0]
    assert first_line.startswith(".PHONY:")

    declared = set(first_line.removeprefix(".PHONY:").split())

    assert {"worktree.new", "factory.build"} <= declared
