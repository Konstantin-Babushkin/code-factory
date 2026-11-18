import logging
import os
import shlex
import shutil
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest
from gitrepos import BRANCH, Repos, commit_file, git, make_conflict, make_repos
from redaction import assert_secret_absent
from stubs import make_stub, stub_env, write_script

from code_factory.clients.git import (
    PROGRAM,
    SCRATCH_EXCLUDE,
    GitClient,
    _has_unexplained_markers,
    _marker_lines,
    _marker_size,
)
from code_factory.models import Clean, Conflict, DiffStat
from code_factory.ports import (
    PushRejected,
    RunnerHistory,
    SourceControl,
    SourceControlError,
    StaleLockError,
    UnknownCommit,
)


@pytest.fixture
def repos(tmp_path: Path) -> Repos:
    return make_repos(tmp_path)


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


def faking_worktree_remove(
    env: dict[str, str], directory: Path, stderr: str, exit_code: int
) -> GitClient:
    script = write_script(
        directory / "git-worktree-remove-fake",
        f'case "$*" in *"worktree remove"*)'
        f" echo {shlex.quote(stderr)} >&2; exit {exit_code};; esac\n"
        'exec git "$@"',
    )
    return GitClient((str(script),), env=env, timeout_seconds=30)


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


def test_continue_refuses_a_staged_file_that_still_has_markers(
    repos: Repos, client: GitClient
) -> None:
    make_conflict(repos)
    client.rebase(repos.worktree, "main")
    head_before = git(repos.worktree, repos.env, "rev-parse", "HEAD")
    git(repos.worktree, repos.env, "add", "a.txt")

    outcome = client.continue_rebase(repos.worktree)

    assert outcome == Conflict(files=("a.txt",))
    assert client.rebase_in_progress(repos.worktree)
    assert git(repos.worktree, repos.env, "rev-parse", "HEAD") == head_before


def test_continue_commits_the_scanned_worktree_content_of_a_staged_file(
    repos: Repos, client: GitClient
) -> None:
    make_conflict(repos)
    client.rebase(repos.worktree, "main")
    git(repos.worktree, repos.env, "add", "a.txt")
    (repos.worktree / "a.txt").write_text("merged\ntwo\n", encoding="utf-8")

    outcome = client.continue_rebase(repos.worktree)

    assert outcome == Clean()
    assert git(repos.worktree, repos.env, "show", "HEAD:a.txt") == "merged\ntwo"


def test_continue_with_everything_already_staged_finishes_the_rebase(
    repos: Repos, client: GitClient
) -> None:
    make_conflict(repos)
    client.rebase(repos.worktree, "main")
    (repos.worktree / "a.txt").write_text("merged\ntwo\n", encoding="utf-8")
    git(repos.worktree, repos.env, "add", "a.txt")

    outcome = client.continue_rebase(repos.worktree)

    assert outcome == Clean()
    assert not client.rebase_in_progress(repos.worktree)
    assert (repos.worktree / "a.txt").read_text(encoding="utf-8") == "merged\ntwo\n"


def test_continue_with_an_empty_staged_resolution_skips_staging_and_finishes(
    repos: Repos, client: GitClient
) -> None:
    make_conflict(repos)
    client.rebase(repos.worktree, "main")
    (repos.worktree / "a.txt").write_text("main\ntwo\n", encoding="utf-8")
    git(repos.worktree, repos.env, "add", "a.txt")

    outcome = client.continue_rebase(repos.worktree)

    assert outcome == Clean()
    assert not client.rebase_in_progress(repos.worktree)
    assert git(repos.worktree, repos.env, "rev-parse", "HEAD") == git(
        repos.checkout, repos.env, "rev-parse", "main"
    )


def test_continue_after_a_commit_that_deletes_another_file_finishes_the_rebase(
    repos: Repos, client: GitClient
) -> None:
    commit_file(repos.worktree, repos.env, "d.txt", "doomed\n", "feat: add d")
    (repos.worktree / "d.txt").unlink()
    (repos.worktree / "a.txt").write_text("branch\ntwo\n", encoding="utf-8")
    git(repos.worktree, repos.env, "add", "-A")
    git(repos.worktree, repos.env, "commit", "--message", "feat: drop d, edit a")
    commit_file(repos.checkout, repos.env, "a.txt", "main\ntwo\n", "feat: main edit")
    first = client.rebase(repos.worktree, "main")
    (repos.worktree / "a.txt").write_text("merged\ntwo\n", encoding="utf-8")

    outcome = client.continue_rebase(repos.worktree)

    assert first == Conflict(files=("a.txt",))
    assert outcome == Clean()
    assert not (repos.worktree / "d.txt").exists()


def branch_commit_conflicting_on_a(repos: Repos, add_files: Callable[[Path], None]) -> None:
    add_files(repos.worktree)
    (repos.worktree / "a.txt").write_text("branch\ntwo\n", encoding="utf-8")
    git(repos.worktree, repos.env, "add", "-A")
    git(repos.worktree, repos.env, "commit", "--message", "feat: branch files")
    commit_file(repos.checkout, repos.env, "a.txt", "main\ntwo\n", "feat: main edit")


def head_tree(repos: Repos) -> list[str]:
    listing = git(repos.worktree, repos.env, "ls-tree", "-r", "-z", "--name-only", "HEAD")
    return [name for name in listing.split("\0") if name]


def rename_old_to_new(root: Path) -> None:
    (root / "old.txt").rename(root / "new.txt")


def test_continue_stages_a_renamed_file_from_the_replayed_commit(
    repos: Repos, client: GitClient
) -> None:
    commit_file(repos.worktree, repos.env, "old.txt", "x\n", "feat: add old")
    branch_commit_conflicting_on_a(repos, rename_old_to_new)
    first = client.rebase(repos.worktree, "main")
    (repos.worktree / "a.txt").write_text("merged\ntwo\n", encoding="utf-8")

    outcome = client.continue_rebase(repos.worktree)

    assert first == Conflict(files=("a.txt",))
    assert outcome == Clean()
    assert "new.txt" in head_tree(repos)
    assert "old.txt" not in head_tree(repos)


def add_awkward_files(root: Path) -> None:
    for name in ("café.txt", "with space.txt", "g[1].txt"):
        (root / name).write_text("text\n", encoding="utf-8")
    (root / "bin.dat").write_bytes(b"\x00\x01\xff\x00")


def test_continue_stages_non_ascii_space_and_binary_paths(repos: Repos, client: GitClient) -> None:
    branch_commit_conflicting_on_a(repos, add_awkward_files)
    client.rebase(repos.worktree, "main")
    (repos.worktree / "a.txt").write_text("merged\ntwo\n", encoding="utf-8")

    outcome = client.continue_rebase(repos.worktree)

    assert outcome == Clean()
    assert {"café.txt", "with space.txt", "g[1].txt", "bin.dat"} <= set(head_tree(repos))


def test_conflict_on_a_non_ascii_file_reports_the_real_name(
    repos: Repos, client: GitClient
) -> None:
    make_conflict(repos, "café.txt")

    first = client.rebase(repos.worktree, "main")
    second = client.continue_rebase(repos.worktree)

    assert first == Conflict(files=("café.txt",))
    assert second == Conflict(files=("café.txt",))


def add_undecodable_file(root: Path) -> None:
    (root / os.fsdecode(b"bad\xff.txt")).write_text("b\n", encoding="utf-8")


