import logging
from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def drop_cli_log_handler() -> Iterator[None]:
    yield
    logging.getLogger("code_factory").handlers = []
