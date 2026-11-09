from pathlib import Path
from typing import Protocol


class AgentIDEError(Exception):
    def __init__(self, operation: str, detail: str) -> None:
        super().__init__(f"{operation} failed: {detail}")
        self.operation = operation
        self.detail = detail


class AgentIDEUnavailable(AgentIDEError):
    pass


class ProjectRegistry(Protocol):
    def ensure_project(self, checkout: Path) -> None: ...
