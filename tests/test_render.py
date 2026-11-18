from string import Template

import pytest
import yaml

from code_factory.models import (
    FieldSpec,
    FieldType,
    GateMode,
    ProducesSpec,
    PrRole,
    StageKind,
    StageSpec,
)
from code_factory.pipeline import default_pipeline, read_prompt
from code_factory.render import (
    ARTIFACT_LIMIT,
    BODY_LIMIT,
    NOTE_LIMIT,
    SUMMARY_LIMIT,
    PrArtifact,
    PrBodyInputs,
    PromptInputs,
    artifact_block,
    artifact_markdown,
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


def test_a_human_gate_stage_message_asks_with_buttons_right_after_the_report() -> None:
    gated = STAGE.model_copy(update={"gate": GateMode.HUMAN})

    message = render_stage_message(gated, "Do it.", inputs(brief="b"))

    assert "Do not wait for the human to write first" in message
    assert "Put the note in the report's `gate_note` field" in message
    assert "Post the `gate_note` text, word for word, as a chat message" in message
    assert 'one question whose text is the same note, then a blank line, then "Approve write?"' in (
        message
    )
    assert '"Approve" and "Reject"' in message
    assert "plain message instead of a button result" in message
    assert "`code-factory gate T-0001 approve` or `reject`" in message
    assert "the runner already applied the click, so end your turn" in message
    assert "then ask with the buttons again" in message
    assert "code-factory gate T-0001 reject --notes" in message
    assert message.endswith(CONTRACT)


def test_the_gate_note_shape_is_shown_when_the_pipeline_has_one() -> None:
    gated = STAGE.model_copy(update={"gate": GateMode.HUMAN})

    message = render_stage_message(gated, "Do it.", inputs(brief="b"), "Done: <one line>\n")

    assert "Write it in this shape:\n\nDone: <one line>\n\n## After you report" in message
    assert message.count("Done: <one line>") == 1


def test_no_gate_note_shape_without_a_note() -> None:
    gated = STAGE.model_copy(update={"gate": GateMode.HUMAN})

    assert "in this shape" not in render_stage_message(gated, "Do it.", inputs(brief="b"))


def test_a_stage_without_a_human_gate_gets_no_gate_paragraph() -> None:
    assert "gate" not in render_stage_message(STAGE, "Do it.", inputs(brief="b"))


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


@pytest.mark.parametrize(
    ("stage_name", "path"),
    [
        ("discuss", ".code-factory/T-0001/spec.md"),
        ("plan", ".code-factory/T-0001/plan.md"),
    ],
)
def test_spec_and_plan_prompts_name_a_worktree_relative_file(stage_name: str, path: str) -> None:
    pipeline = default_pipeline()
    stage = next(stage for stage in pipeline.stages if stage.name == stage_name)
    artifacts = {name: f"<{name}>" for name in stage.consumes}
    prompt_inputs = PromptInputs("T-0001", artifacts, "", produces_schema_text(stage))

    message = render_stage_message(stage, pipeline.prompts[stage_name], prompt_inputs)

    assert path in message
    assert "task directory" not in message


SHIPPED_BODY = read_prompt("pr_body.md", ()) or ""
ROLES = {"headline": PrRole.SUMMARY, "notes": PrRole.NOTE, "secret_id": PrRole.HIDDEN}


def artifact(
    name: str,
    fields: dict[str, object],
    kind: StageKind = StageKind.AGENT,
    roles: dict[str, PrRole] | None = None,
) -> PrArtifact:
    return PrArtifact(name=name, kind=kind, fields=fields, roles=ROLES if roles is None else roles)


def body(*consumed: PrArtifact, has_gates: bool = True, debt: str | None = None) -> str:
    inputs = PrBodyInputs(
        "T-0001",
        {item.name: artifact_markdown(item) for item in consumed},
        1.234,
        7,
        consumed=consumed,
        has_gates=has_gates,
        debt_source=debt,
    )
    return render_pr_body(SHIPPED_BODY, inputs)


def test_the_visible_part_is_the_summary_then_the_gates_line_and_details() -> None:
    text = body(artifact("spec", {"headline": "Adds a bullet to the guide.", "goal": "long"}))

    lines = text.splitlines()
    assert lines[0] == "Adds a bullet to the guide."
    assert lines[2] == "\u2705 Checks passed"
    assert lines[4] == "<details><summary>Details</summary>"


def test_the_summary_is_clipped_to_one_short_line() -> None:
    text = body(artifact("spec", {"headline": "word " * 100}))

    first = text.splitlines()[0]
    assert len(first) == SUMMARY_LIMIT
    assert first.endswith("\u2026")


def test_the_gates_line_is_absent_when_the_pipeline_has_no_gate_stage() -> None:
    assert "Checks passed" not in body(artifact("spec", {"goal": "g"}), has_gates=False)


def test_the_debt_line_names_the_backlog_item_only_for_a_fed_task() -> None:
    fed = body(artifact("spec", {"goal": "g"}), debt="docs/tech_debt/active/x.md")

    assert "Closes debt: docs/tech_debt/active/x.md" in fed
    assert "Closes debt" not in body(artifact("spec", {"goal": "g"}))


def test_notes_show_two_clipped_lines_and_count_the_rest() -> None:
    notes = ["first", "second " + "x" * 200, "third"]

    text = body(artifact("verdict", {"notes": notes}))

    shown = text.split("\u26a0 Before you merge\n")[1].split("\n\n")[0].splitlines()
    assert shown[0] == "- first"
    assert len(shown[1]) == len("- ") + NOTE_LIMIT
    assert shown[2] == "- and 1 more in Details"


def test_no_notes_means_no_notes_block() -> None:
    assert "Before you merge" not in body(artifact("verdict", {"notes": []}))


def test_details_skip_hidden_empty_and_reserved_fields() -> None:
    fields: dict[str, object] = {
        "outcome": "ok",
        "secret_id": "HIDDEN-VALUE",
        "empty": [],
        "none": None,
        "goal": "g",
    }

    details = body(artifact("spec", fields)).split("<details>")[1]

    assert "- goal: g" in details
    for absent in ("HIDDEN-VALUE", "empty", "none", "outcome"):
        assert absent not in details


def test_a_command_artifact_shows_the_exit_code_and_the_last_output_line() -> None:
    log = artifact(
        "verify_log",
        {"exit_code": 0, "output_tail": "....\n[100%]\n\n=== 12 passed in 1.0s ===\n"},
        kind=StageKind.COMMAND,
    )

    details = body(log).split("<details>")[1]

    assert "- exit 0 \u2014 12 passed in 1.0s" in details
    assert "[100%]" not in details


def test_a_waived_e2e_log_shows_the_waiver_reason_as_its_line() -> None:
    log = artifact(
        "e2e_log",
        {"exit_code": 0, "output_tail": "waived: rename, no behavior change\n"},
        kind=StageKind.COMMAND,
    )

    details = body(log).split("<details>")[1]

    assert "**e2e_log**\n- exit 0 \u2014 waived: rename, no behavior change" in details


def test_a_labelled_list_item_becomes_nested_bullets() -> None:
    case = "1. cap | ran: make verify | expected: exit 0 | observed: ok | pass"

    details = body(artifact("acceptance_report", {"cases": [case]})).split("<details>")[1]

    assert "  - 1. cap\n    - ran: make verify\n    - expected: exit 0" in details
    assert details.rstrip().endswith("    - observed: ok\n    - pass\n\n</details>".rstrip())


def test_a_shell_pipe_inside_an_item_is_not_split() -> None:
    check = "sed -n '/a/p' f.md | grep -E 'b' -> expected: exit 0"

    details = body(artifact("spec", {"checks": [check]})).split("<details>")[1]

    assert f"  - {check}\n" in details


def test_a_pipe_inside_a_labelled_command_stays_in_that_line() -> None:
    case = "1. c | ran: sed -n 'p' f | grep -E 'x' | expected: exit 0 | pass"

    details = body(artifact("acceptance_report", {"cases": [case]})).split("<details>")[1]

    assert "    - ran: sed -n 'p' f | grep -E 'x'\n" in details


CLIPPED = "\u2026 clipped; full text: `code-factory show T-0001`"


def test_an_artifact_block_over_the_limit_is_clipped_at_a_line_with_a_pointer() -> None:
    lines = [f"{i:03d} " + "z" * 96 for i in range(500)]

    details = body(artifact("acceptance_report", {"cases": lines})).split("<details>")[1]

    pointer = f"{CLIPPED}, file artifacts/acceptance_report.json"
    assert details.count(pointer) == 1
    before = details.split(f"\n{pointer}")[0].splitlines()[-1]
    assert before.startswith("  - ")
    assert len(before) == len("  - ") + 100
    assert details.rstrip().endswith("</details>")


def test_an_artifact_block_at_the_limit_is_unchanged() -> None:
    exact = artifact("a", {"text": "y" * (ARTIFACT_LIMIT - len("**a**\n- text: "))})
    block = artifact_markdown(exact)
    assert len(block) == ARTIFACT_LIMIT

    text = body(exact)

    assert block in text
    assert "clipped" not in text


def test_an_old_style_placeholder_is_clipped_with_the_same_pointer() -> None:
    inputs = PrBodyInputs("T-0001", {"spec": "- goal: g\n" * 20000}, 0.0, 1)

    text = render_pr_body("$task\n\n$spec", inputs)

    assert f"{CLIPPED}, file artifacts/spec.json" in text
    assert len(text) <= ARTIFACT_LIMIT + 200


def test_many_large_artifacts_keep_the_body_under_the_body_limit() -> None:
    many = [artifact(f"a{i}", {"lines": ["z" * 100] * 500}) for i in range(12)]

    text = body(*many)

    assert len(text) <= BODY_LIMIT
    assert text.rstrip().endswith(CLIPPED)


def test_a_block_with_no_newline_is_cut_at_the_limit() -> None:
    inputs = PrBodyInputs("T-0001", {"spec": "q" * 30000}, 0.0, 1)

    text = render_pr_body("$spec", inputs)

    assert text == "q" * ARTIFACT_LIMIT + f"\n{CLIPPED}, file artifacts/spec.json\n"


def test_the_shipped_body_names_no_artifact_so_an_override_needs_no_template() -> None:
    assert not {"spec", "verdict", "verify_log", "acceptance_report"} & set(
        Template(SHIPPED_BODY).get_identifiers()
    )


def test_an_old_style_template_still_gets_artifact_and_cost_placeholders() -> None:
    inputs = PrBodyInputs("T-0001", {"spec": "- goal: g"}, 1.234, 7)

    text = render_pr_body("$task $spec $cost $attempts", inputs)

    assert text == "T-0001 - goal: g 1.23 USD 7\n"


def test_pr_body_rendering_twice_gives_identical_text() -> None:
    first = body(artifact("spec", {"goal": "g"}))

    assert first == body(artifact("spec", {"goal": "g"}))


def test_pr_body_keeps_non_ascii_text() -> None:
    assert "Привет — 漢字" in body(artifact("spec", {"goal": "Привет — 漢字"}))


def test_an_old_style_template_needs_every_placeholder_to_have_a_value() -> None:
    with pytest.raises(KeyError, match="implementation"):
        render_pr_body("$implementation", PrBodyInputs("T-0001", {"spec": "s"}, 0.0, 1))
