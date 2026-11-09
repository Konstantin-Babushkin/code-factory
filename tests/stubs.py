import os
import shlex
import stat
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path


def write_script(path: Path, body: str) -> Path:
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(
        path.stat().st_mode
        | stat.S_IRWXU
        | stat.S_IRGRP
        | stat.S_IXGRP
        | stat.S_IROTH
        | stat.S_IXOTH
    )
    return path


@dataclass(frozen=True)
class Stub:
    script: Path

    def argv(self) -> list[str]:
        return self._record("argv").read_text(encoding="utf-8").splitlines()

    def stdin(self) -> str:
        return self._record("stdin").read_text(encoding="utf-8")

    def cwd(self) -> Path:
        return Path(self._record("cwd").read_text(encoding="utf-8").strip())

    def _record(self, suffix: str) -> Path:
        return self.script.with_name(f"{self.script.name}.{suffix}")


def make_stub(
    directory: Path,
    name: str,
    *,
    stdout: str = "",
    stderr: str = "",
    exit_code: int = 0,
) -> Stub:
    directory.mkdir(parents=True, exist_ok=True)
    record = f'"${{0%/*}}/{name}"'
    body = "\n".join(
        [
            f": > {record}.argv",
            f'for arg in "$@"; do printf \'%s\\n\' "$arg" >> {record}.argv; done',
            f"cat > {record}.stdin",
            f"pwd > {record}.cwd",
            f"printf '%s' {shlex.quote(stdout)}",
            f"printf '%s' {shlex.quote(stderr)} >&2",
            f"exit {exit_code}",
        ]
    )
    return Stub(write_script(directory / name, body))


def stub_env() -> dict[str, str]:
    return {"PATH": os.environ["PATH"]}


@dataclass(frozen=True)
class Route:
    pattern: str
    stdout: str = ""
    stderr: str = ""
    exit_code: int = 0


@dataclass(frozen=True)
class DispatchStub:
    script: Path

    def calls(self) -> list[list[str]]:
        return [
            self._record(index, "argv").read_text(encoding="utf-8").splitlines()
            for index in range(self._call_count())
        ]

    def stdin_of(self, index: int) -> str:
        return self._record(index, "stdin").read_text(encoding="utf-8")

    def _call_count(self) -> int:
        counter = self.script.with_name(f"{self.script.name}.count")
        return int(counter.read_text(encoding="utf-8")) if counter.exists() else 0

    def _record(self, index: int, suffix: str) -> Path:
        return self.script.with_name(f"{self.script.name}.{index}.{suffix}")


def make_dispatch_stub(directory: Path, name: str, routes: Sequence[Route]) -> DispatchStub:
    directory.mkdir(parents=True, exist_ok=True)
    record = f'"${{0%/*}}/{name}"'
    patterns = [
        f"pattern{index}={shlex.quote(route.pattern)}" for index, route in enumerate(routes)
    ]
    arms = [
        f"  $pattern{index}) printf '%s' {shlex.quote(route.stdout)}; "
        f"printf '%s' {shlex.quote(route.stderr)} >&2; exit {route.exit_code};;"
        for index, route in enumerate(routes)
    ]
    body = "\n".join(
        [
            *patterns,
            f"count=$(cat {record}.count 2>/dev/null || echo 0)",
            f"printf '%s' $((count + 1)) > {record}.count",
            f": > {record}.$count.argv",
            f'for arg in "$@"; do printf \'%s\\n\' "$arg" >> {record}.$count.argv; done',
            f"cat > {record}.$count.stdin",
            'case "$*" in',
            *arms,
            "  *) printf 'unrouted: %s\\n' \"$*\" >&2; exit 97;;",
            "esac",
        ]
    )
    return DispatchStub(write_script(directory / name, body))
