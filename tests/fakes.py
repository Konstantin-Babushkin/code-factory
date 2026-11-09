from dataclasses import dataclass, field
from pathlib import Path

from code_factory.ports import AgentIDEError


@dataclass
class FakeAgentIDE:
    projects: list[Path] = field(default_factory=list)
    error: AgentIDEError | None = None

    def ensure_project(self, checkout: Path) -> None:
        if self.error is not None:
            error, self.error = self.error, None
            raise error
        self.projects.append(checkout)
