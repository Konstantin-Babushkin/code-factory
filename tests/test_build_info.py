import logging
import tarfile
from dataclasses import replace
from pathlib import Path

import pytest
from factories import fake_collaborators
from gitrepos import commit_file, git, make_repos
from tick_harness import SPEC, TASK_ID, Rig, rig_for

from code_factory.build_info import (
    RUNNER_SHA_FILE,
    installed_runner_sha,
    parse_runner_sha,
)
from code_factory.status import Status

REPO_ROOT = Path(__file__).parents[1]
SHA_PATH = Path("src") / "code_factory" / RUNNER_SHA_FILE
PLACEHOLDER = "$Format:%H$\n"
SOME_SHA = "0123456789abcdef0123456789abcdef01234567"


def archive_sha_file(tmp_path: Path) -> tuple[str, str]:
    (tmp_path / "repo").mkdir()
    repos = make_repos(tmp_path / "repo")
    (repos.checkout / SHA_PATH.parent).mkdir(parents=True)
    commit_file(
        repos.checkout,
        repos.env,
        ".gitattributes",
        (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8"),
        "chore: attributes",
    )
    commit_file(
        repos.checkout,
        repos.env,
        str(SHA_PATH),
        (REPO_ROOT / SHA_PATH).read_text(encoding="utf-8"),
        "chore: sha placeholder",
    )
    head = git(repos.checkout, repos.env, "rev-parse", "HEAD")
    archive = tmp_path / "runner.tar"
    git(repos.checkout, repos.env, "archive", "--format=tar", "-o", str(archive), head)
    extracted = tmp_path / "extracted"
    with tarfile.open(archive) as bundle:
        bundle.extractall(extracted, filter="data")
    return head, (extracted / SHA_PATH).read_text(encoding="utf-8")


def rig_pinned_to(tmp_path: Path, sha: str | None) -> Rig:
    rig = rig_for(tmp_path)
    rig.runner_sha = sha
    rig.seed("plan", artifacts={"spec": SPEC})
    return rig


def test_tracer_archived_sha_reaches_the_journal_and_the_transition_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    head, archived_text = archive_sha_file(tmp_path)
    pinned = parse_runner_sha(archived_text)
    assert pinned == head

    rig = rig_pinned_to(tmp_path / "rig", pinned)
    with caplog.at_level(logging.INFO):
        rig.tick()

    dispatch = rig.store.read_journal(TASK_ID)[-1]
    assert (dispatch.to_status, dispatch.reason) == (Status.RUNNING, "dispatch")
    assert dispatch.runner_sha == head
    transitions = [r for r in caplog.records if r.message == "task transition"]
    assert [getattr(r, "runner_sha", None) for r in transitions] == [head]


def test_tick_without_a_pinned_runner_writes_a_null_runner_sha(tmp_path: Path) -> None:
    rig = rig_pinned_to(tmp_path, None)

    rig.tick()

    assert rig.store.read_journal(TASK_ID)[-1].runner_sha is None


def test_collaborators_carry_no_runner_sha_unless_the_caller_sets_it() -> None:
    assert fake_collaborators().runner_sha is None
    assert replace(fake_collaborators(), runner_sha=SOME_SHA).runner_sha == SOME_SHA


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(PLACEHOLDER, None, id="unexpanded-placeholder"),
        pytest.param(f"{SOME_SHA}\n", SOME_SHA, id="sha-with-newline"),
        pytest.param(SOME_SHA, SOME_SHA, id="sha-without-newline"),
        pytest.param("", None, id="empty"),
        pytest.param(SOME_SHA[:39], None, id="short-sha"),
        pytest.param(SOME_SHA.upper(), None, id="uppercase-sha"),
        pytest.param(f"{SOME_SHA}0\n", None, id="long-sha"),
        pytest.param("not a sha\n", None, id="other-text"),
    ],
)
def test_parse_runner_sha(text: str, expected: str | None) -> None:
    assert parse_runner_sha(text) == expected


def test_a_working_tree_run_has_no_pinned_sha() -> None:
    assert installed_runner_sha() is None


def test_the_tracked_sha_file_holds_the_git_placeholder_and_is_marked_export_subst() -> None:
    assert (REPO_ROOT / SHA_PATH).read_text(encoding="utf-8") == PLACEHOLDER
    attributes = (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert f"{SHA_PATH.as_posix()} export-subst" in attributes.splitlines()
