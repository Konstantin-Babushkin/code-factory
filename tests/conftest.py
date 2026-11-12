import logging
from collections.abc import Iterator

import pytest

# the factory container exports these for the operator; tests must not see its store or templates
OPERATOR_ENV = ("CODE_FACTORY_CUSTOMIZATIONS_DIR", "CODE_FACTORY_TASKS_DIR")


@pytest.fixture(autouse=True)
def isolate_from_operator_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in OPERATOR_ENV:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def drop_cli_log_handler() -> Iterator[None]:
    yield
    logging.getLogger("code_factory").handlers = []
