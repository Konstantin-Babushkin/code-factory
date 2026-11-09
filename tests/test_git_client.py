import logging
import os
from dataclasses import dataclass
from pathlib import Path

import pytest
from stubs import write_script

from code_factory.clients.git import PROGRAM, GitClient, GitError
from code_factory.models import Clean, Conflict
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


def failing_git(env: dict[str, str], directory: Path, subcommand: str) -> GitClient:
    script = write_script(
        directory / f"git-{subcommand.replace(' ', '-')}-fails",
        f'case "$*" in *"{subcommand}"*) echo "fatal: cannot {subcommand}" >&2; exit 1;; esac\n'
        'exec git "$@"',
    )
    return GitClient((str(script),), env=env, timeout_seconds=30)


def make_conflict(repos: Repos, name: str = "a.txt") -> None:
    commit_file(repos.worktree, repos.env, name, "branch\ntwo\n", "feat: branch edit")
    commit_file(repos.checkout, repos.env, name, "main\ntwo\n", "feat: main edit")


def test_conflicting_rebase_returns_conflict_and_stays_in_progress(
    repos: Repos, client: GitClient, caplog: pytest.LogCaptureFixture
) -> None:
    make_conflict(repos)

    with caplog.at_level(logging.INFO, logger="code_factory"):
        outcome = client.rebase(repos.worktree, "main")

    assert outcome == Conflict(files=("a.txt",))
    assert client.rebase_in_progress(repos.worktree)
    finished = [r for r in caplog.records if r.getMessage() == "git rebase finished"]
    assert [(vars(r)["result"], vars(r)["count"]) for r in finished] == [("conflict", 1)]


def test_second_rebase_while_in_progress_replays_the_conflict(
    repos: Repos, client: GitClient, caplog: pytest.LogCaptureFixture
) -> None:
    make_conflict(repos)
    client.rebase(repos.worktree, "main")
    caplog.clear()

    with caplog.at_level(logging.INFO, logger="code_factory"):
        outcome = client.rebase(repos.worktree, "main")

    assert outcome == Conflict(files=("a.txt",))
    messages = [r.getMessage() for r in caplog.records]
    assert "git rebase already in progress" in messages
    assert "git rebase finished" not in messages


def test_continue_with_markers_left_returns_conflict_and_stages_nothing(
    repos: Repos, client: GitClient
) -> None:
    make_conflict(repos)
    client.rebase(repos.worktree, "main")

    outcome = client.continue_rebase(repos.worktree)

    assert outcome == Conflict(files=("a.txt",))
    assert client.rebase_in_progress(repos.worktree)
    assert git(repos.worktree, repos.env, "diff", "--name-only", "--diff-filter=U") == "a.txt"


def test_continue_with_resolved_file_finishes_the_rebase(repos: Repos, client: GitClient) -> None:
    make_conflict(repos)
    client.rebase(repos.worktree, "main")
    (repos.worktree / "a.txt").write_text("merged\ntwo\n", encoding="utf-8")

    outcome = client.continue_rebase(repos.worktree)

    assert outcome == Clean()
    assert not client.rebase_in_progress(repos.worktree)
    git(repos.worktree, repos.env, "merge-base", "--is-ancestor", "main", "HEAD")
    assert (repos.worktree / "a.txt").read_text(encoding="utf-8") == "merged\ntwo\n"


def test_continue_stages_a_resolution_that_deletes_the_file(
    repos: Repos, client: GitClient
) -> None:
    make_conflict(repos)
    client.rebase(repos.worktree, "main")
    (repos.worktree / "a.txt").unlink()

    outcome = client.continue_rebase(repos.worktree)

    assert outcome == Clean()
    assert not (repos.worktree / "a.txt").exists()


def test_continue_reports_the_conflict_of_the_next_commit(repos: Repos, client: GitClient) -> None:
    commit_file(repos.worktree, repos.env, "a.txt", "branch\ntwo\n", "feat: branch a")
    commit_file(repos.worktree, repos.env, "b.txt", "branch b\n", "feat: branch b")
    commit_file(repos.checkout, repos.env, "a.txt", "main\ntwo\n", "feat: main a")
    commit_file(repos.checkout, repos.env, "b.txt", "main b\n", "feat: main b")

    first = client.rebase(repos.worktree, "main")
    (repos.worktree / "a.txt").write_text("merged\ntwo\n", encoding="utf-8")
    second = client.continue_rebase(repos.worktree)

    assert first == Conflict(files=("a.txt",))
    assert second == Conflict(files=("b.txt",))
    assert client.rebase_in_progress(repos.worktree)


