import pytest

from code_factory.models import FieldSpec, FieldType, ProducesSpec, StageKind, StageSpec
from code_factory.render import PromptInputs, produces_schema_text, render_stage_message

STAGE = StageSpec(
    name="write",
    kind=StageKind.AGENT,
    prompt="write.md",
    consumes=["brief"],
    produces=ProducesSpec(name="doc", fields={"title": FieldSpec(type=FieldType.STR)}),
)


def inputs(**artifacts: str) -> PromptInputs:
    return PromptInputs("T-0001", artifacts, "fix the title", produces_schema_text(STAGE))


def test_message_fills_the_consumed_artifacts_and_the_builtins() -> None:
    template = "$task | $brief | $feedback | $produces_schema"

    message = render_stage_message(STAGE, template, inputs(brief="the brief"))

    assert message.startswith("T-0001 | the brief | fix the title | {")
    assert '"title"' in message


def test_message_does_not_substitute_inside_substituted_values() -> None:
    message = render_stage_message(STAGE, "$brief", inputs(brief="costs $5 and $task"))

    assert message == "costs $5 and $task"


def test_message_needs_every_consumed_artifact() -> None:
    with pytest.raises(KeyError, match="brief"):
        render_stage_message(STAGE, "$task", inputs())


def test_message_rejects_a_placeholder_nobody_provides() -> None:
    with pytest.raises(KeyError, match="spec"):
        render_stage_message(STAGE, "$spec", inputs(brief="b"))
