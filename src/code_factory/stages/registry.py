from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from code_factory.e2e import E2eDeclaration
from code_factory.models import (
    FactoryConfig,
    RunFacts,
    RunLease,
    StageKind,
    StageSpec,
    Task,
)
from code_factory.ports import AgentIDE, CodeHost, SourceControl
from code_factory.reports import StageReport


class StageSetupError(Exception):
    def __init__(self, stage: str, detail: str) -> None:
        super().__init__(f"stage {stage} cannot start: {detail}")
        self.stage = stage
        self.detail = detail


@dataclass(frozen=True)
class StageContext:
    task: Task
    stage: StageSpec
    run: RunLease
    run_dir: Path
    message: str
    config: FactoryConfig
    now: datetime
    e2e: E2eDeclaration | None = None


@dataclass(frozen=True)
class RunIntent:
    baseline_run_id: str | None = None


@dataclass(frozen=True)
class Started:
    run: RunLease
    facts: RunFacts


@dataclass(frozen=True)
class Running:
    run: RunLease
    facts: RunFacts


@dataclass(frozen=True)
class Finished:
    report: StageReport
    facts: RunFacts


@dataclass(frozen=True)
class RunError:
    error: str


type PollResult = Running | Finished | RunError


class StageExecutor(Protocol):
    def prepare(self, ctx: StageContext) -> RunIntent: ...

    def start(self, ctx: StageContext) -> Started: ...

    def poll(self, ctx: StageContext) -> PollResult: ...

    def cancel(self, ctx: StageContext) -> None: ...

    def workdir(self, ctx: StageContext) -> Path | None: ...


def build_executors(
    *,
    ide: AgentIDE,
    code_host_for: Callable[[Path], CodeHost],
    source_control: SourceControl,
    environ: Mapping[str, str],
) -> dict[StageKind, StageExecutor]:
    # imported here because the executor modules import the types above
    from code_factory.stages.agent import AgentExecutor
    from code_factory.stages.command import CommandExecutor
    from code_factory.stages.publish_pr import PublishExecutor
    from code_factory.stages.rebase import RebaseExecutor

    return {
        StageKind.AGENT: AgentExecutor(ide, source_control),
        StageKind.COMMAND: CommandExecutor(source_control=source_control, environ=environ),
        StageKind.REBASE: RebaseExecutor(ide, source_control),
        StageKind.PUBLISH_PR: PublishExecutor(source_control, code_host_for),
    }
