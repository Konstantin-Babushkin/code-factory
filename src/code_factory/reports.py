from collections.abc import Mapping
from pathlib import Path
from typing import Literal, Optional, Self, get_args

from pydantic import Field, create_model, model_validator
from pydantic.fields import FieldInfo

from code_factory.models import FieldSpec, FieldType, FrozenModel, Outcome, StageKind, StageSpec

REPORT_FILE = "report.json"
VERIFIER_PASS_FIELD = "goal_met"
ACCEPTANCE_PASS_FIELD = "all_passed"
NUMERIC_ANNOTATIONS: tuple[object, ...] = (int, float)

FIELD_ANNOTATIONS: dict[FieldType, object] = {
    FieldType.STR: str,
    FieldType.INT: int,
    FieldType.FLOAT: float,
    FieldType.BOOL: bool,
    FieldType.LIST_STR: list[str],
    FieldType.PATH: Path,
}


class StageReport(FrozenModel):
    outcome: Outcome
    questions: str | None = None


REPORT_RESERVED_FIELDS = frozenset(StageReport.model_fields)


class VerdictContradiction(ValueError):
    def __init__(self) -> None:
        super().__init__(f"outcome ok needs {VERIFIER_PASS_FIELD} true on a verifier stage")


class VerifierReport(StageReport):
    goal_met: bool

    @model_validator(mode="after")
    def ok_needs_goal_met(self) -> Self:
        if self.outcome is Outcome.OK and not self.goal_met:
            raise VerdictContradiction
        return self


class AcceptanceContradiction(ValueError):
    def __init__(self) -> None:
        super().__init__(f"outcome ok needs {ACCEPTANCE_PASS_FIELD} true on an acceptance stage")


class AcceptanceReport(StageReport):
    all_passed: bool

    @model_validator(mode="after")
    def ok_needs_all_passed(self) -> Self:
        if self.outcome is Outcome.OK and not self.all_passed:
            raise AcceptanceContradiction
        return self


class VerifyLog(StageReport):
    exit_code: int
    output_tail: str


class RebaseResult(StageReport):
    base_sha: str
    conflicted_files: list[str] = Field(default_factory=list)


BUILTIN_REPORTS: dict[StageKind, type[StageReport]] = {
    StageKind.COMMAND: VerifyLog,
    StageKind.REBASE: RebaseResult,
    StageKind.PUBLISH_PR: StageReport,
}


def report_command(task_id: str, stage: str) -> str:
    return f"code-factory report {task_id} {stage} --file <path to the JSON file>"


def report_model_name(stage_name: str) -> str:
    return "".join(part.capitalize() for part in stage_name.split("_")) + "Report"


def annotation_of(spec: FieldSpec) -> object:
    if spec.type is FieldType.ENUM:
        return Literal.__getitem__(tuple(spec.values or []))
    return FIELD_ANNOTATIONS[spec.type]


def definition_of(spec: FieldSpec) -> tuple[object, FieldInfo]:
    annotation = annotation_of(spec)
    ge, le = spec.minimum, spec.maximum
    if spec.required:
        return annotation, FieldInfo(ge=ge, le=le)
    if spec.default is not None:
        return annotation, FieldInfo(default=spec.default, ge=ge, le=le)
    return Optional.__getitem__(annotation), FieldInfo(default=None, ge=ge, le=le)


def build_report_model(
    model_name: str,
    fields: Mapping[str, FieldSpec],
    base: type[StageReport] = StageReport,
) -> type[StageReport]:
    definitions = {name: definition_of(spec) for name, spec in fields.items()}
    # mypy matches the **dict against every keyword parameter of create_model
    model: type[StageReport] = create_model(  # type: ignore[call-overload]
        model_name, __base__=base, **definitions
    )
    return model


def report_model_for(stage: StageSpec) -> type[StageReport]:
    if stage.kind is not StageKind.AGENT:
        return BUILTIN_REPORTS[stage.kind]
    if stage.produces is None:
        return StageReport
    base: type[StageReport] = StageReport
    if stage.verifier:
        base = VerifierReport
    elif stage.acceptance:
        base = AcceptanceReport
    return build_report_model(report_model_name(stage.name), stage.produces.fields, base)


def numeric_field_names(model: type[StageReport]) -> frozenset[str]:
    names: set[str] = set()
    for name, info in model.model_fields.items():
        annotation = info.annotation
        members = get_args(annotation) or (annotation,)
        concrete = [member for member in members if member is not type(None)]
        if len(concrete) == 1 and concrete[0] in NUMERIC_ANNOTATIONS:
            names.add(name)
    return frozenset(names)
