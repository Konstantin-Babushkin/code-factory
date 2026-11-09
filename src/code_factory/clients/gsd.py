from collections.abc import Mapping
from pathlib import Path
from typing import Self

VERSION_PATH = (".claude", "gsd-core", "VERSION")


class GsdInstall:
    def __init__(self, home: Path) -> None:
        self._version_file = home.joinpath(*VERSION_PATH)

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        return cls(Path(environ["HOME"]))

    def installed_version(self) -> str | None:
        if not self._version_file.is_file():
            return None
        return self._version_file.read_text(encoding="utf-8").strip()
