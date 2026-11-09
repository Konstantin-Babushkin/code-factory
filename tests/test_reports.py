from pathlib import Path

import pytest
from pydantic import ValidationError

from code_factory.models import (
    FieldSpec,
    FieldType,
    Outcome,
    ProducesSpec,
    StageKind,
    StageSpec,
)
from code_factory.reports import (
    BUILTIN_REPORTS,
    FIELD_ANNOTATIONS,
    RebaseResult,
    StageReport,
    VerifyLog,
    build_report_model,
    numeric_field_names,
    report_command,
    report_model_for,
    report_model_name,
)

ENUM_VALUES = ["a", "b"]


def spec_of(field_type: FieldType) -> FieldSpec:
    values = ENUM_VALUES if field_type is FieldType.ENUM else None
    return FieldSpec(type=field_type, values=values)


def single_field_model(spec: FieldSpec) -> type[StageReport]:
    return build_report_model("ProbeReport", {"value": spec})


def parse(model: type[StageReport], **fields: object) -> StageReport:
    return model.model_validate({"outcome": "ok", **fields})


ACCEPT_ROWS = [
    pytest.param(FieldType.STR, "x", "x", id="str field accepts 'x'"),
    pytest.param(FieldType.INT, 3, 3, id="int field accepts 3"),
    pytest.param(FieldType.FLOAT, 0.5, 0.5, id="float field accepts 0.5"),
    pytest.param(FieldType.BOOL, True, True, id="bool field accepts true"),
    pytest.param(FieldType.ENUM, "a", "a", id="enum field accepts a listed value"),
    pytest.param(FieldType.LIST_STR, ["a"], ["a"], id="list[str] field accepts ['a']"),
    pytest.param(FieldType.PATH, "spec.md", Path("spec.md"), id="path field makes a Path"),
]

REJECT_ROWS = [
    pytest.param(FieldType.STR, 3, id="str field rejects 3"),
    pytest.param(FieldType.INT, "x", id="int field rejects 'x'"),
    pytest.param(FieldType.FLOAT, "x", id="float field rejects 'x'"),
    pytest.param(FieldType.BOOL, "maybe", id="bool field rejects 'maybe'"),
    pytest.param(FieldType.ENUM, "z", id="enum field rejects an unlisted value"),
    pytest.param(FieldType.LIST_STR, "a", id="list[str] field rejects a bare string"),
    pytest.param(FieldType.PATH, 3, id="path field rejects 3"),
]


def test_every_field_type_has_an_accept_row_a_reject_row_and_an_annotation() -> None:
    assert {row.values[0] for row in ACCEPT_ROWS} == set(FieldType)
    assert {row.values[0] for row in REJECT_ROWS} == set(FieldType)
    assert set(FIELD_ANNOTATIONS) | {FieldType.ENUM} == set(FieldType)


@pytest.mark.parametrize(("field_type", "valid", "expected"), ACCEPT_ROWS)
def test_required_field_accepts_valid_value(
    field_type: FieldType, valid: object, expected: object
) -> None:
    model = single_field_model(spec_of(field_type))

    assert parse(model, value=valid).model_dump()["value"] == expected


@pytest.mark.parametrize(("field_type", "invalid"), REJECT_ROWS)
def test_required_field_rejects_invalid_value(field_type: FieldType, invalid: object) -> None:
    model = single_field_model(spec_of(field_type))

    with pytest.raises(ValidationError):
        parse(model, value=invalid)


def test_required_field_missing_is_rejected() -> None:
    model = single_field_model(FieldSpec(type=FieldType.STR))

    with pytest.raises(ValidationError):
        parse(model)


def test_optional_field_without_default_is_none_when_missing() -> None:
    model = single_field_model(FieldSpec(type=FieldType.STR, required=False))

    assert parse(model).model_dump()["value"] is None


def test_optional_field_with_default_uses_the_default_when_missing() -> None:
    model = single_field_model(FieldSpec(type=FieldType.LIST_STR, required=False, default=[]))

    assert parse(model).model_dump()["value"] == []


def test_optional_field_still_validates_a_given_value() -> None:
    model = single_field_model(FieldSpec(type=FieldType.INT, required=False))

    with pytest.raises(ValidationError):
        parse(model, value="x")


BUILT_MODELS = [
    pytest.param(single_field_model(FieldSpec(type=FieldType.STR)), {"value": "x"}, id="built"),
    pytest.param(StageReport, {}, id="StageReport"),
    pytest.param(VerifyLog, {"exit_code": 0, "output_tail": ""}, id="VerifyLog"),
    pytest.param(RebaseResult, {"base_sha": "abc"}, id="RebaseResult"),
]


