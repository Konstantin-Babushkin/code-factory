import logging
from collections.abc import Iterator

import pytest

from code_factory.cli import CUSTOMIZATIONS_DIR_ENV, TASKS_DIR_ENV


@pytest.fixture(autouse=True)
def drop_cli_log_handler() -> Iterator[None]:
    yield
    logging.getLogger("code_factory").handlers = []


@pytest.fixture(autouse=True)
def drop_code_factory_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(TASKS_DIR_ENV, raising=False)
    monkeypatch.delenv(CUSTOMIZATIONS_DIR_ENV, raising=False)
