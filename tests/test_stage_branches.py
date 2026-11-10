import pytest
from factories import make_task

from code_factory.ports import SourceControlError
from code_factory.stages.branches import (
    ForeignBranchError,
    checked_task_branch,
    checked_verifier_branch,
    task_branch,
)
from code_factory.status import Status

TASK = make_task(Status.RUNNING, task_id="T-0001", slug="sample-task")
TASK_BRANCH = "cf/T-0001-sample-task"
RUN_DIR = "05-verify_review"
VERIFIER_BRANCH = f"{TASK_BRANCH}-{RUN_DIR}"


def test_the_task_branch_is_cf_id_slug() -> None:
    assert task_branch(TASK) == TASK_BRANCH


def test_the_runner_chosen_task_branch_passes() -> None:
    assert checked_task_branch(TASK, TASK_BRANCH) == TASK_BRANCH


@pytest.mark.parametrize(
    "hostile",
    [
        "main",
        "cf/T-0002-sample-task",
        "cf/T-0001-sample-task-x",
        "-f",
        "cf/T-0001-sample-task:main",
    ],
)
def test_a_foreign_task_branch_is_refused_naming_both_values(hostile: str) -> None:
    with pytest.raises(ForeignBranchError) as raised:
        checked_task_branch(TASK, hostile)

    assert isinstance(raised.value, SourceControlError)
    assert (raised.value.expected, raised.value.actual) == (TASK_BRANCH, hostile)
    assert TASK_BRANCH in str(raised.value)
    assert hostile in str(raised.value)


def test_the_runner_chosen_verifier_branch_passes() -> None:
    assert checked_verifier_branch(TASK, RUN_DIR, VERIFIER_BRANCH) == VERIFIER_BRANCH


@pytest.mark.parametrize(
    "hostile", [f"main-{RUN_DIR}", TASK_BRANCH, f"{TASK_BRANCH}-06-verify_review", ""]
)
def test_a_foreign_verifier_branch_is_refused(hostile: str) -> None:
    with pytest.raises(ForeignBranchError):
        checked_verifier_branch(TASK, RUN_DIR, hostile)
