import subprocess
from pathlib import Path

from cf.errors import (
    MISSING_BINARY_EXIT_CODE,
    TIMEOUT_EXIT_CODE,
    GitError,
    first_line,
    timed_out_detail,
)

CLONE_TIMEOUT_SECONDS = 300.0


class GitCli:
    def __init__(self, timeout_seconds: float = CLONE_TIMEOUT_SECONDS) -> None:
        self._timeout_seconds = timeout_seconds

    def clone(self, url: str, checkout: Path) -> None:
        command = "git clone"
        try:
            out = subprocess.run(
                ["git", "clone", url, str(checkout)],
                capture_output=True,
                text=True,
                check=False,
                timeout=self._timeout_seconds,
            )
        except subprocess.TimeoutExpired as error:
            raise GitError(
                command, TIMEOUT_EXIT_CODE, timed_out_detail(self._timeout_seconds)
            ) from error
        except FileNotFoundError as error:
            raise GitError(
                command, MISSING_BINARY_EXIT_CODE, "git not on PATH", is_missing_binary=True
            ) from error
        if out.returncode != 0:
            raise GitError(
                command, out.returncode, first_line(out.stderr) or first_line(out.stdout)
            )
