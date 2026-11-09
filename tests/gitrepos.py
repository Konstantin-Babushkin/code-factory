import os
from dataclasses import dataclass
from pathlib import Path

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


def make_repos(tmp_path: Path) -> Repos:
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


def make_conflict(repos: Repos, name: str = "a.txt") -> None:
    commit_file(repos.worktree, repos.env, name, "branch\ntwo\n", "feat: branch edit")
    commit_file(repos.checkout, repos.env, name, "main\ntwo\n", "feat: main edit")


def publish_base(repos: Repos) -> None:
    git(repos.checkout, repos.env, "push", "origin", "main")
