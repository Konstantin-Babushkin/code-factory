import keyword
from dataclasses import dataclass
from string import Template

from pydantic import BaseModel

from code_factory.models import FieldSpec, FieldType, GateMode, Pipeline, StageKind, StageSpec
from code_factory.reports import (
    ACCEPTANCE_PASS_FIELD,
    REPORT_RESERVED_FIELDS,
    VERIFIER_PASS_FIELD,
    numeric_field_names,
    report_model_for,
)

BRIEF = "brief"
BUILTIN_PLACEHOLDERS = frozenset({"produces_schema", "feedback", "task"})
PR_BODY_TEMPLATE = "pr_body.md"
PR_BODY_PLACEHOLDERS = frozenset(
    {"task", "cost", "attempts", "summary", "debt", "gates", "notes", "details"}
)
RESERVED_NAMES = frozenset({BRIEF, "feedback", "task", "produces_schema"})
E2E_DECLARATION_MESSAGE = (
    "e2e stage must consume an artifact produced by an earlier declares_e2e stage"
)
FIRST_STAGE_MESSAGE = (
    "first stage must be an agent stage: only an agent stage creates the task thread and worktree"
)


@dataclass(frozen=True)
class PipelineProblem:
    stage: str | None
    message: str

    def __str__(self) -> str:
        return f"stage {self.stage}: {self.message}" if self.stage else f"pipeline: {self.message}"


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
    if stage.declares_e2e and not is_agent:
        messages.append("declares_e2e is only valid on an agent stage")
    if stage.declares_e2e and (stage.verifier or stage.acceptance):
        messages.append("declares_e2e cannot be combined with verifier or acceptance")
    if stage.e2e and stage.kind is not StageKind.COMMAND:
        messages.append("e2e is only valid on a command stage")
    if stage.e2e and stage.run is not None:
        messages.append("e2e takes its command from target.e2e_command, not run")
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


def e2e_declaration_messages(stage: StageSpec, declaring: set[str]) -> list[str]:
    if not stage.e2e or declaring & set(stage.consumes):
        return []
    return [E2E_DECLARATION_MESSAGE]


def cross_stage_problems(pipeline: Pipeline) -> list[PipelineProblem]:
    problems: list[PipelineProblem] = []
    stage_index: dict[str, int] = {}
    for index, stage in enumerate(pipeline.stages):
        stage_index.setdefault(stage.name, index)
    seen_stages: set[str] = set()
    available = {BRIEF}
    declaring: set[str] = set()
    for index, stage in enumerate(pipeline.stages):
        messages: list[str] = []
        if index == 0 and stage.kind is not StageKind.AGENT:
            messages.append(FIRST_STAGE_MESSAGE)
        if stage.name in seen_stages:
            messages.append("duplicate stage name")
        seen_stages.add(stage.name)
        messages.extend(unseen_consumes_messages(stage, available))
        messages.extend(e2e_declaration_messages(stage, declaring))
        if stage.produces is not None:
            if stage.produces.name in available:
                messages.append(f"duplicate artifact name {stage.produces.name}")
            available.add(stage.produces.name)
            if stage.declares_e2e:
                declaring.add(stage.produces.name)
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
