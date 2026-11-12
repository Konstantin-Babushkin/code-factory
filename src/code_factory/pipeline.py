import keyword
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path
from string import Template

import yaml
from pydantic import BaseModel, ValidationError

from code_factory.models import (
    FactoryConfig,
    FieldSpec,
    FieldType,
    GateMode,
    Pipeline,
    PipelineFile,
    StageKind,
    StageSpec,
)
from code_factory.reports import (
    ACCEPTANCE_PASS_FIELD,
    REPORT_RESERVED_FIELDS,
    VERIFIER_PASS_FIELD,
    numeric_field_names,
    report_model_for,
)

DEFAULT_PIPELINE_FILE = "default_pipeline.yaml"
PROMPTS_DIR = "prompts"
GATE_NOTE_TEMPLATE = "gate.md"
BRIEF = "brief"
BUILTIN_PLACEHOLDERS = frozenset({"produces_schema", "feedback", "task"})
PR_BODY_TEMPLATE = "pr_body.md"
PR_BODY_PLACEHOLDERS = frozenset(
    {"task", "cost", "attempts", "summary", "debt", "gates", "notes", "details"}
)
RESERVED_NAMES = frozenset({BRIEF, "feedback", "task", "produces_schema"})
FIRST_STAGE_MESSAGE = (
    "first stage must be an agent stage: only an agent stage creates the task thread and worktree"
)


@dataclass(frozen=True)
class PipelineProblem:
    stage: str | None
    message: str

    def __str__(self) -> str:
        return f"stage {self.stage}: {self.message}" if self.stage else f"pipeline: {self.message}"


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


def stage_problems(stage: StageSpec, messages: list[str]) -> list[PipelineProblem]:
    return [PipelineProblem(stage.name, message) for message in messages]


def produces_required_bool(stage: StageSpec, field_name: str) -> bool:
    if stage.produces is None:
        return False
    spec = stage.produces.fields.get(field_name)
    return spec is not None and spec.type is FieldType.BOOL and spec.required


def local_messages(stage: StageSpec) -> list[str]:
    messages: list[str] = []
    is_agent = stage.kind is StageKind.AGENT
    if is_agent and stage.prompt is None:
        messages.append("agent stage needs a prompt")
    if not is_agent and stage.prompt is not None:
        messages.append(f"prompt {stage.prompt} is only valid on an agent stage")
    if stage.run is not None and stage.kind is not StageKind.COMMAND:
        messages.append("run is only valid on a command stage")
    if stage.verifier and not is_agent:
        messages.append("verifier is only valid on an agent stage")
    if stage.verifier and is_agent and not produces_required_bool(stage, VERIFIER_PASS_FIELD):
        messages.append(
            f"a verifier stage must produce a required bool field {VERIFIER_PASS_FIELD}"
        )
    if stage.acceptance and not is_agent:
        messages.append("acceptance is only valid on an agent stage")
    if stage.acceptance and stage.verifier:
        messages.append("a stage cannot be both verifier and acceptance")
    if stage.acceptance and is_agent and not produces_required_bool(stage, ACCEPTANCE_PASS_FIELD):
        messages.append(
            f"an acceptance stage must produce a required bool field {ACCEPTANCE_PASS_FIELD}"
        )
    if stage.produces is not None and stage.produces.fields and not is_agent:
        messages.append("produces.fields is only valid on an agent stage")
    if stage.gate is GateMode.AUTO and stage.gate_field is None:
        messages.append("gate auto needs gate_field")
    if stage.gate is not GateMode.AUTO and stage.gate_field is not None:
        messages.append(f"gate_field {stage.gate_field} is only valid with gate auto")
    if stage.gate is GateMode.NONE and stage.on_reject is not None:
        messages.append(f"on_reject {stage.on_reject} is only valid with gate human or auto")
    if stage.produces is not None and stage.produces.name in RESERVED_NAMES:
        messages.append(f"artifact name {stage.produces.name} is reserved")
    return messages


