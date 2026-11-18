import re
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Literal, Optional, Self, get_args

from pydantic import Field, TypeAdapter, ValidationError, create_model, model_validator
from pydantic.fields import FieldInfo

from code_factory.models import (
    FieldSpec,
    FieldType,
    FrozenModel,
    GateMode,
    Outcome,
    RepoPath,
    StageKind,
    StageSpec,
)

REPORT_FILE = "report.json"
VERIFIER_PASS_FIELD = "goal_met"
ACCEPTANCE_PASS_FIELD = "all_passed"
NUMERIC_ANNOTATIONS: tuple[object, ...] = (int, float)
GATE_NOTE_FIELD = "gate_note"
GATE_NOTE_MAX_LINES = 8
GATE_NOTE_LABEL = re.compile(r"^([^:<\n]+):\s*<", re.MULTILINE)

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


REPORT_RESERVED_FIELDS = frozenset(StageReport.model_fields) | {GATE_NOTE_FIELD}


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


REPO_PATHS = TypeAdapter(list[RepoPath])


class E2eBothDeclared(ValueError):
    def __init__(self) -> None:
        super().__init__("declare e2e tests or an e2e waiver, not both")


class E2eNoneDeclared(ValueError):
    def __init__(self) -> None:
        super().__init__("declare at least one e2e test file or give an e2e waiver")


class E2eTestPathInvalid(ValueError):
    def __init__(self, detail: str) -> None:
        super().__init__(
            f"e2e_tests must be repo-relative paths, written as the exact path git prints: {detail}"
        )


class E2eTestPathNotCanonical(E2eTestPathInvalid):
    def __init__(self, path: str) -> None:
        super().__init__(f"not canonical: {path!r}")


class E2eDeclarationReport(StageReport):
    e2e_tests: list[str] = Field(default_factory=list)
    e2e_waiver: str | None = None

    @model_validator(mode="after")
    def ok_needs_tests_or_waiver(self) -> Self:
        if self.outcome is not Outcome.OK:
            return self
        has_waiver = bool(self.e2e_waiver and self.e2e_waiver.strip())
        if has_waiver and self.e2e_tests:
            raise E2eBothDeclared
        if not has_waiver and not self.e2e_tests:
            raise E2eNoneDeclared
        try:
            REPO_PATHS.validate_python(self.e2e_tests)
        except ValidationError as error:
            raise E2eTestPathInvalid(error.errors()[0]["msg"]) from error
        for path in self.e2e_tests:
            if path == "." or PurePosixPath(path).as_posix() != path:
                raise E2eTestPathNotCanonical(path)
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
    is_gated = stage.gate is GateMode.HUMAN
    if stage.produces is None and not is_gated:
        return StageReport
    base: type[StageReport] = StageReport
    if stage.verifier:
        base = VerifierReport
    elif stage.acceptance:
        base = AcceptanceReport
    elif stage.declares_e2e:
        base = E2eDeclarationReport
    fields = dict(stage.produces.fields) if stage.produces else {}
    if is_gated:
        fields[GATE_NOTE_FIELD] = FieldSpec(type=FieldType.STR, required=False)
    return build_report_model(report_model_name(stage.name), fields, base)


def gate_note_of(report: StageReport) -> str | None:
    note: object = getattr(report, GATE_NOTE_FIELD, None)
    return note if isinstance(note, str) else None


def gate_note_labels(template: str) -> list[str]:
    return [match.group(1).strip() for match in GATE_NOTE_LABEL.finditer(template)]


def gate_note_problem(template: str, note: str | None) -> str | None:
    lines = [line.strip() for line in (note or "").splitlines() if line.strip()]
    if not lines:
        return f"{GATE_NOTE_FIELD} is empty: write the note the human reads at the gate"
    if len(lines) > GATE_NOTE_MAX_LINES:
        return f"{GATE_NOTE_FIELD} has {len(lines)} lines, at most {GATE_NOTE_MAX_LINES}"
    written = {line.split(":", 1)[0].strip() for line in lines if ":" in line}
    missing = [label for label in gate_note_labels(template) if label not in written]
    if missing:
        return f"{GATE_NOTE_FIELD} lacks the lines {', '.join(missing)}"
    return None


def numeric_field_names(model: type[StageReport]) -> frozenset[str]:
    names: set[str] = set()
    for name, info in model.model_fields.items():
        annotation = info.annotation
        members = get_args(annotation) or (annotation,)
        concrete = [member for member in members if member is not type(None)]
        if len(concrete) == 1 and concrete[0] in NUMERIC_ANNOTATIONS:
            names.add(name)
    return frozenset(names)
