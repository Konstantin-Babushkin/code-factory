import json
from collections.abc import Mapping
from dataclasses import dataclass
from string import Template

from code_factory.models import StageSpec
from code_factory.reports import report_model_for


@dataclass(frozen=True)
class PromptInputs:
    task_id: str
    artifacts: Mapping[str, str]
    feedback: str
    produces_schema: str


def produces_schema_text(stage: StageSpec) -> str:
    return json.dumps(report_model_for(stage).model_json_schema(), indent=2)


def render_stage_message(stage: StageSpec, template: str, inputs: PromptInputs) -> str:
    values = {name: inputs.artifacts[name] for name in stage.consumes}
    values.update(
        task=inputs.task_id, feedback=inputs.feedback, produces_schema=inputs.produces_schema
    )
    return Template(template).substitute(values)
