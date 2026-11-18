from pathlib import Path

import pytest
from pydantic import ValidationError

from code_factory.models import (
    FieldSpec,
    FieldType,
    GateMode,
    Outcome,
    ProducesSpec,
    StageKind,
    StageSpec,
)
from code_factory.pipeline import default_pipeline
from code_factory.reports import (
    BUILTIN_REPORTS,
    FIELD_ANNOTATIONS,
    RebaseResult,
    StageReport,
    VerifyLog,
    build_report_model,
    gate_note_labels,
    gate_note_of,
    gate_note_problem,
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
    assert report_model_name("ai_review") == "AiReviewReport"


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


def default_spec_model() -> type[StageReport]:
    discuss = next(stage for stage in default_pipeline().stages if stage.name == "discuss")
    return report_model_for(discuss)


SPEC_FIELDS: dict[str, object] = {
    "goal": "g",
    "acceptance_checks": ["make verify"],
    "spec_file": "spec.md",
    "e2e_waiver": "pure docs change",
}


@pytest.mark.parametrize("ambiguity", [0, 1, 0.2, 0.2000001])
def test_default_spec_accepts_ambiguity_inside_zero_to_one(ambiguity: float) -> None:
    report = parse(default_spec_model(), **SPEC_FIELDS, ambiguity=ambiguity)

    assert report.model_dump()["ambiguity"] == ambiguity


@pytest.mark.parametrize("ambiguity", [-0.0001, 1.0001, 1.5, -0.1])
def test_default_spec_rejects_ambiguity_outside_zero_to_one(ambiguity: float) -> None:
    with pytest.raises(ValidationError, match="ambiguity"):
        parse(default_spec_model(), **SPEC_FIELDS, ambiguity=ambiguity)


def test_bounds_apply_to_optional_fields_with_a_default() -> None:
    model = single_field_model(
        FieldSpec(type=FieldType.INT, required=False, default=1, minimum=0, maximum=3)
    )

    assert parse(model).model_dump()["value"] == 1
    with pytest.raises(ValidationError, match="value"):
        parse(model, value=4)


def test_two_builds_of_the_same_stage_agree() -> None:
    discuss = next(stage for stage in default_pipeline().stages if stage.name == "discuss")

    first, second = report_model_for(discuss), report_model_for(discuss)

    assert first.model_json_schema() == second.model_json_schema()
    assert first is not second


def ai_review_model() -> type[StageReport]:
    stage = next(stage for stage in default_pipeline().stages if stage.name == "ai_review")
    return report_model_for(stage)


def verdict_of(outcome: str, goal_met: bool) -> dict[str, object]:
    return {"outcome": outcome, "goal_met": goal_met, "checks_run": ["make verify"]}


def test_verifier_report_rejects_ok_with_goal_met_false() -> None:
    with pytest.raises(ValidationError, match="outcome ok needs goal_met true"):
        ai_review_model().model_validate(verdict_of("ok", goal_met=False))


@pytest.mark.parametrize(
    ("outcome", "goal_met"),
    [("ok", True), ("fail", False), ("needs_human", False)],
)
def test_verifier_report_accepts_every_other_verdict(outcome: str, goal_met: bool) -> None:
    report = ai_review_model().model_validate(verdict_of(outcome, goal_met))

    assert report.outcome is Outcome(outcome)


def acceptance_model() -> type[StageReport]:
    stage = next(stage for stage in default_pipeline().stages if stage.name == "acceptance_run")
    return report_model_for(stage)


def acceptance_of(outcome: str, all_passed: bool) -> dict[str, object]:
    return {
        "outcome": outcome,
        "cases": ["1. c | ran: x | expected: y | observed: z"],
        "all_passed": all_passed,
    }


def test_acceptance_report_rejects_ok_with_all_passed_false() -> None:
    with pytest.raises(ValidationError, match="outcome ok needs all_passed true"):
        acceptance_model().model_validate(acceptance_of("ok", all_passed=False))


@pytest.mark.parametrize(
    ("outcome", "all_passed"),
    [("ok", True), ("fail", False), ("needs_human", False), ("questions", False)],
)
def test_acceptance_report_accepts_every_other_outcome(outcome: str, all_passed: bool) -> None:
    report = acceptance_model().model_validate(acceptance_of(outcome, all_passed))

    assert report.outcome is Outcome(outcome)


def test_a_non_verifier_stage_with_a_goal_met_field_is_not_constrained() -> None:
    stage = StageSpec(
        name="probe",
        kind=StageKind.AGENT,
        prompt="probe.md",
        produces=ProducesSpec(name="probe", fields={"goal_met": FieldSpec(type=FieldType.BOOL)}),
    )

    report = report_model_for(stage).model_validate({"outcome": "ok", "goal_met": False})

    assert report.outcome is Outcome.OK


def test_the_verifier_report_keeps_the_produces_schema_text_unchanged() -> None:
    stage = next(stage for stage in default_pipeline().stages if stage.name == "ai_review")
    plain = stage.model_copy(update={"verifier": False})

    assert (
        report_model_for(stage).model_json_schema()["properties"]
        == report_model_for(plain).model_json_schema()["properties"]
    )


SHIPPED_NOTE = default_pipeline().gate_note
RUSSIAN_NOTE = "\n".join(
    ["Итог: <что станет иначе>", "Как: <пункты>", "Файл: <путь>", "", "Кратко."]
)
RUSSIAN_LABELS = ["Итог", "Как", "Файл"]


def test_gate_note_labels_come_from_the_template_lines() -> None:
    assert gate_note_labels(SHIPPED_NOTE) == ["Result", "Approach", "Check", "Open", "File"]
    assert gate_note_labels(RUSSIAN_NOTE) == RUSSIAN_LABELS


SHAPED = "\n".join(["Итог: иначе", "Как: так", "Файл: путь"])
BULLETED = "\n".join(["Итог: иначе", "Как:", "- раз", "- два", "Файл: путь"])
NO_HOW = "\n".join(["Итог: иначе", "Файл: путь"])

GATE_NOTE_ROWS = [
    pytest.param(RUSSIAN_NOTE, SHAPED, None, id="every label is accepted"),
    pytest.param(RUSSIAN_NOTE, BULLETED, None, id="bullet lines under a label are accepted"),
    pytest.param(RUSSIAN_NOTE, None, "gate_note is empty", id="missing note"),
    pytest.param(RUSSIAN_NOTE, " \n", "gate_note is empty", id="blank note"),
    pytest.param(RUSSIAN_NOTE, NO_HOW, "lacks the lines " + RUSSIAN_LABELS[1], id="missing label"),
    pytest.param(
        RUSSIAN_NOTE, "\n".join([SHAPED, *["- раз"] * 6]), "has 9 lines, at most 8", id="nine lines"
    ),
    pytest.param("", "anything at all", None, id="no template means no labels"),
]


@pytest.mark.parametrize(("template", "note", "problem"), GATE_NOTE_ROWS)
def test_gate_note_problem(template: str, note: str | None, problem: str | None) -> None:
    found = gate_note_problem(template, note)

    assert found == problem if problem is None else problem in (found or "")


def discuss_stage() -> StageSpec:
    return next(stage for stage in default_pipeline().stages if stage.name == "discuss")


def test_a_human_gate_stage_report_carries_an_optional_gate_note() -> None:
    model = report_model_for(discuss_stage())

    with_note = parse(model, **SPEC_FIELDS, ambiguity=0.1, gate_note="Result: x")
    without = parse(model, **SPEC_FIELDS, ambiguity=0.1)

    assert gate_note_of(with_note) == "Result: x"
    assert gate_note_of(without) is None


def test_a_stage_without_a_human_gate_has_no_gate_note_field() -> None:
    plain = discuss_stage().model_copy(update={"gate": GateMode.NONE})

    with pytest.raises(ValidationError, match="gate_note"):
        parse(report_model_for(plain), **SPEC_FIELDS, ambiguity=0.1, gate_note="Result: x")


def test_a_gated_stage_without_produces_still_takes_a_gate_note() -> None:
    stage = agent_stage(None).model_copy(update={"gate": GateMode.HUMAN})

    report = parse(report_model_for(stage), gate_note="Result: x")

    assert gate_note_of(report) == "Result: x"


def spec_report(**fields: object) -> StageReport:
    return parse(
        default_spec_model(), **{**SPEC_FIELDS, "ambiguity": 0.1, "e2e_waiver": None, **fields}
    )


def test_ok_spec_with_tests_and_no_waiver_is_valid() -> None:
    report = spec_report(e2e_tests=["e2e/login.spec.ts"])

    assert report.model_dump()["e2e_tests"] == ["e2e/login.spec.ts"]


def test_ok_spec_with_waiver_and_no_tests_is_valid() -> None:
    report = spec_report(e2e_waiver="docs only")

    assert report.model_dump()["e2e_waiver"] == "docs only"


def test_ok_spec_with_both_is_rejected() -> None:
    with pytest.raises(ValidationError, match="not both"):
        spec_report(e2e_tests=["e2e/login.spec.ts"], e2e_waiver="docs only")


@pytest.mark.parametrize("waiver", [None, "", "   "])
def test_ok_spec_with_neither_is_rejected(waiver: str | None) -> None:
    with pytest.raises(ValidationError, match="e2e test"):
        spec_report(e2e_tests=[], e2e_waiver=waiver)


@pytest.mark.parametrize(
    "path",
    ["../x.spec.ts", "/abs/x.py", "-rf", "./e2e/a.spec.ts", "e2e//a.ts", "e2e/", "e2e/./a.ts", "."],
)
def test_declared_test_path_must_be_repo_relative(path: str) -> None:
    with pytest.raises(ValidationError, match="exact path git prints"):
        spec_report(e2e_tests=[path])


@pytest.mark.parametrize("outcome", ["questions", "needs_human", "fail"])
def test_a_spec_that_is_not_ok_needs_no_e2e_declaration(outcome: str) -> None:
    report = default_spec_model().model_validate(
        {**SPEC_FIELDS, "ambiguity": 0.1, "e2e_waiver": None, "outcome": outcome}
    )

    assert report.outcome is Outcome(outcome)