def default_matches(spec: FieldSpec) -> bool:
    default = spec.default
    match spec.type:
        case FieldType.STR | FieldType.PATH:
            return isinstance(default, str)
        case FieldType.INT:
            return isinstance(default, int) and not isinstance(default, bool)
        case FieldType.FLOAT:
            return isinstance(default, int | float) and not isinstance(default, bool)
        case FieldType.BOOL:
            return isinstance(default, bool)
        case FieldType.LIST_STR:
            return isinstance(default, list) and all(isinstance(item, str) for item in default)
        case FieldType.ENUM:
            return isinstance(default, str) and default in (spec.values or [])


def field_name_message(name: str) -> str | None:
    if name in REPORT_RESERVED_FIELDS:
        return f"{name} is reserved: every report has it"
    if keyword.iskeyword(name):
        return f"{name} is a Python keyword"
    if hasattr(BaseModel, name):
        return f"{name} shadows a pydantic model attribute"
    return None


def values_messages(spec: FieldSpec) -> list[str]:
    if spec.type is not FieldType.ENUM:
        return ["values is only valid on an enum field"] if spec.values is not None else []
    if not spec.values:
        return ["enum needs non-empty values"]
    if len(set(spec.values)) != len(spec.values):
        return ["enum values must be unique"]
    return []


def bounds_messages(spec: FieldSpec) -> list[str]:
    if spec.minimum is None and spec.maximum is None:
        return []
    if spec.type not in (FieldType.INT, FieldType.FLOAT):
        return ["minimum/maximum is only valid on an int or float field"]
    if spec.minimum is not None and spec.maximum is not None and spec.minimum > spec.maximum:
        return ["minimum must not exceed maximum"]
    default = spec.default
    if not isinstance(default, int | float) or isinstance(default, bool):
        return []
    is_below = spec.minimum is not None and default < spec.minimum
    is_above = spec.maximum is not None and default > spec.maximum
    return [f"default {default!r} is outside minimum/maximum"] if is_below or is_above else []


def default_messages(spec: FieldSpec) -> list[str]:
    if spec.default is None:
        return []
    if spec.required:
        return ["a required field must not set default"]
    if not default_matches(spec):
        return [f"default {spec.default!r} does not match type {spec.type}"]
    return []


def field_messages(name: str, spec: FieldSpec) -> list[str]:
    name_message = field_name_message(name)
    own = [name_message] if name_message else []
    return [
        f"field {name}: {message}"
        for message in [
            *own,
            *values_messages(spec),
            *bounds_messages(spec),
            *default_messages(spec),
        ]
    ]


def field_spec_problems(stage: StageSpec) -> list[PipelineProblem]:
    if stage.produces is None:
        return []
    messages = [
        message
        for name, spec in stage.produces.fields.items()
        for message in field_messages(name, spec)
    ]
    return stage_problems(stage, messages)


def unseen_consumes_messages(stage: StageSpec, available: set[str]) -> list[str]:
    return [
        f"consumes {name}, which no earlier stage produces"
        for name in stage.consumes
        if name not in available
    ]


def target_messages(
    label: str, target: str | None, index: int, stage_index: dict[str, int]
) -> list[str]:
    if target is None:
        return []
    if target not in stage_index:
        return [f"{label} names unknown stage {target}"]
    if stage_index[target] > index:
        return [f"{label} names later stage {target}"]
    return []


def cross_stage_problems(pipeline: Pipeline) -> list[PipelineProblem]:
    problems: list[PipelineProblem] = []
    stage_index: dict[str, int] = {}
    for index, stage in enumerate(pipeline.stages):
        stage_index.setdefault(stage.name, index)
    seen_stages: set[str] = set()
    available = {BRIEF}
    for index, stage in enumerate(pipeline.stages):
        messages: list[str] = []
        if index == 0 and stage.kind is not StageKind.AGENT:
            messages.append(FIRST_STAGE_MESSAGE)
        if stage.name in seen_stages:
            messages.append("duplicate stage name")
        seen_stages.add(stage.name)
        messages.extend(unseen_consumes_messages(stage, available))
        if stage.produces is not None:
            if stage.produces.name in available:
                messages.append(f"duplicate artifact name {stage.produces.name}")
            available.add(stage.produces.name)
        messages.extend(target_messages("on_fail", stage.on_fail, index, stage_index))
        messages.extend(target_messages("on_reject", stage.on_reject, index, stage_index))
        problems.extend(stage_problems(stage, messages))
    return problems


