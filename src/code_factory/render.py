import json
from collections.abc import Mapping
from dataclasses import dataclass
from string import Template

import yaml

from code_factory.models import StageSpec
from code_factory.reports import REPORT_RESERVED_FIELDS, report_command, report_model_for


@dataclass(frozen=True)
class PromptInputs:
    task_id: str
    artifacts: Mapping[str, str]
    feedback: str
    produces_schema: str


class ArtifactDumper(yaml.SafeDumper):
    pass


def represent_text(dumper: yaml.SafeDumper, text: str) -> yaml.ScalarNode:
    style = "|" if "\n" in text else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", text, style=style)


ArtifactDumper.add_representer(str, represent_text)


def produces_schema_text(stage: StageSpec) -> str:
    return json.dumps(report_model_for(stage).model_json_schema(), indent=2)


def artifact_block(fields: Mapping[str, object]) -> str:
    shown = {name: value for name, value in fields.items() if name not in REPORT_RESERVED_FIELDS}
    dumped = yaml.dump(shown, Dumper=ArtifactDumper, sort_keys=False, allow_unicode=True)
    return dumped.rstrip("\n")


def report_contract(task_id: str, stage: str) -> str:
    return f"When done, run:\n\n{report_command(task_id, stage)}\n"


def render_stage_message(stage: StageSpec, template: str, inputs: PromptInputs) -> str:
    values = {name: inputs.artifacts[name] for name in stage.consumes}
    values.update(
        task=inputs.task_id, feedback=inputs.feedback, produces_schema=inputs.produces_schema
    )
    body = Template(template).substitute(values).rstrip("\n")
    return f"{body}\n\n{report_contract(inputs.task_id, stage.name)}"


@dataclass(frozen=True)
class PrBodyInputs:
    task_id: str
    artifacts: Mapping[str, str]
    cost_usd: float
    runs: int


def render_pr_body(template: str, inputs: PrBodyInputs) -> str:
    values = {
        **inputs.artifacts,
        "task": inputs.task_id,
        "cost": f"{inputs.cost_usd:.2f} USD",
        "attempts": str(inputs.runs),
    }
    return Template(template).substitute(values)
