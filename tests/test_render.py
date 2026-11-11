import pytest
import yaml

from code_factory.models import FieldSpec, FieldType, ProducesSpec, StageKind, StageSpec
from code_factory.pipeline import default_pipeline, read_prompt
from code_factory.render import (
    PrBodyInputs,
    PromptInputs,
    artifact_block,
    produces_schema_text,
    render_pr_body,
    render_stage_message,
    report_contract,
)

STAGE = StageSpec(
    name="write",
    kind=StageKind.AGENT,
    prompt="write.md",
    consumes=["brief"],
    produces=ProducesSpec(name="doc", fields={"title": FieldSpec(type=FieldType.STR)}),
)
TWO_ARTIFACTS = STAGE.model_copy(update={"consumes": ["spec", "plan"]})
CONTRACT = "When done, run:\n\ncode-factory report T-0001 write --file <path to the JSON file>\n"


def inputs(feedback: str = "fix the title", **artifacts: str) -> PromptInputs:
    return PromptInputs("T-0001", artifacts, feedback, produces_schema_text(STAGE))


def test_message_fills_the_consumed_artifacts_and_the_builtins() -> None:
    template = "$task | $brief | $feedback | $produces_schema"

    message = render_stage_message(STAGE, template, inputs(brief="the brief"))

    assert message.startswith("T-0001 | the brief | fix the title | {")
    assert '"title"' in message


def test_message_does_not_substitute_inside_substituted_values() -> None:
    message = render_stage_message(STAGE, "$brief", inputs(brief="costs $5 and $task"))

    assert message == f"costs $5 and $task\n\n{CONTRACT}"


def test_message_needs_every_consumed_artifact() -> None:
    with pytest.raises(KeyError, match="brief"):
        render_stage_message(STAGE, "$task", inputs())


def test_message_rejects_a_placeholder_nobody_provides() -> None:
    with pytest.raises(KeyError, match="spec"):
        render_stage_message(STAGE, "$spec", inputs(brief="b"))


def test_message_ends_with_the_runner_appended_report_contract() -> None:
    message = render_stage_message(STAGE, "Do it.\n\n\n", inputs(brief="b"))

    assert message == f"Do it.\n\n{CONTRACT}"
    assert message.count("code-factory report") == 1


def test_report_contract_names_the_task_and_the_stage() -> None:
    assert report_contract("T-0007", "plan") == (
        "When done, run:\n\ncode-factory report T-0007 plan --file <path to the JSON file>\n"
    )


def test_dollar_dollar_renders_a_literal_dollar() -> None:
    message = render_stage_message(STAGE, "costs $$5 for $task", inputs(brief="b"))

    assert message.startswith("costs $5 for T-0001\n")


def test_braced_placeholder_renders_next_to_text() -> None:
    message = render_stage_message(STAGE, "${task}x", inputs(brief="b"))

    assert message.startswith("T-0001x\n")


def test_back_to_back_placeholders_render_with_nothing_between() -> None:
    message = render_stage_message(
        TWO_ARTIFACTS, "$spec$plan", inputs(spec="SPEC-BLOCK", plan="PLAN-BLOCK")
    )

    assert message.startswith("SPEC-BLOCKPLAN-BLOCK\n")


def test_empty_feedback_and_empty_brief_render_empty_and_keep_the_contract() -> None:
    message = render_stage_message(STAGE, "[$feedback][$brief]", inputs(feedback="", brief=""))

    assert message == f"[][]\n\n{CONTRACT}"


def test_utf8_brief_round_trips_byte_identical() -> None:
    brief = "Привет — ü 漢字"

    message = render_stage_message(STAGE, "$brief", inputs(brief=brief))

    assert message.encode("utf-8").startswith(brief.encode("utf-8") + b"\n")


def test_rendering_twice_gives_identical_text() -> None:
    first = render_stage_message(STAGE, "$brief $feedback", inputs(brief="b"))
    second = render_stage_message(STAGE, "$brief $feedback", inputs(brief="b"))

    assert first == second


def test_artifact_block_keeps_declared_order_and_drops_outcome_and_questions() -> None:
    block = artifact_block(
        {
            "outcome": "ok",
            "goal": "g",
            "questions": None,
            "acceptance_checks": ["make verify"],
            "spec_file": "/store/T-0001/runs/01-discuss/spec_file-spec.md",
        }
    )

    assert block == (
        "goal: g\n"
        "acceptance_checks:\n"
        "- make verify\n"
        "spec_file: /store/T-0001/runs/01-discuss/spec_file-spec.md"
    )
    assert artifact_block({"outcome": "ok", "goal": "g"}) == artifact_block({"goal": "g"})