def test_continue_drops_a_commit_that_the_resolution_made_empty(
    repos: Repos, client: GitClient
) -> None:
    make_conflict(repos)
    client.rebase(repos.worktree, "main")
    (repos.worktree / "a.txt").write_text("main\ntwo\n", encoding="utf-8")

    outcome = client.continue_rebase(repos.worktree)

    assert outcome == Clean()
    assert not client.rebase_in_progress(repos.worktree)
    assert git(repos.worktree, repos.env, "rev-parse", "HEAD") == git(
        repos.checkout, repos.env, "rev-parse", "main"
    )


@pytest.mark.parametrize("subcommand", ["rebase --continue", "add -A"])
def test_continue_surfaces_a_failing_git_step_as_git_error(
    repos: Repos, client: GitClient, tmp_path: Path, subcommand: str
) -> None:
    make_conflict(repos)
    client.rebase(repos.worktree, "main")
    (repos.worktree / "a.txt").write_text("merged\ntwo\n", encoding="utf-8")
    broken = failing_git(repos.env, tmp_path, subcommand)

    with pytest.raises(GitError, match=f"cannot {subcommand}"):
        broken.continue_rebase(repos.worktree)


def test_continue_without_a_rebase_in_progress_raises(repos: Repos, client: GitClient) -> None:
    with pytest.raises(GitError, match="no rebase in progress"):
        client.continue_rebase(repos.worktree)


def test_abort_restores_the_branch_head(repos: Repos, client: GitClient) -> None:
    make_conflict(repos)
    head_before = git(repos.worktree, repos.env, "rev-parse", "HEAD")
    client.rebase(repos.worktree, "main")

    client.abort_rebase(repos.worktree)

    assert not client.rebase_in_progress(repos.worktree)
    assert git(repos.worktree, repos.env, "rev-parse", "HEAD") == head_before


def test_abort_with_nothing_in_progress_is_a_no_op(
    repos: Repos, client: GitClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="code_factory"):
        client.abort_rebase(repos.worktree)

    assert "no rebase to abort" in [r.getMessage() for r in caplog.records]


def test_abort_failure_is_a_git_error(repos: Repos, client: GitClient, tmp_path: Path) -> None:
    make_conflict(repos)
    client.rebase(repos.worktree, "main")
    broken = failing_git(repos.env, tmp_path, "rebase --abort")

    with pytest.raises(GitError, match="cannot rebase --abort"):
        broken.abort_rebase(repos.worktree)


@pytest.mark.parametrize("subcommand", ["rev-parse", "diff --name-only"])
def test_failing_state_inspection_is_a_git_error(
    repos: Repos, client: GitClient, tmp_path: Path, subcommand: str
) -> None:
    make_conflict(repos)
    client.rebase(repos.worktree, "main")
    broken = failing_git(repos.env, tmp_path, subcommand)

    with pytest.raises(GitError, match=f"cannot {subcommand}"):
        broken.rebase(repos.worktree, "main")


def test_rebase_onto_an_unknown_ref_raises_and_leaves_no_rebase(
    repos: Repos, client: GitClient
) -> None:
    with pytest.raises(GitError, match="rebase failed"):
        client.rebase(repos.worktree, "no-such-ref")

    assert not client.rebase_in_progress(repos.worktree)


def test_rebase_rejects_an_option_like_ref_before_running_git(
    repos: Repos, client: GitClient
) -> None:
    with pytest.raises(GitError, match="invalid ref"):
        client.rebase(repos.worktree, "-x")


def test_rebase_of_a_dirty_worktree_raises(repos: Repos, client: GitClient) -> None:
    commit_file(repos.worktree, repos.env, "b.txt", "branch\n", "feat: branch work")
    commit_file(repos.checkout, repos.env, "c.txt", "main\n", "feat: main work")
    (repos.worktree / "b.txt").write_text("dirty\n", encoding="utf-8")

    with pytest.raises(GitError, match="rebase failed"):
        client.rebase(repos.worktree, "main")

    assert not client.rebase_in_progress(repos.worktree)