def prompt_messages(text: str, allowed: frozenset[str]) -> list[str]:
    template = Template(text)
    if not template.is_valid():
        return ["prompt has an invalid placeholder"]
    return [
        f"prompt uses unknown placeholder ${name}"
        for name in sorted(set(template.get_identifiers()) - allowed)
    ]


def template_name_of(stage: StageSpec) -> str | None:
    if stage.kind is StageKind.AGENT:
        return stage.prompt
    return PR_BODY_TEMPLATE if stage.kind is StageKind.PUBLISH_PR else None


def placeholders_of(stage: StageSpec) -> frozenset[str]:
    extra = BUILTIN_PLACEHOLDERS if stage.kind is StageKind.AGENT else PR_BODY_PLACEHOLDERS
    return frozenset(stage.consumes) | extra


def prompt_problems(pipeline: Pipeline) -> list[PipelineProblem]:
    problems: list[PipelineProblem] = []
    for stage in pipeline.stages:
        name = template_name_of(stage)
        text = pipeline.prompts.get(stage.name)
        if name is None:
            continue
        if text is None:
            problems.append(PipelineProblem(stage.name, f"prompt {name} has no text"))
        else:
            problems.extend(stage_problems(stage, prompt_messages(text, placeholders_of(stage))))
    return problems


def gate_field_problems(pipeline: Pipeline, stage: StageSpec) -> list[PipelineProblem]:
    if stage.gate is not GateMode.AUTO or stage.gate_field is None:
        return []
    producers = {s.produces.name: s for s in pipeline.stages if s.produces is not None}
    sources = [stage, *(producers[name] for name in stage.consumes if name in producers)]
    declared: set[str] = set()
    numeric: set[str] = set()
    for source in sources:
        model = report_model_for(source)
        declared |= set(model.model_fields)
        numeric |= numeric_field_names(model)
    if stage.gate_field not in declared:
        message = f"gate_field {stage.gate_field} is not declared by its own or a consumed schema"
        return [PipelineProblem(stage.name, message)]
    if stage.gate_field not in numeric:
        return [PipelineProblem(stage.name, f"gate_field {stage.gate_field} is not numeric")]
    return []


def report_model_problems(
    pipeline: Pipeline, spec_problems: list[PipelineProblem]
) -> list[PipelineProblem]:
    bad_spec_stages = {problem.stage for problem in spec_problems}
    producers = {s.produces.name: s for s in pipeline.stages if s.produces is not None}
    problems: list[PipelineProblem] = []
    for stage in pipeline.stages:
        consumed = [producers[name] for name in stage.consumes if name in producers]
        if any(source.name in bad_spec_stages for source in [stage, *consumed]):
            continue
        problems.extend(gate_field_problems(pipeline, stage))
    return problems


def check_pipeline(pipeline: Pipeline) -> list[PipelineProblem]:
    local = [p for stage in pipeline.stages for p in stage_problems(stage, local_messages(stage))]
    specs = [problem for stage in pipeline.stages for problem in field_spec_problems(stage)]
    return [
        *local,
        *specs,
        *cross_stage_problems(pipeline),
        *prompt_problems(pipeline),
        *report_model_problems(pipeline, specs),
    ]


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


def resolve_pipeline(config: FactoryConfig, template_dirs: Sequence[Path]) -> Pipeline:
    pipeline = build_pipeline(config.lifecycle or default_stages(), template_dirs)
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