def test_artifact_block_with_no_fields_beyond_outcome_is_an_empty_mapping() -> None:
    assert artifact_block({"outcome": "ok"}) == "{}"


def test_artifact_block_renders_multi_line_strings_as_literal_blocks() -> None:
    block = artifact_block({"summary": "line1\nline2"})

    assert "summary: |" in block
    assert yaml.safe_load(block) == {"summary": "line1\nline2"}


def test_artifact_block_keeps_non_ascii_text_unescaped() -> None:
    assert artifact_block({"goal": "Привет — 漢字"}) == "goal: Привет — 漢字"


def test_artifact_block_is_stable_across_renders() -> None:
    fields = {"b": 1, "a": ["x", "y"], "c": "z"}

    assert artifact_block(fields) == artifact_block(fields)
    assert artifact_block(fields).splitlines()[0] == "b: 1"


def agent_stage_rows() -> list[object]:
    pipeline = default_pipeline()
    return [
        pytest.param(stage, pipeline.prompts[stage.name], id=stage.name)
        for stage in pipeline.stages
        if stage.kind is StageKind.AGENT
    ]


@pytest.mark.parametrize(("stage", "template"), agent_stage_rows())
def test_every_shipped_agent_prompt_renders_without_a_hard_coded_report_line(
    stage: StageSpec, template: str
) -> None:
    artifacts = {name: f"<{name}>" for name in stage.consumes}
    prompt_inputs = PromptInputs("T-0001", artifacts, "", produces_schema_text(stage))

    message = render_stage_message(stage, template, prompt_inputs)

    assert "code-factory report" not in template
    assert message.endswith(report_contract("T-0001", stage.name))
    assert message.count("code-factory report") == 1


def test_implement_prompt_runs_gsd_quick_validate() -> None:
    template = default_pipeline().prompts["implement"]

    assert "/gsd-quick --validate" in template
    assert "ROADMAP.md" not in template
    assert "STATE.md" not in template


SHIPPED_BODY = read_prompt("pr_body.md", None) or ""


def body_inputs(**artifacts: str) -> PrBodyInputs:
    blocks = {
        "spec": "goal: g",
        "implementation": "summary: done",
        "verify_log": "exit_code: 0",
        "verdict": "goal_met: true",
        "acceptance_report": "all_passed: true",
    }
    return PrBodyInputs("T-0001", {**blocks, **artifacts}, 1.234, 7)


def section(body: str, heading: str) -> str:
    after = body.split(heading, 1)[1]
    return after.split("\n## ", 1)[0]


def test_pr_body_shows_cost_and_run_count() -> None:
    body = render_pr_body(SHIPPED_BODY, body_inputs())

    assert "1.23 USD" in body
    assert "7 runs" in body
    assert body.startswith("# T-0001")


def test_pr_body_proof_section_holds_only_the_runner_verify_log() -> None:
    body = render_pr_body(
        SHIPPED_BODY, body_inputs(verify_log="exit_code: 0\noutput_tail: ok", verdict="CLAIM")
    )

    proof = section(body, "## Proof (runner-produced)")
    assert "exit_code: 0\noutput_tail: ok" in proof
    assert "CLAIM" not in proof
    assert "goal: g" not in proof


def test_pr_body_labels_the_verdict_as_the_reviewers_opinion() -> None:
    body = render_pr_body(SHIPPED_BODY, body_inputs(verdict="goal_met: true"))

    opinion = section(body, "## Reviewer verdict (the verifier's opinion, not proof)")
    assert "goal_met: true" in opinion


def test_pr_body_what_and_why_come_from_spec_and_implementation() -> None:
    body = render_pr_body(SHIPPED_BODY, body_inputs())

    what = section(body, "## What and why")
    assert "goal: g" in what
    assert "summary: done" in what


def test_pr_body_rendering_twice_gives_identical_text() -> None:
    assert render_pr_body(SHIPPED_BODY, body_inputs()) == render_pr_body(
        SHIPPED_BODY, body_inputs()
    )


def test_pr_body_keeps_non_ascii_text() -> None:
    body = render_pr_body(SHIPPED_BODY, body_inputs(spec="goal: Привет — 漢字"))

    assert "goal: Привет — 漢字" in body


def test_pr_body_needs_every_placeholder_to_have_a_value() -> None:
    with pytest.raises(KeyError, match="implementation"):
        render_pr_body(SHIPPED_BODY, PrBodyInputs("T-0001", {"spec": "s"}, 0.0, 1))