@pytest.mark.parametrize(("model", "fields"), BUILT_MODELS)
class TestEveryReportModel:
    def test_outcome_accepts_each_outcome(
        self, model: type[StageReport], fields: dict[str, object]
    ) -> None:
        for outcome in Outcome:
            assert model.model_validate({"outcome": outcome.value, **fields}).outcome is outcome

    def test_outcome_is_required(self, model: type[StageReport], fields: dict[str, object]) -> None:
        with pytest.raises(ValidationError):
            model.model_validate(fields)

    def test_outcome_rejects_maybe(
        self, model: type[StageReport], fields: dict[str, object]
    ) -> None:
        with pytest.raises(ValidationError):
            model.model_validate({"outcome": "maybe", **fields})

    def test_extra_keys_are_rejected(
        self, model: type[StageReport], fields: dict[str, object]
    ) -> None:
        with pytest.raises(ValidationError):
            model.model_validate({"outcome": "ok", "surprise": 1, **fields})

    def test_instances_are_frozen(
        self, model: type[StageReport], fields: dict[str, object]
    ) -> None:
        report = model.model_validate({"outcome": "ok", **fields})

        with pytest.raises(ValidationError):
            report.outcome = Outcome.FAIL  # type: ignore[misc]  # mypy sees the frozen field


def test_json_schema_lists_outcome_as_required() -> None:
    schema = single_field_model(FieldSpec(type=FieldType.STR)).model_json_schema()

    assert "outcome" in schema["required"]
    assert "value" in schema["required"]


def test_json_schema_shows_enum_values() -> None:
    schema = single_field_model(spec_of(FieldType.ENUM)).model_json_schema()

    assert schema["properties"]["value"]["enum"] == ENUM_VALUES


def test_report_model_name_is_camel_cased_with_suffix() -> None:
    assert report_model_name("verify_review") == "VerifyReviewReport"


def agent_stage(produces: ProducesSpec | None) -> StageSpec:
    return StageSpec(name="think", kind=StageKind.AGENT, prompt="think.md", produces=produces)


def test_report_model_for_agent_builds_from_produces_fields() -> None:
    produces = ProducesSpec(name="idea", fields={"score": FieldSpec(type=FieldType.FLOAT)})

    model = report_model_for(agent_stage(produces))

    assert sorted(model.model_fields) == ["outcome", "questions", "score"]


def test_report_model_for_agent_without_produces_is_the_bare_report() -> None:
    assert report_model_for(agent_stage(None)) is StageReport


@pytest.mark.parametrize(
    ("kind", "field_names"),
    [
        pytest.param(
            StageKind.COMMAND, ["exit_code", "outcome", "output_tail", "questions"], id="command"
        ),
        pytest.param(
            StageKind.REBASE, ["base_sha", "conflicted_files", "outcome", "questions"], id="rebase"
        ),
        pytest.param(StageKind.PUBLISH_PR, ["outcome", "questions"], id="publish_pr"),
    ],
)
def test_report_model_for_non_agent_kinds_uses_the_builtin(
    kind: StageKind, field_names: list[str]
) -> None:
    model = report_model_for(StageSpec(name="step", kind=kind))

    assert model is BUILTIN_REPORTS[kind]
    assert sorted(model.model_fields) == field_names


def test_rebase_result_defaults_conflicted_files_to_empty() -> None:
    result = RebaseResult.model_validate({"outcome": "ok", "base_sha": "abc"})

    assert result.conflicted_files == []


@pytest.mark.parametrize(
    ("spec", "is_numeric"),
    [
        pytest.param(FieldSpec(type=FieldType.INT), True, id="int"),
        pytest.param(FieldSpec(type=FieldType.FLOAT), True, id="float"),
        pytest.param(FieldSpec(type=FieldType.FLOAT, required=False), True, id="optional float"),
        pytest.param(FieldSpec(type=FieldType.BOOL), False, id="bool"),
        pytest.param(FieldSpec(type=FieldType.STR), False, id="str"),
    ],
)
def test_numeric_field_names(spec: FieldSpec, is_numeric: bool) -> None:
    names = numeric_field_names(single_field_model(spec))

    assert ("value" in names) is is_numeric
    assert "outcome" not in names


def test_report_questions_default_to_none_and_carry_the_text() -> None:
    assert StageReport.model_validate({"outcome": "ok"}).questions is None
    asked = StageReport.model_validate({"outcome": "questions", "questions": "Which DB?"})
    assert asked.questions == "Which DB?"


@pytest.mark.parametrize(("model", "fields"), BUILT_MODELS)
def test_every_report_model_accepts_questions(
    model: type[StageReport], fields: dict[str, object]
) -> None:
    report = model.model_validate({"outcome": "questions", "questions": "Which DB?", **fields})
    assert report.questions == "Which DB?"
    assert model.model_validate({"outcome": "ok", **fields}).questions is None


def test_report_command_is_the_one_call_text() -> None:
    assert (
        report_command("T-0007", "plan")
        == "code-factory report T-0007 plan --file <path to the JSON file>"
    )
