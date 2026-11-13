import os
from pathlib import Path

import pytest

from code_factory import fsutil


class ReplaceFailedError(OSError):
    pass


def test_write_text_atomic_fsyncs_file_and_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    synced: list[int] = []
    real_fsync = os.fsync

    def counting_fsync(fd: int) -> None:
        synced.append(fd)
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", counting_fsync)

    fsutil.write_text_atomic(tmp_path / "pid", "42\n")

    assert (tmp_path / "pid").read_text(encoding="utf-8") == "42\n"
    assert len(synced) >= 2


def test_write_text_atomic_ignores_existing_fixed_temp_name(tmp_path: Path) -> None:
    (tmp_path / ".pid.tmp").mkdir()

    fsutil.write_text_atomic(tmp_path / "pid", "42\n")

    assert (tmp_path / "pid").read_text(encoding="utf-8") == "42\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == [".pid.tmp", "pid"]


def test_write_bytes_atomic_removes_temp_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_replace(_self: Path, _target: Path) -> Path:
        raise ReplaceFailedError

    monkeypatch.setattr(Path, "replace", failing_replace)

    with pytest.raises(ReplaceFailedError):
        fsutil.write_bytes_atomic(tmp_path / "pid", b"42\n")

    assert list(tmp_path.iterdir()) == []
