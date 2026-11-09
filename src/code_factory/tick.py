import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import assert_never

from code_factory import lifecycle
from code_factory.lifecycle import DispatchDecision
from code_factory.models import (
    FactoryConfig,
    JournalEntry,
    Pipeline,
    RunFacts,
    RunLease,
    StageKind,
    StageSpec,
    Task,
)
from code_factory.ports import AgentIDE, CodeHost, SourceControl
from code_factory.render import PromptInputs, produces_schema_text, render_stage_message
from code_factory.reports import StageReport
from code_factory.stages.registry import (
    Finished,
    RunError,
    Running,
    StageContext,
    StageExecutor,
    StageSetupError,
    build_executors,
)
from code_factory.task_store import TaskLoadError, TaskStore

logger = logging.getLogger(__name__)

PROMPT_FILE = "prompt.md"


@dataclass(frozen=True)
class Collaborators:
    ide: AgentIDE
    code_host_for: Callable[[Path], CodeHost]
    source_control: SourceControl
    environ: Mapping[str, str]


@dataclass(frozen=True)
class AppliedEvent:
    task_id: str
    event: str
    position: str


@dataclass(frozen=True)
class TickReport:
    decisions: list[DispatchDecision]
    applied: list[AppliedEvent]
    errors: list[TaskLoadError]


def gate_value_of(stage: StageSpec, report: StageReport) -> float | None:
    if stage.gate_field is None:
        return None
    value = getattr(report, stage.gate_field, None)
    return float(value) if isinstance(value, int | float) else None