def test_continue_raises_on_an_undecodable_path(repos: Repos, client: GitClient) -> None:
    branch_commit_conflicting_on_a(repos, add_undecodable_file)
    client.rebase(repos.worktree, "main")
    (repos.worktree / "a.txt").write_text("merged\ntwo\n", encoding="utf-8")

    with pytest.raises(SourceControlError, match="unsupported path"):
        client.continue_rebase(repos.worktree)

    assert client.rebase_in_progress(repos.worktree)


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

    with pytest.raises(SourceControlError, match=f"cannot {subcommand}"):
        broken.continue_rebase(repos.worktree)


def test_continue_without_a_rebase_in_progress_raises(repos: Repos, client: GitClient) -> None:
    with pytest.raises(SourceControlError, match="no rebase in progress"):
        client.continue_rebase(repos.worktree)


INTENDED = "intro\n<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> topic\nend\n"
DOC = "docs/merge.md"


@pytest.mark.parametrize(
    ("text", "size", "expected"),
    [
        ("<<<<<<< HEAD", 7, {"<<<<<<< HEAD": 1}),
        ("<<<<<<<", 7, {"<<<<<<<": 1}),
        (">>>>>>> abc (msg)", 7, {">>>>>>> abc (msg)": 1}),
        ("<<<<<<<<", 7, {}),
        ("<<<<<<<x", 7, {}),
        ("=======\n|||||||", 7, {}),
        ("<<<<<<<<<< HEAD", 10, {"<<<<<<<<<< HEAD": 1}),
        ("<<<<<<<<<< HEAD", 7, {}),
        ("<<<<<<< x\r\n<<<<<<< x\n", 7, {"<<<<<<< x": 2}),
    ],
)
def test_marker_lines_count_exact_size_markers(
    text: str, size: int, expected: dict[str, int]
) -> None:
    assert _marker_lines(text, size) == Counter(expected)


@pytest.mark.parametrize(
    ("value", "expected"),
    [("10", 10), ("unspecified", 7), ("unset", 7), ("set", 7), ("0", 7), ("", 7)],
)
def test_marker_size_defaults_to_seven(value: str, expected: int) -> None:
    assert _marker_size(value) == expected


@pytest.mark.parametrize(
    ("current", "baselines", "expected"),
    [
        ({}, [{"<<<<<<< a": 1}], False),
        ({"<<<<<<< a": 1}, [{}, {"<<<<<<< a": 1}], False),
        ({"<<<<<<< a": 2}, [{"<<<<<<< a": 1}, {"<<<<<<< a": 1}], True),
        ({"<<<<<<< a": 1}, [{"<<<<<<< b": 1}, {}], True),
        ({"<<<<<<< a": 1}, [], True),
    ],
)
def test_unexplained_markers_exceed_every_side(
    current: dict[str, int], baselines: list[dict[str, int]], expected: bool
) -> None:
    sides = [Counter(baseline) for baseline in baselines]
    assert _has_unexplained_markers(Counter(current), sides) is expected


def add_intended_doc(root: Path) -> None:
    (root / "docs").mkdir(exist_ok=True)
    (root / DOC).write_text(INTENDED, encoding="utf-8")


def put_doc_on_main_and_branch(repos: Repos) -> None:
    add_intended_doc(repos.checkout)
    git(repos.checkout, repos.env, "add", DOC)
    git(repos.checkout, repos.env, "commit", "--message", "docs: merge guide")
    git(repos.worktree, repos.env, "reset", "--hard", "main")


def test_continue_keeps_intended_markers_in_a_file_the_commit_adds(
    repos: Repos, client: GitClient
) -> None:
    branch_commit_conflicting_on_a(repos, add_intended_doc)
    first = client.rebase(repos.worktree, "main")
    (repos.worktree / "a.txt").write_text("merged\ntwo\n", encoding="utf-8")

    outcome = client.continue_rebase(repos.worktree)

    assert first == Conflict(files=("a.txt",))
    assert outcome == Clean()
    assert git(repos.worktree, repos.env, "show", f"HEAD:{DOC}") == INTENDED.strip()


def test_continue_keeps_intended_markers_in_a_file_head_already_has(
    repos: Repos, client: GitClient
) -> None:
    put_doc_on_main_and_branch(repos)

    def edit_doc(root: Path) -> None:
        (root / DOC).write_text(INTENDED.replace("intro", "intro v2"), encoding="utf-8")

    branch_commit_conflicting_on_a(repos, edit_doc)
    client.rebase(repos.worktree, "main")
    (repos.worktree / "a.txt").write_text("merged\ntwo\n", encoding="utf-8")

    outcome = client.continue_rebase(repos.worktree)

    assert outcome == Clean()
    assert git(repos.worktree, repos.env, "show", f"HEAD:{DOC}").startswith("intro v2")


def test_continue_refuses_staged_leftover_markers_in_a_file_with_intended_markers(
    repos: Repos, client: GitClient
) -> None:
    put_doc_on_main_and_branch(repos)
    commit_file(repos.worktree, repos.env, DOC, INTENDED.replace("intro", "ib"), "docs: b")
    commit_file(repos.checkout, repos.env, DOC, INTENDED.replace("intro", "im"), "docs: m")
    first = client.rebase(repos.worktree, "main")
    git(repos.worktree, repos.env, "add", DOC)
    head_before = git(repos.worktree, repos.env, "rev-parse", "HEAD")

    outcome = client.continue_rebase(repos.worktree)

    assert first == Conflict(files=(DOC,))
    assert outcome == Conflict(files=(DOC,))
    assert client.rebase_in_progress(repos.worktree)
    assert git(repos.worktree, repos.env, "rev-parse", "HEAD") == head_before


def test_continue_honors_conflict_marker_size(repos: Repos, client: GitClient) -> None:
    commit_file(
        repos.checkout, repos.env, ".gitattributes", "a.txt conflict-marker-size=10\n", "attrs"
    )
    git(repos.worktree, repos.env, "reset", "--hard", "main")
    make_conflict(repos)
    client.rebase(repos.worktree, "main")
    written = (repos.worktree / "a.txt").read_text(encoding="utf-8")

    left = client.continue_rebase(repos.worktree)
    (repos.worktree / "a.txt").write_text("merged\n<<<<<<< example\ntwo\n", encoding="utf-8")
    done = client.continue_rebase(repos.worktree)

    assert "<<<<<<<<<< HEAD" in written
    assert left == Conflict(files=("a.txt",))
    assert done == Clean()


def test_continue_refuses_a_new_marker_line_from_neither_side(
    repos: Repos, client: GitClient
) -> None:
    make_conflict(repos)
    client.rebase(repos.worktree, "main")
    (repos.worktree / "a.txt").write_text("merged\n<<<<<<< example\ntwo\n", encoding="utf-8")

    outcome = client.continue_rebase(repos.worktree)

    assert outcome == Conflict(files=("a.txt",))
    assert client.rebase_in_progress(repos.worktree)


