import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from cf.cli import Context, main
from cf.ports.git import GitCli
from cf.ports.spend import NodeSpend
from cf.ports.t3 import T3Cli


def compose() -> Context:
    root = Path(os.environ.get("CF_WORKFLOWS", Path.home() / ".t3" / "workflows"))
    return Context(
        t3=T3Cli(),
        git=GitCli(),
        spend=NodeSpend(script=root / "lib" / "spend-cli.ts", config_dir=root / "config"),
        workflows_root=root,
        repos_dir=Path(os.environ.get("CF_REPOS", "/factory/repos")),
        now=lambda: datetime.now(UTC),
        read_stdin=sys.stdin.read,
        sleep=time.sleep,
    )


def run() -> None:
    sys.exit(main(compose(), sys.argv[1:]))


if __name__ == "__main__":
    run()
