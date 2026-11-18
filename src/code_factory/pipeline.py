from collections.abc import Sequence
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path

import yaml
from pydantic import ValidationError

from code_factory.models import (
    FactoryConfig,
    GateMode,
    Pipeline,
    PipelineFile,
    StageKind,
    StageSpec,
)
from code_factory.pipeline_rules import BRIEF as BRIEF
from code_factory.pipeline_rules import PipelineProblem as PipelineProblem
from code_factory.pipeline_rules import check_pipeline as check_pipeline
from code_factory.pipeline_rules import template_name_of

DEFAULT_PIPELINE_FILE = "default_pipeline.yaml"
PROMPTS_DIR = "prompts"
GATE_NOTE_TEMPLATE = "gate.md"


class PipelineError(Exception):
    def __init__(self, problems: list[PipelineProblem]) -> None:
        super().__init__("; ".join(str(problem) for problem in problems))
        self.problems = problems


class PromptUnreadableError(Exception):
    def __init__(self, name: str) -> None:
        super().__init__(f"prompt {name} is not valid UTF-8")
        self.name = name


def default_pipeline_text() -> str:
    return (resources.files("code_factory") / DEFAULT_PIPELINE_FILE).read_text(encoding="utf-8")


def stage_label(raw: object, root: str, index: int) -> str:
    items = raw.get(root) if isinstance(raw, dict) else None
    item = items[index] if isinstance(items, list) and index < len(items) else None
    name = item.get("name") if isinstance(item, dict) else None
    return name if isinstance(name, str) else f"#{index + 1}"


def problems_from_validation(
    error: ValidationError, raw: object, root: str
) -> list[PipelineProblem]:
    problems: list[PipelineProblem] = []
    for detail in error.errors():
        loc = detail["loc"]
        if len(loc) >= 2 and loc[0] == root and isinstance(loc[1], int):
            rest = ".".join(str(part) for part in loc[2:])
            message = f"{rest}: {detail['msg']}" if rest else detail["msg"]
            problems.append(PipelineProblem(stage_label(raw, root, loc[1]), message))
        else:
            where = ".".join(str(part) for part in loc)
            problems.append(PipelineProblem(None, f"{where}: {detail['msg']}"))
    return problems


def default_stages() -> list[StageSpec]:
    raw: object = yaml.safe_load(default_pipeline_text())
    try:
        return PipelineFile.model_validate(raw).lifecycle
    except ValidationError as error:
        raise PipelineError(problems_from_validation(error, raw, "lifecycle")) from error


def read_prompt_file(source: Traversable, name: str) -> str:
    try:
        return source.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise PromptUnreadableError(name) from error


def read_prompt(name: str, template_dirs: Sequence[Path]) -> str | None:
    for directory in template_dirs:
        if (directory / name).is_file():
            return read_prompt_file(directory / name, name)
    shipped = resources.files("code_factory") / PROMPTS_DIR / name
    return read_prompt_file(shipped, name) if shipped.is_file() else None


def build_pipeline(stages: list[StageSpec], template_dirs: Sequence[Path]) -> Pipeline:
    prompts: dict[str, str] = {}
    missing: list[PipelineProblem] = []
    for stage in stages:
        name = template_name_of(stage)
        if name is None:
            continue
        try:
            text = read_prompt(name, template_dirs)
        except PromptUnreadableError as error:
            missing.append(PipelineProblem(stage.name, str(error)))
            continue
        if text is None:
            message = f"prompt {name} not found in templates/ or shipped prompts"
            missing.append(PipelineProblem(stage.name, message))
        else:
            prompts[stage.name] = text
    gate_note = ""
    if any(stage.gate is GateMode.HUMAN and stage.kind is StageKind.AGENT for stage in stages):
        try:
            note = read_prompt(GATE_NOTE_TEMPLATE, template_dirs)
        except PromptUnreadableError as error:
            missing.append(PipelineProblem(None, str(error)))
        else:
            if note is None:
                missing.append(PipelineProblem(None, f"prompt {GATE_NOTE_TEMPLATE} not found"))
            else:
                gate_note = note
    if missing:
        raise PipelineError(missing)
    pipeline = Pipeline(stages=stages, prompts=prompts, gate_note=gate_note)
    problems = check_pipeline(pipeline)
    if problems:
        raise PipelineError(problems)
    return pipeline


def unknown_config_stage_keys(
    config: FactoryConfig, stage_names: frozenset[str]
) -> list[PipelineProblem]:
    keyed_fields = (
        ("stage_caps", config.stage_caps),
        ("stage_timeout_minutes", config.stage_timeout_minutes),
    )
    return [
        PipelineProblem(None, f"{field} names unknown stage {key}")
        for field, values in keyed_fields
        for key in values
        if key not in stage_names
    ]


def is_manager_gate(stage: StageSpec) -> bool:
    return stage.gate is GateMode.HUMAN and stage.kind is StageKind.AGENT


def without_human_gates(
    stages: list[StageSpec], keeps_manager_gates: bool = False
) -> list[StageSpec]:
    return [
        stage.model_copy(update={"gate": GateMode.NONE, "gate_field": None, "on_reject": None})
        if stage.kind is not StageKind.PUBLISH_PR
        and stage.gate in (GateMode.HUMAN, GateMode.AUTO)
        and not (keeps_manager_gates and is_manager_gate(stage))
        else stage
        for stage in stages
    ]


def resolve_pipeline(config: FactoryConfig, template_dirs: Sequence[Path]) -> Pipeline:
    stages = config.lifecycle or default_stages()
    kept = without_human_gates(stages, keeps_manager_gates=config.manager is not None)
    pipeline = build_pipeline(kept if config.yolo else stages, template_dirs)
    problems = unknown_config_stage_keys(config, frozenset(s.name for s in pipeline.stages))
    if problems:
        raise PipelineError(problems)
    return pipeline


def default_pipeline() -> Pipeline:
    return build_pipeline(default_stages(), ())


def parse_pinned(raw: object) -> Pipeline:
    try:
        pipeline = Pipeline.model_validate(raw)
    except ValidationError as error:
        raise PipelineError(problems_from_validation(error, raw, "stages")) from error
    problems = check_pipeline(pipeline)
    if problems:
        raise PipelineError(problems)
    return pipeline
