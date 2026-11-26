import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

type ProcessResult = subprocess.CompletedProcess[str]


def run(
    argv: Sequence[str], *, cwd: Path | None, env: Mapping[str, str], timeout: float
) -> ProcessResult:
    return subprocess.run(
        argv, cwd=cwd, env=env, timeout=timeout, capture_output=True, text=True, check=False
    )
