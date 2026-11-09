import logging
from collections.abc import Iterable
from pathlib import Path


def assert_secret_absent(
    secret: str,
    *,
    texts: Iterable[str] = (),
    records: Iterable[logging.LogRecord] = (),
    root: Path | None = None,
) -> None:
    for text in texts:
        assert secret not in text, "secret found in text"
    for record in records:
        assert secret not in str(vars(record)), (
            f"secret found in log record {record.getMessage()!r}"
        )
    if root is None or not root.exists():
        return
    for path in sorted(root.rglob("*")):
        if path.is_file():
            assert secret.encode() not in path.read_bytes(), f"secret found in file {path}"
