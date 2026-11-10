from code_factory.models import Task
from code_factory.ports import SourceControlError


class ForeignBranchError(SourceControlError):
    def __init__(self, expected: str, actual: str) -> None:
        super().__init__("branch guard", f"expected branch {expected!r}, got {actual!r}")
        self.expected = expected
        self.actual = actual


def task_branch(task: Task) -> str:
    return f"cf/{task.id}-{task.slug}"


def checked_task_branch(task: Task, branch: str) -> str:
    return _checked(task_branch(task), branch)


def checked_verifier_branch(task: Task, run_dir: str, branch: str) -> str:
    return _checked(f"{task_branch(task)}-{run_dir}", branch)


def _checked(expected: str, actual: str) -> str:
    if actual != expected:
        raise ForeignBranchError(expected, actual)
    return actual
