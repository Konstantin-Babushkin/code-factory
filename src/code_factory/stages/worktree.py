import logging
from pathlib import Path

from code_factory.ports import SourceControl

logger = logging.getLogger(__name__)

LEFTOVERS_MESSAGE = "chore(cf): stage leftovers"


def commit_leftovers_safely(source_control: SourceControl, worktree: Path) -> bool:
    source_control.exclude_scratch(worktree)
    if source_control.rebase_in_progress(worktree):
        logger.info("leftovers skipped during rebase", extra={"worktree": str(worktree)})
        return False
    return source_control.commit_leftovers(worktree, LEFTOVERS_MESSAGE)
