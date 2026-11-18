import logging
from pathlib import Path

from code_factory.manager_run import shipped_prompt
from code_factory.manager_store import SOUL_FILE, ManagerStore
from code_factory.models import FactoryConfig, ThreadSpec
from code_factory.ports import AgentIDE, ThreadBranchTaken
from code_factory.render import DeskPromptInputs, desk_prompt

logger = logging.getLogger(__name__)

DESK_PROMPT = "desk.md"
SOUL_STARTER_PROMPT = "soul_starter.md"
DESK_TASK_ID = "T-0000"
DESK_TITLE = "0000 manager desk"
DESK_BRANCH = "cf/manager-desk"


class DeskCheckoutMissingError(Exception):
    def __init__(self) -> None:
        super().__init__("the desk thread needs target.checkout; run init --checkout")


def ensure_desk_thread(
    config: FactoryConfig, manager_store: ManagerStore, ide: AgentIDE, tasks_dir: Path
) -> str:
    stored = manager_store.read_desk_thread()
    if stored is not None:
        return stored
    checkout = config.target.checkout
    if checkout is None:
        raise DeskCheckoutMissingError
    thread_id = ide.find_thread(checkout, DESK_BRANCH, DESK_TASK_ID)
    if thread_id is None:
        thread_id = _start_desk_thread(config, manager_store, ide, checkout, tasks_dir)
    manager_store.write_desk_thread(thread_id)
    logger.info("manager desk thread stored", extra={"thread_id": thread_id})
    return thread_id


def _start_desk_thread(
    config: FactoryConfig,
    manager_store: ManagerStore,
    ide: AgentIDE,
    checkout: Path,
    tasks_dir: Path,
) -> str:
    absolute_tasks_dir = tasks_dir.absolute()
    global_soul_path = manager_store.global_soul_path
    message = desk_prompt(
        shipped_prompt(DESK_PROMPT, ()),
        DeskPromptInputs(
            tasks_dir=absolute_tasks_dir,
            soul_path=absolute_tasks_dir / SOUL_FILE,
            soul_starter=shipped_prompt(SOUL_STARTER_PROMPT, ()),
            global_soul_path=None if global_soul_path is None else global_soul_path.absolute(),
        ),
    )
    spec = ThreadSpec(
        title=DESK_TITLE,
        worktree_base=config.target.base_ref,
        branch=DESK_BRANCH,
        task_id=DESK_TASK_ID,
        agent=config.manager_agent,
    )
    try:
        started = ide.start_thread(checkout, message, spec)
    except ThreadBranchTaken as taken:
        return taken.thread_id
    logger.info("manager desk thread started", extra={"thread_id": started.thread_id})
    return started.thread_id