class Tick:
    def __init__(
        self, store: TaskStore, collaborators: Collaborators, now: Callable[[], datetime]
    ) -> None:
        self.store = store
        self.now = now
        self.executors = build_executors(ide=collaborators.ide)

    def run(self) -> TickReport:
        config = self.store.load_config()
        with self.store.tick_lock():
            applied: list[AppliedEvent] = []
            for task in self.store.load_tasks().tasks:
                if lifecycle.has_run_in_flight(task):
                    applied.extend(self._reconcile(task.id, config))
            loaded = self.store.load_tasks()
            decisions = lifecycle.decide_dispatches(
                loaded.tasks, loaded.pipelines, config, now=self.now()
            )
            attempts = {task.id: task.attempt for task in loaded.tasks}
            for decision in decisions:
                logger.info(
                    "dispatch decision",
                    extra={
                        "task_id": decision.task_id,
                        "decision": "dispatch" if decision.stage else "skip",
                        "stage": decision.stage,
                        "reason": decision.reason.value,
                        "attempt": attempts[decision.task_id],
                    },
                )
                if decision.stage is not None:
                    applied.extend(self._dispatch(decision.task_id, decision.stage, config))
        return TickReport(decisions=decisions, applied=applied, errors=loaded.errors)

    def _reconcile(self, task_id: str, config: FactoryConfig) -> list[AppliedEvent]:
        pinned = self.store.load_pinned(task_id)
        task, pipeline = pinned.task, pinned.pipeline
        assert task.run is not None, "reconcile needs a lease (D-01)"
        assert task.stage is not None, "a running task always has a stage (L22)"
        stage = lifecycle.stage_spec(pipeline, task.stage)
        executor = self.executors.get(stage.kind)
        if executor is None:
            self._log_missing_executor(task, stage)
            return []
        run_dir = self.store.run_dir_path(task.id, task.run.run_dir)
        ctx = StageContext(task, stage, task.run, run_dir, "", config, self.now())
        result = executor.poll(ctx)
        match result:
            case Running(run=run, facts=facts):
                self._save_progress(task, pipeline, run, facts)
                return []
            case Finished(report=report, facts=facts):
                progressed = self._save_progress(task, pipeline, task.run, facts)
                event = lifecycle.StageDone(
                    run_id=task.run.id,
                    outcome=report.outcome,
                    max_attempts=config.max_attempts_per_stage,
                    max_ambiguity=config.auto_gate_max_ambiguity,
                    gate_value=gate_value_of(stage, report),
                )
                _, applied = self._apply(
                    progressed, event, pipeline, f"stage done {report.outcome.value}"
                )
                return [applied]
            case RunError(error=error):
                logger.warning(
                    "run error",
                    extra={
                        "task_id": task.id,
                        "stage": task.stage,
                        "run_id": task.run.id,
                        "reason": error,
                    },
                )
                return []
            case _:
                assert_never(result)

    def _dispatch(self, task_id: str, stage_name: str, config: FactoryConfig) -> list[AppliedEvent]:
        pinned = self.store.load_pinned(task_id)
        task, pipeline = pinned.task, pinned.pipeline
        stage = lifecycle.stage_spec(pipeline, stage_name)
        executor = self.executors.get(stage.kind)
        if executor is None:
            self._log_missing_executor(task, stage)
            return []
        ctx = self._prepare(task, pipeline, stage, executor, config)
        if ctx is None:
            return []
        dispatched, applied = self._apply(task, lifecycle.Dispatch(ctx.run), pipeline, "dispatch")
        started = executor.start(replace(ctx, task=dispatched))
        run = started.run
        if run.sent_at is None:
            run = run.model_copy(update={"sent_at": self.now()})
        self._save_progress(dispatched, pipeline, run, started.facts)
        logger.info(
            "stage dispatched",
            extra={
                "task_id": task.id,
                "stage": stage.name,
                "attempt": dispatched.attempt,
                "run_id": run.id,
                "thread_id": started.facts.thread_id,
                "agent_run_id": run.agent_run_id,
            },
        )
        return [applied]

    def _prepare(
        self,
        task: Task,
        pipeline: Pipeline,
        stage: StageSpec,
        executor: StageExecutor,
        config: FactoryConfig,
    ) -> StageContext | None:
        try:
            message = self._message(task, pipeline, stage)
            run_dir_name = self.store.create_run_dir(task.id, stage.name)
            lease = RunLease(id=lifecycle.next_run_id(task), run_dir=run_dir_name)
            ctx = StageContext(
                task,
                stage,
                lease,
                self.store.run_dir_path(task.id, run_dir_name),
                message,
                config,
                self.now(),
            )
            intent = executor.prepare(ctx)
        except StageSetupError as error:
            logger.warning(
                "stage cannot start",
                extra={"task_id": task.id, "stage": stage.name, "reason": error.detail},
            )
            return None
        lease = lease.model_copy(update={"baseline_run_id": intent.baseline_run_id})
        self.store.write_run_file(task.id, lease.run_dir, PROMPT_FILE, message)
        return replace(ctx, run=lease)

    def _message(self, task: Task, pipeline: Pipeline, stage: StageSpec) -> str:
        if stage.kind is not StageKind.AGENT:
            return ""
        inputs = PromptInputs(
            task_id=task.id,
            artifacts={"brief": self.store.read_brief(task.id)},
            feedback="",
            produces_schema=produces_schema_text(stage),
        )
        try:
            return render_stage_message(stage, pipeline.prompts[stage.name], inputs)
        except KeyError as error:
            raise StageSetupError(stage.name, f"prompt input {error} is unavailable") from error

    def _apply(
        self, task: Task, event: lifecycle.Event, pipeline: Pipeline, reason: str
    ) -> tuple[Task, AppliedEvent]:
        new = lifecycle.transition(task, event, pipeline)
        lease = task.run or new.run
        entry = JournalEntry(
            at=self.now(),
            from_stage=task.stage,
            from_status=task.status,
            to_stage=new.stage,
            to_status=new.status,
            reason=reason,
            run_id=lease.id if lease else None,
        )
        self.store.save_transition(new, entry)
        logger.info(
            "task transition",
            extra={
                "task_id": new.id,
                "from_stage": task.stage,
                "from_status": task.status.value,
                "to_stage": new.stage,
                "to_status": new.status.value,
                "reason": reason,
                "attempt": new.attempt,
                "run_id": entry.run_id,
            },
        )
        position = lifecycle.describe_position(new.stage, new.status)
        return new, AppliedEvent(new.id, lifecycle.event_kind(event), position)

    def _save_progress(
        self, task: Task, pipeline: Pipeline, run: RunLease, facts: RunFacts
    ) -> Task:
        progressed = lifecycle.transition(task, lifecycle.RunProgress(run.id, run, facts), pipeline)
        if progressed != task:
            self.store.save_task(progressed)
            logger.info(
                "run progress saved",
                extra={"task_id": task.id, "stage": task.stage, "run_id": run.id},
            )
        return progressed

    def _log_missing_executor(self, task: Task, stage: StageSpec) -> None:
        logger.warning(
            "stage kind has no executor",
            extra={"task_id": task.id, "stage": stage.name, "kind": stage.kind.value},
        )
