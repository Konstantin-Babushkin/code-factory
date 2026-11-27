import subprocess
from pathlib import Path

from cf.errors import MISSING_BINARY_EXIT_CODE, GitError, first_line


class GitCli:
    def clone(self, url: str, checkout: Path) -> None:
        command = "git clone"
        try:
            out = subprocess.run(
                ["git", "clone", url, str(checkout)], capture_output=True, text=True, check=False
            )
        except FileNotFoundError as error:
            raise GitError(
                command, MISSING_BINARY_EXIT_CODE, "git not on PATH", is_missing_binary=True
            ) from error
        if out.returncode != 0:
            raise GitError(
                command, out.returncode, first_line(out.stderr) or first_line(out.stdout)
            )