def test_continue_without_rebase_head_uses_head_only_and_warns(
    repos: Repos, client: GitClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    branch_commit_conflicting_on_a(repos, add_intended_doc)
    client.rebase(repos.worktree, "main")
    (repos.worktree / "a.txt").write_text("merged\ntwo\n", encoding="utf-8")
    script = write_script(
        tmp_path / "git-no-rebase-head",
        'case "$*" in *"--verify --quiet REBASE_HEAD"*) exit 1;; esac\nexec git "$@"',
    )
    no_rebase_head = GitClient((str(script),), env=repos.env, timeout_seconds=30)

    with caplog.at_level(logging.WARNING, logger="code_factory"):
        outcome = no_rebase_head.continue_rebase(repos.worktree)

    assert outcome == Conflict(files=(DOC,))
    assert "rebase head missing" in [r.getMessage() for r in caplog.records]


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

    with pytest.raises(SourceControlError, match="cannot rebase --abort"):
        broken.abort_rebase(repos.worktree)


@pytest.mark.parametrize("subcommand", ["rev-parse", "diff --name-only"])
def test_failing_state_inspection_is_a_git_error(
    repos: Repos, client: GitClient, tmp_path: Path, subcommand: str
) -> None:
    make_conflict(repos)
    client.rebase(repos.worktree, "main")
    broken = failing_git(repos.env, tmp_path, subcommand)

    with pytest.raises(SourceControlError, match=f"cannot {subcommand}"):
        broken.rebase(repos.worktree, "main")


def test_rebase_onto_an_unknown_ref_raises_and_leaves_no_rebase(
    repos: Repos, client: GitClient
) -> None:
    with pytest.raises(SourceControlError, match="rebase failed"):
        client.rebase(repos.worktree, "no-such-ref")

    assert not client.rebase_in_progress(repos.worktree)


def test_rebase_rejects_an_option_like_ref_before_running_git(
    repos: Repos, client: GitClient
) -> None:
    with pytest.raises(SourceControlError, match="invalid ref"):
        client.rebase(repos.worktree, "-x")


def test_rebase_of_a_dirty_worktree_raises(repos: Repos, client: GitClient) -> None:
    commit_file(repos.worktree, repos.env, "b.txt", "branch\n", "feat: branch work")
    commit_file(repos.checkout, repos.env, "c.txt", "main\n", "feat: main work")
    (repos.worktree / "b.txt").write_text("dirty\n", encoding="utf-8")

    with pytest.raises(SourceControlError, match="rebase failed"):
        client.rebase(repos.worktree, "main")

    assert not client.rebase_in_progress(repos.worktree)


def test_commit_leftovers_stages_and_commits_everything(repos: Repos, client: GitClient) -> None:
    (repos.worktree / "a.txt").write_text("changed\ntwo\n", encoding="utf-8")
    (repos.worktree / "new.txt").write_text("new\n", encoding="utf-8")

    made_commit = client.commit_leftovers(repos.worktree, "chore(cf): stage leftovers")

    assert made_commit is True
    assert (
        git(repos.worktree, repos.env, "log", "-1", "--format=%s") == "chore(cf): stage leftovers"
    )
    assert git(repos.worktree, repos.env, "status", "--porcelain") == ""


def test_commit_leftovers_on_a_clean_worktree_commits_nothing(
    repos: Repos, client: GitClient, caplog: pytest.LogCaptureFixture
) -> None:
    head_before = git(repos.worktree, repos.env, "rev-parse", "HEAD")

    with caplog.at_level(logging.INFO, logger="code_factory"):
        made_commit = client.commit_leftovers(repos.worktree, "chore(cf): stage leftovers")

    assert made_commit is False
    assert git(repos.worktree, repos.env, "rev-parse", "HEAD") == head_before
    assert "no leftovers to commit" in [r.getMessage() for r in caplog.records]


def test_commit_leftovers_treats_a_dash_message_as_text(repos: Repos, client: GitClient) -> None:
    (repos.worktree / "new.txt").write_text("new\n", encoding="utf-8")

    client.commit_leftovers(repos.worktree, "-m dash first")

    assert git(repos.worktree, repos.env, "log", "-1", "--format=%s") == "-m dash first"


def test_commit_leftovers_fails_loudly_when_a_commit_hook_rejects(
    repos: Repos, client: GitClient
) -> None:
    hook = write_script(
        repos.checkout / ".git" / "hooks" / "pre-commit", "echo hook says no >&2\nexit 1"
    )
    assert hook.exists()
    (repos.worktree / "new.txt").write_text("new\n", encoding="utf-8")

    with pytest.raises(SourceControlError, match="hook says no"):
        client.commit_leftovers(repos.worktree, "chore(cf): stage leftovers")


@pytest.mark.parametrize("subcommand", ["add -A", "status --porcelain"])
def test_commit_leftovers_surfaces_a_failing_git_step(
    repos: Repos, tmp_path: Path, subcommand: str
) -> None:
    broken = failing_git(repos.env, tmp_path, subcommand)

    with pytest.raises(SourceControlError, match=f"cannot {subcommand}"):
        broken.commit_leftovers(repos.worktree, "chore(cf): stage leftovers")


def test_exclude_scratch_adds_the_line_once(repos: Repos, client: GitClient) -> None:
    exclude = repos.checkout / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text("# keep me", encoding="utf-8")

    first = client.exclude_scratch(repos.worktree)
    second = client.exclude_scratch(repos.worktree)

    assert (first, second) == (True, False)
    assert exclude.read_text(encoding="utf-8").splitlines() == ["# keep me", SCRATCH_EXCLUDE]


def test_exclude_scratch_surfaces_a_failing_rev_parse(repos: Repos, tmp_path: Path) -> None:
    broken = failing_git(repos.env, tmp_path, "rev-parse")

    with pytest.raises(SourceControlError, match="cannot rev-parse"):
        broken.exclude_scratch(repos.worktree)


def test_commit_leftovers_skips_the_scratch_dir(repos: Repos, client: GitClient) -> None:
    spec = repos.worktree / ".code-factory" / "T-1" / "spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text("spec\n", encoding="utf-8")
    (repos.worktree / "notes.txt").write_text("notes\n", encoding="utf-8")

    client.exclude_scratch(repos.worktree)
    client.commit_leftovers(repos.worktree, "chore(cf): stage leftovers")

    assert git(repos.worktree, repos.env, "show", "--name-only", "--format=", "HEAD") == "notes.txt"
    assert spec.is_file()


def test_leftover_paths_lists_untracked_and_modified_but_not_scratch(
    repos: Repos, client: GitClient
) -> None:
    client.exclude_scratch(repos.worktree)
    plan = repos.worktree / ".code-factory" / "T-1" / "plan.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("plan\n", encoding="utf-8")
    (repos.worktree / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (repos.worktree / "a.txt").write_text("changed\n", encoding="utf-8")

    assert client.leftover_paths(repos.worktree) == (".env", "a.txt")


def test_leftover_paths_of_a_clean_worktree_is_empty(repos: Repos, client: GitClient) -> None:
    assert client.leftover_paths(repos.worktree) == ()


def test_leftover_paths_reports_a_rename_by_its_new_path(repos: Repos, client: GitClient) -> None:
    git(repos.worktree, repos.env, "mv", "a.txt", "b.txt")

    assert client.leftover_paths(repos.worktree) == ("b.txt",)


def test_leftover_paths_surfaces_a_failing_status(repos: Repos, tmp_path: Path) -> None:
    broken = failing_git(repos.env, tmp_path, "status")

    with pytest.raises(SourceControlError, match="cannot status"):
        broken.leftover_paths(repos.worktree)


def remote_branches(repos: Repos) -> str:
    return git(repos.checkout, repos.env, "ls-remote", "--heads", "origin", BRANCH)


def heads_snapshot(repos: Repos) -> tuple[str, str]:
    local = git(
        repos.checkout,
        repos.env,
        "for-each-ref",
        "--format=%(refname) %(objectname)",
        "refs/heads",
    )
    remote = git(repos.checkout, repos.env, "ls-remote", "--heads", "origin")
    return local, remote


INVALID_BRANCHES = [
    "main",
    "HEAD:refs/heads/main",
    "cf/a:b",
    "cf/a..b",
    "cf/a b",
    "cf/a/",
    "cf/",
    "refs/heads/cf/a",
    "cf/a.lock",
]


def test_push_creates_the_remote_branch_then_accepts_an_amended_history(
    repos: Repos, client: GitClient
) -> None:
    commit_file(repos.worktree, repos.env, "b.txt", "branch\n", "feat: branch work")

    client.push(repos.worktree, BRANCH)
    assert BRANCH in remote_branches(repos)

    git(repos.worktree, repos.env, "commit", "--amend", "--message", "feat: amended")
    client.push(repos.worktree, BRANCH)
    assert remote_branches(repos).split()[0] == git(repos.worktree, repos.env, "rev-parse", "HEAD")


def test_push_with_a_lost_lease_raises_push_rejected(
    repos: Repos, client: GitClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    commit_file(repos.worktree, repos.env, "b.txt", "branch\n", "feat: branch work")
    client.push(repos.worktree, BRANCH)
    other = tmp_path / "other"
    git(tmp_path, repos.env, "clone", "--branch", BRANCH, str(repos.origin), str(other))
    commit_file(other, repos.env, "x.txt", "someone else\n", "feat: someone else")
    git(other, repos.env, "push", "origin", BRANCH)
    git(repos.worktree, repos.env, "commit", "--amend", "--message", "feat: amended")
    remote_before = remote_branches(repos)

    caplog.set_level(logging.INFO, logger="code_factory")
    with pytest.raises(PushRejected) as raised:
        client.push(repos.worktree, BRANCH)

    assert raised.value.branch == BRANCH
    assert remote_branches(repos) == remote_before
    rejected = [r for r in caplog.records if r.getMessage() == "push rejected"]
    assert [vars(r)["branch"] for r in rejected] == [BRANCH]


def test_push_rejects_an_option_like_branch_before_running_git(
    repos: Repos, client: GitClient
) -> None:
    with pytest.raises(SourceControlError, match="invalid branch"):
        client.push(repos.worktree, "-x")


@pytest.mark.parametrize("branch", INVALID_BRANCHES)
def test_push_refuses_a_non_factory_branch_and_leaves_the_remote_alone(
    repos: Repos, client: GitClient, branch: str
) -> None:
    commit_file(repos.worktree, repos.env, "b.txt", "branch\n", "feat: branch work")
    before = heads_snapshot(repos)

    with pytest.raises(SourceControlError, match="invalid branch"):
        client.push(repos.worktree, branch)

    assert heads_snapshot(repos) == before
    assert remote_branches(repos) == ""


def test_push_sends_an_explicit_refs_heads_refspec(repos: Repos, tmp_path: Path) -> None:
    script = write_script(
        tmp_path / "git-logging",
        'printf \'%s\\n\' "$*" >> "${0%/*}/git-argv.log"\nexec git "$@"\n',
    )
    logging_client = GitClient((str(script),), env=repos.env, timeout_seconds=30)
    commit_file(repos.worktree, repos.env, "b.txt", "branch\n", "feat: branch work")

    logging_client.push(repos.worktree, BRANCH)

    logged = (tmp_path / "git-argv.log").read_text(encoding="utf-8").splitlines()
    pushes = [line for line in logged if " push " in line]
    assert pushes == [
        f"-C {repos.worktree} push --force-with-lease origin "
        f"refs/heads/{BRANCH}:refs/heads/{BRANCH}"
    ]
    assert remote_branches(repos).split()[0] == git(repos.worktree, repos.env, "rev-parse", "HEAD")


def test_push_of_an_unknown_branch_is_a_plain_git_error(repos: Repos, client: GitClient) -> None:
    with pytest.raises(SourceControlError) as raised:
        client.push(repos.worktree, "cf/no-such-branch")

    assert not isinstance(raised.value, PushRejected)


def test_clean_up_removes_worktree_local_branch_and_remote_branch(
    repos: Repos, client: GitClient
) -> None:
    commit_file(repos.worktree, repos.env, "b.txt", "branch\n", "feat: branch work")
    client.push(repos.worktree, BRANCH)

    client.clean_up(repos.checkout, repos.worktree, BRANCH)

    assert not repos.worktree.exists()
    assert git(repos.checkout, repos.env, "branch", "--list", BRANCH) == ""
    assert remote_branches(repos) == ""


def test_clean_up_twice_succeeds(repos: Repos, client: GitClient) -> None:
    client.push(repos.worktree, BRANCH)
    client.clean_up(repos.checkout, repos.worktree, BRANCH)

    client.clean_up(repos.checkout, repos.worktree, BRANCH)

    assert remote_branches(repos) == ""


def test_clean_up_after_another_cleaner_deleted_the_worktree_directory(
    repos: Repos, client: GitClient
) -> None:
    client.push(repos.worktree, BRANCH)
    shutil.rmtree(repos.worktree)

    client.clean_up(repos.checkout, repos.worktree, BRANCH)

    assert str(repos.worktree) not in git(repos.checkout, repos.env, "worktree", "list")
    assert git(repos.checkout, repos.env, "branch", "--list", BRANCH) == ""


def test_clean_up_of_a_never_pushed_branch_tolerates_the_missing_remote_branch(
    repos: Repos, client: GitClient
) -> None:
    client.clean_up(repos.checkout, repos.worktree, BRANCH)

    assert not repos.worktree.exists()
    assert git(repos.checkout, repos.env, "branch", "--list", BRANCH) == ""


OTHER_BRANCH = "cf/T-0002"


def add_worktree(repos: Repos, name: str, *args: str) -> Path:
    path = repos.checkout.parent / name
    git(repos.checkout, repos.env, "worktree", "add", *args, str(path), "main")
    return path


def test_clean_up_refuses_a_worktree_checked_out_on_another_branch(
    repos: Repos, client: GitClient
) -> None:
    other = add_worktree(repos, "other-wt", "-b", OTHER_BRANCH)

    with pytest.raises(SourceControlError, match=OTHER_BRANCH) as raised:
        client.clean_up(repos.checkout, other, BRANCH)

    assert BRANCH in str(raised.value)
    assert other.exists()
    assert repos.worktree.exists()
    assert git(repos.checkout, repos.env, "branch", "--list", BRANCH, OTHER_BRANCH).count("cf") == 2


def test_clean_up_refuses_the_main_worktree(repos: Repos, client: GitClient) -> None:
    with pytest.raises(SourceControlError, match="main worktree"):
        client.clean_up(repos.checkout, repos.checkout, BRANCH)

    assert (repos.checkout / "a.txt").exists()
    assert git(repos.checkout, repos.env, "branch", "--list", BRANCH) != ""


def test_clean_up_refuses_a_worktree_with_a_detached_head(repos: Repos, client: GitClient) -> None:
    detached = add_worktree(repos, "detached-wt", "--detach")

    with pytest.raises(SourceControlError, match="detached"):
        client.clean_up(repos.checkout, detached, BRANCH)

    assert detached.exists()


def test_clean_up_never_removes_a_directory_git_does_not_know_as_a_worktree(
    repos: Repos, client: GitClient, tmp_path: Path
) -> None:
    stranger = tmp_path / "stranger"
    stranger.mkdir()
    (stranger / "keep.txt").write_text("keep\n", encoding="utf-8")

    with pytest.raises(SourceControlError, match="not a registered worktree"):
        client.clean_up(repos.checkout, stranger, BRANCH)

    assert (stranger / "keep.txt").exists()
    assert repos.worktree.exists()


def warning_paths(caplog: pytest.LogCaptureFixture, message: str) -> list[str]:
    return [
        vars(r)["path"]
        for r in caplog.records
        if r.getMessage() == message and r.levelno == logging.WARNING
    ]


def test_clean_up_refuses_an_unregistered_directory_and_keeps_both_branches(
    repos: Repos, client: GitClient, caplog: pytest.LogCaptureFixture
) -> None:
    client.push(repos.worktree, BRANCH)
    git(repos.checkout, repos.env, "worktree", "remove", "--force", str(repos.worktree))
    repos.worktree.mkdir()
    (repos.worktree / "keep.txt").write_text("keep\n", encoding="utf-8")

    with (
        caplog.at_level(logging.INFO, logger="code_factory"),
        pytest.raises(SourceControlError, match="not a registered worktree"),
    ):
        client.clean_up(repos.checkout, repos.worktree, BRANCH)

    assert (repos.worktree / "keep.txt").exists()
    assert git(repos.checkout, repos.env, "branch", "--list", BRANCH) != ""
    assert remote_branches(repos) != ""
    assert "task git state removed" not in [r.getMessage() for r in caplog.records]
    assert warning_paths(caplog, "worktree path is not a registered worktree") == [
        str(repos.worktree)
    ]


def test_clean_up_refuses_when_worktree_remove_leaves_the_directory(
    repos: Repos, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    broken = faking_worktree_remove(repos.env, tmp_path, "", 0)

    with (
        caplog.at_level(logging.INFO, logger="code_factory"),
        pytest.raises(SourceControlError, match="still present"),
    ):
        broken.clean_up(repos.checkout, repos.worktree, BRANCH)

    assert repos.worktree.exists()
    assert git(repos.checkout, repos.env, "branch", "--list", BRANCH) != ""
    assert "task git state removed" not in [r.getMessage() for r in caplog.records]
    assert warning_paths(caplog, "worktree still present after removal") == [str(repos.worktree)]


def test_clean_up_refuses_a_not_a_working_tree_reply_while_the_directory_exists(
    repos: Repos, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    broken = faking_worktree_remove(
        repos.env, tmp_path, f"fatal: '{repos.worktree}' is not a working tree", 128
    )

    with (
        caplog.at_level(logging.INFO, logger="code_factory"),
        pytest.raises(SourceControlError, match="still present"),
    ):
        broken.clean_up(repos.checkout, repos.worktree, BRANCH)

    assert repos.worktree.exists()
    assert git(repos.checkout, repos.env, "branch", "--list", BRANCH) != ""
    assert "task git state removed" not in [r.getMessage() for r in caplog.records]
    assert warning_paths(caplog, "worktree still present after removal") == [str(repos.worktree)]


def test_clean_up_does_not_treat_no_such_file_as_gone(
    repos: Repos, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    broken = faking_worktree_remove(
        repos.env,
        tmp_path,
        f"fatal: cannot change to '{repos.worktree}': No such file or directory",
        128,
    )

    with (
        caplog.at_level(logging.INFO, logger="code_factory"),
        pytest.raises(SourceControlError, match="worktree remove"),
    ):
        broken.clean_up(repos.checkout, repos.worktree, BRANCH)

    assert repos.worktree.exists()
    assert "git state already gone" not in [r.getMessage() for r in caplog.records]


def test_clean_up_of_a_worktree_removed_earlier_still_deletes_both_branches(
    repos: Repos, client: GitClient, caplog: pytest.LogCaptureFixture
) -> None:
    client.push(repos.worktree, BRANCH)
    git(repos.checkout, repos.env, "worktree", "remove", "--force", str(repos.worktree))

    with caplog.at_level(logging.INFO, logger="code_factory"):
        client.clean_up(repos.checkout, repos.worktree, BRANCH)

    assert git(repos.checkout, repos.env, "branch", "--list", BRANCH) == ""
    assert remote_branches(repos) == ""
    assert "worktree already gone" in [r.getMessage() for r in caplog.records]


def test_clean_up_finds_a_worktree_through_a_symlinked_path(
    repos: Repos, client: GitClient, tmp_path: Path
) -> None:
    link = tmp_path / "wt-link"
    link.symlink_to(repos.worktree)

    client.clean_up(repos.checkout, link, BRANCH)

    assert not repos.worktree.exists()


def test_push_refuses_when_the_worktree_head_is_on_another_branch(
    repos: Repos, client: GitClient
) -> None:
    other = add_worktree(repos, "other-wt", "-b", OTHER_BRANCH)

    with pytest.raises(SourceControlError, match=OTHER_BRANCH):
        client.push(other, BRANCH)

    assert remote_branches(repos) == ""


def test_push_refuses_a_detached_head(repos: Repos, client: GitClient) -> None:
    detached = add_worktree(repos, "detached-wt", "--detach")

    with pytest.raises(SourceControlError, match="detached"):
        client.push(detached, BRANCH)

    assert remote_branches(repos) == ""


def test_push_of_the_base_branch_from_a_task_worktree_is_refused(
    repos: Repos, client: GitClient
) -> None:
    commit_file(repos.worktree, repos.env, "b.txt", "branch\n", "feat: branch work")

    with pytest.raises(SourceControlError, match="main"):
        client.push(repos.worktree, "main")

    assert "b.txt" not in git(repos.checkout, repos.env, "ls-tree", "--name-only", "origin/main")


@pytest.mark.parametrize(
    "subcommand", ["worktree remove", "worktree prune", "branch -D", "push origin --delete"]
)
def test_clean_up_raises_on_any_other_failure(
    repos: Repos, tmp_path: Path, subcommand: str
) -> None:
    broken = failing_git(repos.env, tmp_path, subcommand)

    with pytest.raises(SourceControlError, match=f"cannot {subcommand}"):
        broken.clean_up(repos.checkout, repos.worktree, BRANCH)


def test_clean_up_rejects_an_option_like_branch_before_running_git(
    repos: Repos, client: GitClient
) -> None:
    with pytest.raises(SourceControlError, match="invalid branch"):
        client.clean_up(repos.checkout, repos.worktree, "-D")

    assert repos.worktree.exists()


@pytest.mark.parametrize("branch", INVALID_BRANCHES)
def test_clean_up_refuses_a_non_factory_branch_and_deletes_nothing(
    repos: Repos, client: GitClient, branch: str
) -> None:
    client.push(repos.worktree, BRANCH)
    before = heads_snapshot(repos)

    with pytest.raises(SourceControlError, match="invalid branch"):
        client.clean_up(repos.checkout, repos.worktree, branch)

    assert repos.worktree.exists()
    assert heads_snapshot(repos) == before


def test_clean_up_of_main_through_an_unregistered_path_keeps_main(
    repos: Repos, client: GitClient
) -> None:
    client.push(repos.worktree, BRANCH)
    before = heads_snapshot(repos)

    with pytest.raises(SourceControlError, match="invalid branch"):
        client.clean_up(repos.checkout, repos.checkout.parent / "gone", "main")

    assert git(repos.checkout, repos.env, "branch", "--list", "main") != ""
    assert git(repos.checkout, repos.env, "ls-remote", "--heads", "origin", "main") != ""
    assert heads_snapshot(repos) == before


def test_from_environ_passes_only_path_home_and_non_interactive_git_settings(
    tmp_path: Path,
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_script(bin_dir / "git", 'env > "${0%/*}/child.env"')
    client = GitClient.from_environ(
        {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "HOME": "/home/factory",
            "GH_TOKEN": "SECRET-GIT-0002",
            "LANG": "ru_RU.UTF-8",
        }
    )

    client.abort_rebase(tmp_path)

    child_env = dict(
        line.split("=", 1)
        for line in (bin_dir / "child.env").read_text(encoding="utf-8").splitlines()
        if "=" in line
    )
    assert child_env["HOME"] == "/home/factory"
    assert child_env["GIT_TERMINAL_PROMPT"] == "0"
    assert child_env["GIT_EDITOR"] == "true"
    assert "PATH" in child_env
    assert "GH_TOKEN" not in child_env
    assert "LANG" not in child_env


def test_from_environ_redacts_secret_environment_values(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    make_stub(bin_dir, "git", stderr="fatal: bad token SECRET-GIT-0003", exit_code=128)
    client = GitClient.from_environ(
        {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "GH_TOKEN": "SECRET-GIT-0003"}
    )

    with pytest.raises(SourceControlError) as raised:
        client.push(tmp_path, BRANCH)

    assert "SECRET-GIT-0003" not in str(raised.value)
    assert "***" in str(raised.value)


def push_operation(client: GitClient, tmp_path: Path) -> None:
    client.push(tmp_path, BRANCH)


def clean_up_operation(client: GitClient, tmp_path: Path) -> None:
    client.clean_up(tmp_path, tmp_path / "wt", BRANCH)


@pytest.mark.parametrize("operation", [push_operation, clean_up_operation])
def test_git_errors_redact_known_secrets(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    operation: Callable[[GitClient, Path], None],
) -> None:
    stub = make_stub(
        tmp_path / "bin",
        "git",
        stderr="fatal: could not read from https://x:SECRET-GIT-0001@host/r.git",
        exit_code=128,
    )
    client = GitClient(
        (str(stub.script),), env=stub_env(), timeout_seconds=5, secrets=("SECRET-GIT-0001",)
    )
    caplog.set_level(logging.INFO)

    with pytest.raises(SourceControlError) as raised:
        operation(client, tmp_path)

    assert "***" in str(raised.value)
    assert_secret_absent(
        "SECRET-GIT-0001",
        texts=[str(raised.value)],
        records=caplog.records,
        root=tmp_path / "store",
    )


def test_fetch_base_returns_the_sha_the_remote_base_moved_to(
    repos: Repos, client: GitClient, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    git(tmp_path, repos.env, "clone", str(repos.origin), str(other))
    commit_file(other, repos.env, "c.txt", "moved\n", "feat: base moved")
    git(other, repos.env, "push", "origin", "main")
    expected = git(other, repos.env, "rev-parse", "HEAD")

    assert client.fetch_base(repos.worktree, "main") == expected


def test_fetch_base_of_an_unknown_ref_is_a_source_control_error(
    repos: Repos, client: GitClient
) -> None:
    with pytest.raises(SourceControlError, match=r"^git fetch failed:"):
        client.fetch_base(repos.worktree, "no-such-ref")


def test_fetch_base_rejects_an_option_like_ref_before_running_git(
    repos: Repos, client: GitClient
) -> None:
    with pytest.raises(SourceControlError, match="invalid ref"):
        client.fetch_base(repos.worktree, "--upload-pack=x")


def test_git_client_is_structurally_a_source_control() -> None:
    source_control: SourceControl = GitClient.from_environ({"PATH": os.environ["PATH"]})

    assert isinstance(source_control, GitClient)


def test_a_file_committed_locally_but_not_pushed_is_absent_at_the_fetched_sha(
    repos: Repos, client: GitClient
) -> None:
    commit_file(repos.checkout, repos.env, "local-only.md", "# Local\n", "docs: local only")

    sha = client.fetch_base(repos.checkout, "main")

    assert client.list_files_at_ref(repos.checkout, sha, "*.md") == []
    with pytest.raises(SourceControlError, match=r"^git show failed:"):
        client.read_file_at_ref(repos.checkout, sha, "local-only.md")


def test_list_and_read_at_a_ref_reject_an_option_like_ref_before_running_git(
    repos: Repos, client: GitClient
) -> None:
    with pytest.raises(SourceControlError, match="invalid ref"):
        client.list_files_at_ref(repos.checkout, "--upload-pack=x", "*.md")
    with pytest.raises(SourceControlError, match="invalid ref"):
        client.read_file_at_ref(repos.checkout, "--upload-pack=x", "a.txt")


@pytest.mark.parametrize("path", ["", "/etc/passwd"])
def test_read_at_a_ref_rejects_an_empty_or_absolute_path(
    repos: Repos, client: GitClient, path: str
) -> None:
    sha = client.fetch_base(repos.checkout, "main")

    with pytest.raises(SourceControlError, match="invalid path"):
        client.read_file_at_ref(repos.checkout, sha, path)


def test_listing_an_unknown_ref_is_a_source_control_error(repos: Repos, client: GitClient) -> None:
    with pytest.raises(SourceControlError, match=r"^git ls-tree failed:"):
        client.list_files_at_ref(repos.checkout, "no-such-ref", "*.md")


def test_diff_stat_counts_files_lines_and_a_binary_file_against_the_base(
    repos: Repos, client: GitClient
) -> None:
    base = git(repos.worktree, repos.env, "rev-parse", "HEAD")
    commit_file(repos.worktree, repos.env, "a.txt", "one\nx\ny\nz\n", "feat: edit text")
    (repos.worktree / "blob.bin").write_bytes(b"\x00\x01\x02binary")
    git(repos.worktree, repos.env, "add", "blob.bin")
    git(repos.worktree, repos.env, "commit", "--message", "feat: add binary")

    assert client.diff_stat(repos.worktree, base) == DiffStat(files=2, added=3, removed=1)


def test_diff_stat_of_an_untouched_branch_is_empty(repos: Repos, client: GitClient) -> None:
    base = git(repos.worktree, repos.env, "rev-parse", "HEAD")

    assert client.diff_stat(repos.worktree, base) == DiffStat(files=0, added=0, removed=0)


def test_diff_stat_ignores_what_the_base_gained_after_the_branch_left_it(
    repos: Repos, client: GitClient
) -> None:
    commit_file(repos.worktree, repos.env, "b.txt", "branch\n", "feat: branch work")
    commit_file(repos.checkout, repos.env, "c.txt", "main\n", "feat: main work")

    assert client.diff_stat(repos.worktree, "main") == DiffStat(files=1, added=1, removed=0)


def test_diff_stat_of_an_unknown_sha_is_a_source_control_error(
    repos: Repos, client: GitClient
) -> None:
    with pytest.raises(SourceControlError, match=r"^git diff failed:"):
        client.diff_stat(repos.worktree, "0" * 40)


def test_diff_stat_rejects_an_option_like_base_before_running_git(
    repos: Repos, client: GitClient
) -> None:
    with pytest.raises(SourceControlError, match="invalid ref"):
        client.diff_stat(repos.worktree, "--output=x")


def test_changed_files_lists_added_and_modified_paths_but_not_untouched_ones(
    repos: Repos, client: GitClient
) -> None:
    commit_file(repos.worktree, repos.env, "keep.txt", "keep\n", "chore: keep")
    base = git(repos.worktree, repos.env, "rev-parse", "HEAD")
    commit_file(repos.worktree, repos.env, "a.txt", "one\nchanged\n", "feat: edit")
    (repos.worktree / "tests").mkdir()
    commit_file(repos.worktree, repos.env, "tests/e2e.py", "pass\n", "test: add")

    assert sorted(client.changed_files(repos.worktree, base)) == ["a.txt", "tests/e2e.py"]


def test_changed_files_of_an_untouched_branch_is_empty(repos: Repos, client: GitClient) -> None:
    base = git(repos.worktree, repos.env, "rev-parse", "HEAD")

    assert client.changed_files(repos.worktree, base) == []


def test_changed_files_names_a_renamed_file_by_its_new_path_only(
    repos: Repos, client: GitClient
) -> None:
    base = git(repos.worktree, repos.env, "rev-parse", "HEAD")
    git(repos.worktree, repos.env, "mv", "a.txt", "renamed.txt")
    git(repos.worktree, repos.env, "commit", "--message", "refactor: rename")

    assert client.changed_files(repos.worktree, base) == ["renamed.txt"]


def test_changed_files_leaves_out_a_deleted_file(repos: Repos, client: GitClient) -> None:
    base = git(repos.worktree, repos.env, "rev-parse", "HEAD")
    git(repos.worktree, repos.env, "rm", "a.txt")
    git(repos.worktree, repos.env, "commit", "--message", "chore: delete")
    commit_file(repos.worktree, repos.env, "b.txt", "b\n", "feat: add")

    assert client.changed_files(repos.worktree, base) == ["b.txt"]


def test_changed_files_returns_unusual_names_unquoted(repos: Repos, client: GitClient) -> None:
    base = git(repos.worktree, repos.env, "rev-parse", "HEAD")
    commit_file(repos.worktree, repos.env, "sp ace-é.txt", "x\n", "feat: odd name")

    assert client.changed_files(repos.worktree, base) == ["sp ace-é.txt"]


def test_changed_files_ignores_what_the_base_gained_after_the_branch_left_it(
    repos: Repos, client: GitClient
) -> None:
    commit_file(repos.worktree, repos.env, "b.txt", "branch\n", "feat: branch work")
    commit_file(repos.checkout, repos.env, "c.txt", "main\n", "feat: main work")

    assert client.changed_files(repos.worktree, "main") == ["b.txt"]


def test_changed_files_of_an_unknown_sha_is_a_source_control_error(
    repos: Repos, client: GitClient
) -> None:
    with pytest.raises(SourceControlError, match=r"^git diff failed:"):
        client.changed_files(repos.worktree, "0" * 40)


def test_changed_files_rejects_an_option_like_base_before_running_git(
    repos: Repos, client: GitClient
) -> None:
    with pytest.raises(SourceControlError, match="invalid ref"):
        client.changed_files(repos.worktree, "--output=x")


def test_a_git_binary_that_cannot_start_is_a_source_control_error(repos: Repos) -> None:
    missing = GitClient((str(repos.worktree / "no-such-git"),), env=repos.env, timeout_seconds=30)

    with pytest.raises(SourceControlError, match="cannot start no-such-git"):
        missing.diff_stat(repos.worktree, "main")


def test_a_stale_index_lock_raises_stale_lock_error_and_keeps_the_file(
    repos: Repos, client: GitClient, caplog: pytest.LogCaptureFixture
) -> None:
    lock = repos.worktree / git(repos.worktree, repos.env, "rev-parse", "--git-path", "index.lock")
    lock.touch()
    (repos.worktree / "new.txt").write_text("x\n", encoding="utf-8")

    with caplog.at_level(logging.WARNING), pytest.raises(StaleLockError) as raised:
        client.commit_leftovers(repos.worktree, "chore: leftovers")

    assert isinstance(raised.value, SourceControlError)
    assert Path(raised.value.lock_path).resolve() == lock.resolve()
    assert raised.value.operation == "git add"
    assert lock.exists()
    assert "git lock file left behind" in [r.getMessage() for r in caplog.records]


def test_a_stale_lock_on_push_raises_stale_lock_error(repos: Repos, tmp_path: Path) -> None:
    lock_path = "/x/.git/refs/heads/b.lock"
    script = write_script(
        tmp_path / "git-push-locked",
        f'case "$*" in *" push "*) '
        f"echo \"fatal: Unable to create '{lock_path}': File exists.\" >&2; exit 128;; esac\n"
        'exec git "$@"',
    )
    client = GitClient((str(script),), env=repos.env, timeout_seconds=30)

    with pytest.raises(StaleLockError) as raised:
        client.push(repos.worktree, BRANCH)

    assert raised.value.lock_path == lock_path
    assert raised.value.operation == "git push"


def merge_feature(repos: Repos, name: str, path: str) -> str:
    git(repos.checkout, repos.env, "checkout", "-q", "-b", name)
    (repos.checkout / path).parent.mkdir(parents=True, exist_ok=True)
    commit_file(repos.checkout, repos.env, path, f"{name}\n", f"feat: {name}")
    git(repos.checkout, repos.env, "checkout", "-q", "main")
    git(repos.checkout, repos.env, "merge", "-q", "--no-ff", name, "--message", f"merge {name}")
    git(repos.checkout, repos.env, "push", "-q", "origin", "main")
    return git(repos.checkout, repos.env, "rev-parse", "HEAD")


def test_commits_missing_from_lists_only_merges_that_touch_runner_paths(
    repos: Repos, client: GitClient
) -> None:
    running = git(repos.checkout, repos.env, "rev-parse", "HEAD")
    merge_feature(repos, "docs", "docs/note.md")
    runner_merge = merge_feature(repos, "fix", "src/code_factory/fix.py")
    history: RunnerHistory = client

    commits = history.commits_missing_from(repos.checkout, running, "main")

    assert [commit.sha for commit in commits] == [runner_merge]
    assert commits[0].landed_at.tzinfo is not None


def test_commits_missing_from_is_empty_when_the_runner_is_current(
    repos: Repos, client: GitClient
) -> None:
    merge_feature(repos, "fix", "uv.lock")
    running = git(repos.checkout, repos.env, "rev-parse", "HEAD")

    assert client.commits_missing_from(repos.checkout, running, "main") == []


def test_commits_missing_from_raises_unknown_commit_for_a_foreign_sha(
    repos: Repos, client: GitClient
) -> None:
    with pytest.raises(UnknownCommit):
        client.commits_missing_from(repos.checkout, "f" * 40, "main")


def test_commits_missing_from_raises_when_the_remote_is_unreachable(
    repos: Repos, client: GitClient
) -> None:
    running = git(repos.checkout, repos.env, "rev-parse", "HEAD")
    git(repos.checkout, repos.env, "remote", "set-url", "origin", str(repos.origin) + "-gone")

    with pytest.raises(SourceControlError) as raised:
        client.commits_missing_from(repos.checkout, running, "main")

    assert not isinstance(raised.value, UnknownCommit)
    assert raised.value.operation == "git fetch"


def test_commits_missing_from_refuses_a_sha_that_is_not_a_full_hex_sha(
    repos: Repos, client: GitClient
) -> None:
    with pytest.raises(SourceControlError):
        client.commits_missing_from(repos.checkout, "--all", "main")


STATE = "STATE.md"
RESTORE_MESSAGE = "chore(cf): keep base-owned paths at base"


def branch_off(repos: Repos, branch: str) -> Path:
    worktree = repos.worktree.parent / branch.replace("/", "-")
    git(repos.checkout, repos.env, "worktree", "add", "-b", branch, str(worktree), "main")
    return worktree


def test_restore_paths_puts_a_changed_path_back_to_the_base_version(
    repos: Repos, client: GitClient
) -> None:
    commit_file(repos.checkout, repos.env, STATE, "base state\n", "docs: state")
    base = git(repos.checkout, repos.env, "rev-parse", "HEAD")
    git(repos.worktree, repos.env, "reset", "--hard", base)
    commit_file(repos.worktree, repos.env, STATE, "task state\n", "docs: task state")
    commit_file(repos.worktree, repos.env, "a.txt", "task\n", "feat: task")

    made_commit = client.restore_paths(repos.worktree, base, [STATE], RESTORE_MESSAGE)

    assert made_commit is True
    assert git(repos.worktree, repos.env, "log", "-1", "--format=%s") == RESTORE_MESSAGE
    assert git(repos.worktree, repos.env, "diff", "--name-only", base, "HEAD") == "a.txt"
    assert git(repos.worktree, repos.env, "status", "--porcelain") == ""


def test_restore_paths_removes_a_path_the_base_does_not_have(
    repos: Repos, client: GitClient
) -> None:
    base = git(repos.worktree, repos.env, "rev-parse", "HEAD")
    commit_file(repos.worktree, repos.env, STATE, "task state\n", "docs: task state")

    made_commit = client.restore_paths(repos.worktree, base, [STATE], RESTORE_MESSAGE)

    assert made_commit is True
    assert not (repos.worktree / STATE).exists()
    assert git(repos.worktree, repos.env, "diff", "--name-only", base, "HEAD") == ""


def test_restore_paths_commits_only_the_named_paths(repos: Repos, client: GitClient) -> None:
    base = git(repos.worktree, repos.env, "rev-parse", "HEAD")
    commit_file(repos.worktree, repos.env, STATE, "task state\n", "docs: task state")
    (repos.worktree / "a.txt").write_text("staged elsewhere\n", encoding="utf-8")
    git(repos.worktree, repos.env, "add", "a.txt")

    client.restore_paths(repos.worktree, base, [STATE], RESTORE_MESSAGE)

    assert git(repos.worktree, repos.env, "show", "--name-only", "--format=", "HEAD") == STATE
    assert git(repos.worktree, repos.env, "diff", "--cached", "--name-only") == "a.txt"


def test_restore_paths_with_nothing_to_restore_commits_nothing(
    repos: Repos, client: GitClient, caplog: pytest.LogCaptureFixture
) -> None:
    head = git(repos.worktree, repos.env, "rev-parse", "HEAD")

    with caplog.at_level(logging.INFO, logger="code_factory"):
        made_commit = client.restore_paths(repos.worktree, head, [STATE, "a.txt"], RESTORE_MESSAGE)

    assert made_commit is False
    assert git(repos.worktree, repos.env, "rev-parse", "HEAD") == head
    assert "paths already match base" in [r.getMessage() for r in caplog.records]


def test_restore_paths_with_no_paths_runs_no_git(tmp_path: Path) -> None:
    client = GitClient(("false",), env={}, timeout_seconds=30)

    assert client.restore_paths(tmp_path, "base", [], RESTORE_MESSAGE) is False


def test_restore_paths_refuses_an_option_shaped_ref(repos: Repos, client: GitClient) -> None:
    with pytest.raises(SourceControlError, match="invalid ref"):
        client.restore_paths(repos.worktree, "--orphan", [STATE], RESTORE_MESSAGE)


@pytest.mark.parametrize("subcommand", ["restore", "diff --cached", "commit"])
def test_restore_paths_surfaces_a_failing_git_step(
    repos: Repos, tmp_path: Path, subcommand: str
) -> None:
    commit_file(repos.checkout, repos.env, STATE, "base state\n", "docs: state")
    base = git(repos.checkout, repos.env, "rev-parse", "HEAD")
    git(repos.worktree, repos.env, "reset", "--hard", base)
    commit_file(repos.worktree, repos.env, STATE, "task state\n", "docs: task state")
    # exit 1 from diff --quiet means "changed", so the fake fails like a real git error
    script = write_script(
        tmp_path / "git-fails-128",
        f'case "$*" in *"{subcommand}"*) echo "fatal: cannot {subcommand}" >&2; exit 128;; esac\n'
        'exec git "$@"',
    )
    broken = GitClient((str(script),), env=repos.env, timeout_seconds=30)

    with pytest.raises(SourceControlError, match=f"cannot {subcommand}"):
        broken.restore_paths(repos.worktree, base, [STATE], RESTORE_MESSAGE)


def test_restore_paths_handles_a_nested_path_present_and_absent_at_base(
    repos: Repos, client: GitClient
) -> None:
    nested = ".planning/STATE.md"
    (repos.checkout / ".planning").mkdir()
    commit_file(repos.checkout, repos.env, nested, "base state\n", "docs: state")
    base = git(repos.checkout, repos.env, "rev-parse", "HEAD")
    git(repos.worktree, repos.env, "reset", "--hard", base)
    commit_file(repos.worktree, repos.env, nested, "task state\n", "docs: task state")
    commit_file(repos.worktree, repos.env, ".planning/NEW.md", "task\n", "docs: new")

    client.restore_paths(repos.worktree, base, [nested, ".planning/NEW.md"], RESTORE_MESSAGE)

    assert (repos.worktree / nested).read_text(encoding="utf-8") == "base state\n"
    assert not (repos.worktree / ".planning/NEW.md").exists()


def test_restore_paths_refuses_when_the_base_lookup_fails_and_keeps_the_path(
    repos: Repos, tmp_path: Path
) -> None:
    commit_file(repos.checkout, repos.env, STATE, "base state\n", "docs: state")
    base = git(repos.checkout, repos.env, "rev-parse", "HEAD")
    git(repos.worktree, repos.env, "reset", "--hard", base)
    commit_file(repos.worktree, repos.env, STATE, "task state\n", "docs: task state")
    head = git(repos.worktree, repos.env, "rev-parse", "HEAD")
    script = write_script(
        tmp_path / "git-lookup-unavailable",
        'case "$*" in *"cat-file"*|*"ls-tree"*)'
        ' echo "fatal: object unavailable" >&2; exit 128;; esac\n'
        'exec git "$@"',
    )
    broken = GitClient((str(script),), env=repos.env, timeout_seconds=30)

    with pytest.raises(SourceControlError, match="object unavailable"):
        broken.restore_paths(repos.worktree, base, [STATE], RESTORE_MESSAGE)

    assert (repos.worktree / STATE).read_text(encoding="utf-8") == "task state\n"
    assert git(repos.worktree, repos.env, "rev-parse", "HEAD") == head
    assert git(repos.worktree, repos.env, "status", "--porcelain") == ""


def test_restore_paths_refuses_a_base_ref_that_does_not_resolve(
    repos: Repos, client: GitClient
) -> None:
    commit_file(repos.worktree, repos.env, STATE, "task state\n", "docs: task state")
    head = git(repos.worktree, repos.env, "rev-parse", "HEAD")

    with pytest.raises(SourceControlError):
        client.restore_paths(repos.worktree, "f" * 40, [STATE], RESTORE_MESSAGE)

    assert (repos.worktree / STATE).read_text(encoding="utf-8") == "task state\n"
    assert git(repos.worktree, repos.env, "rev-parse", "HEAD") == head


def test_two_restored_branches_both_merge_after_main_moves(repos: Repos, client: GitClient) -> None:
    commit_file(repos.checkout, repos.env, STATE, "base state\n", "docs: state")
    base = git(repos.checkout, repos.env, "rev-parse", "HEAD")
    for index, branch in enumerate(("cf/T-0002", "cf/T-0003")):
        worktree = branch_off(repos, branch)
        commit_file(worktree, repos.env, STATE, f"state {index}\n", "docs: task state")
        commit_file(worktree, repos.env, f"task{index}.txt", "work\n", "feat: task")
        client.restore_paths(worktree, base, [STATE], RESTORE_MESSAGE)
    commit_file(repos.checkout, repos.env, STATE, "main moved\n", "docs: main state")

    git(repos.checkout, repos.env, "merge", "--no-ff", "--no-edit", "cf/T-0002")
    git(repos.checkout, repos.env, "merge", "--no-ff", "--no-edit", "cf/T-0003")

    assert (repos.checkout / STATE).read_text(encoding="utf-8") == "main moved\n"
    assert (repos.checkout / "task1.txt").exists()
