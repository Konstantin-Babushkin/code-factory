import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from string import Template

import yaml

from code_factory.manager import (
    ALLOWED_VERDICTS,
    PRECEDENT_LIMIT,
    AgreementReport,
    CandidateKind,
    VerdictKind,
)
from code_factory.manager_store import DECISIONS_FILE, MANAGER_DIR
from code_factory.models import (
    GATE_APPROVE_LABEL,
    GATE_REJECT_LABEL,
    GateMode,
    PrRole,
    StageKind,
    StageSpec,
)
from code_factory.reports import (
    GATE_NOTE_FIELD,
    REPORT_RESERVED_FIELDS,
    report_command,
    report_model_for,
)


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


def gate_contract(task_id: str, stage: str, note: str, asks_human: bool = True) -> str:
    shape = f" Write it in this shape:\n\n{note.strip()}\n\n" if note.strip() else "\n\n"
    decider = "A human" if asks_human else "The reviewer"
    note_paragraph = (
        "## Gate note\n\n"
        f"{decider} decides this stage from a short note alone; they have not read your file. "
        f"Put the note in the report's `{GATE_NOTE_FIELD}` field: what will change and how "
        f"it is checked. The report command refuses an ok report without it.{shape}"
    )
    after = _human_gate_steps(task_id, stage) if asks_human else MANAGER_GATE_STEPS
    return note_paragraph + after


MANAGER_GATE_STEPS = (
    "## After you report\n\n"
    "The task goes to the manager next. Ask nobody and post nothing as a question. "
    "End your turn once the report command succeeds.\n"
)
NO_ASKING_STEPS = (
    "## Questions\n\n"
    "Never use the AskUserQuestion tool and never wait for a person. If you cannot go on "
    "without an answer, finish by reporting outcome `questions` with the question text in "
    "the report's `questions` field.\n"
)


def _human_gate_steps(task_id: str, stage: str) -> str:
    return (
        "## After you report\n\n"
        "The task then waits for a human decision. Do not wait for the human to write first. "
        "Right after the report command succeeds:\n\n"
        f"1. Post the `{GATE_NOTE_FIELD}` text, word for word, as a chat message.\n"
        "2. Ask with the AskUserQuestion tool: one question whose text is the same note, "
        f'then a blank line, then "Approve {stage}?". The human does not see your thinking, '
        "so the note must be in the question itself. Give exactly two options, "
        f'"{GATE_APPROVE_LABEL}" and "{GATE_REJECT_LABEL}". Wait for the click; never '
        "decide for them.\n"
        f"3. {GATE_APPROVE_LABEL}: end your turn. The runner reads the click and moves the "
        "task on.\n"
        f"4. {GATE_REJECT_LABEL}: ask what to change, wait for the answer, then run "
        f'`code-factory gate {task_id} reject --notes "<what to change, in plain words>"`. '
        "The command checks the click and refuses without one.\n\n"
        "If the human's answer reaches you as a plain message instead of a button result, "
        "the click may still have been recorded. Do not ask again yet. Run "
        f"`code-factory gate {task_id} approve` or `reject`, as they answered. The command "
        "reads the click from the thread. Success: follow step 3 or 4. "
        '"not waiting at a gate": the runner already applied the click, so end your turn. '
        "Refused for no button click: answer the human, then ask with the buttons again.\n"
    )


def render_stage_message(
    stage: StageSpec,
    template: str,
    inputs: PromptInputs,
    gate_note: str = "",
    asks_human: bool = True,
) -> str:
    values = {name: inputs.artifacts[name] for name in stage.consumes}
    values.update(
        task=inputs.task_id, feedback=inputs.feedback, produces_schema=inputs.produces_schema
    )
    body = Template(template).substitute(values).rstrip("\n")
    is_gated = stage.gate is GateMode.HUMAN
    contract = gate_contract(inputs.task_id, stage.name, gate_note, asks_human)
    gate = f"{contract}\n" if is_gated else ""
    # Autonomous answers arrive as a requeue, never inside the thread: an open ask would block it.
    no_asking = "" if asks_human else f"{NO_ASKING_STEPS}\n"
    return f"{body}\n\n{gate}{no_asking}{report_contract(inputs.task_id, stage.name)}"


SUMMARY_LIMIT = 160
NOTE_LIMIT = 120
NOTES_SHOWN = 2
ARTIFACT_LIMIT = 10000
BODY_LIMIT = 65000
CLIP_MARK = "\u2026 clipped; full text: `code-factory show {task}`"
BLANK_RUNS = re.compile(r"\n{3,}")
FIELD_BREAK = re.compile(r" \| (?=[a-z]+: |pass$|fail$)")


@dataclass(frozen=True)
class PrArtifact:
    name: str
    kind: StageKind
    fields: Mapping[str, object]
    roles: Mapping[str, PrRole]


@dataclass(frozen=True)
class PrBodyInputs:
    task_id: str
    artifacts: Mapping[str, str]
    cost_usd: float
    runs: int
    consumed: Sequence[PrArtifact] = ()
    has_gates: bool = False
    debt_source: str | None = None


def _is_empty(value: object) -> bool:
    return value is None or value == "" or value == []


def _clip(text: str, limit: int) -> str:
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= limit else one_line[: limit - 1] + "\u2026"


def _clip_block(text: str, limit: int, task_id: str, name: str) -> str:
    if len(text) <= limit:
        return text
    head = text[:limit]
    cut = head.rfind("\n")
    kept = head[:cut] if cut > 0 else head
    return f"{kept}\n{CLIP_MARK.format(task=task_id)}, file artifacts/{name}.json"


def _clip_body(text: str, task_id: str) -> str:
    if len(text) <= BODY_LIMIT:
        return text
    tail = f"\n{CLIP_MARK.format(task=task_id)}\n"
    return text[: BODY_LIMIT - len(tail)] + tail


def _shown_fields(artifact: PrArtifact) -> list[tuple[str, object]]:
    return [
        (name, value)
        for name, value in artifact.fields.items()
        if name not in REPORT_RESERVED_FIELDS
        and artifact.roles.get(name) is not PrRole.HIDDEN
        and not _is_empty(value)
    ]


def _bullets_of(name: str, value: object) -> list[str]:
    if isinstance(value, list):
        lines = [f"- {name}:"]
        for item in value:
            head, *rest = FIELD_BREAK.split(str(item))
            lines.append(f"  - {head}")
            lines.extend(f"    - {part}" for part in rest)
        return lines
    text = str(value).strip()
    if "\n" in text:
        return [f"- {name}:", *(f"  {line}" for line in text.splitlines())]
    return [f"- {name}: {text}"]


def _command_line(fields: Mapping[str, object]) -> str:
    tail = [line for line in str(fields.get("output_tail", "")).splitlines() if line.strip()]
    result = f" \u2014 {tail[-1].strip().strip('=').strip()}" if tail else ""
    return f"- exit {fields.get('exit_code')}{result}"


def artifact_markdown(artifact: PrArtifact) -> str:
    if artifact.kind is StageKind.COMMAND:
        return f"**{artifact.name}**\n{_command_line(artifact.fields)}"
    lines = [f"**{artifact.name}**"]
    for name, value in _shown_fields(artifact):
        lines.extend(_bullets_of(name, value))
    return "\n".join(lines)


def _values_with_role(consumed: Sequence[PrArtifact], role: PrRole) -> list[str]:
    found: list[str] = []
    for artifact in consumed:
        for name, value in artifact.fields.items():
            if artifact.roles.get(name) is not role or _is_empty(value):
                continue
            items = value if isinstance(value, list) else [value]
            found.extend(str(item) for item in items)
    return found


def _notes_block(consumed: Sequence[PrArtifact]) -> str:
    notes = _values_with_role(consumed, PrRole.NOTE)
    if not notes:
        return ""
    lines = ["\u26a0 Before you merge", *(f"- {_clip(n, NOTE_LIMIT)}" for n in notes[:NOTES_SHOWN])]
    if len(notes) > NOTES_SHOWN:
        lines.append(f"- and {len(notes) - NOTES_SHOWN} more in Details")
    return "\n".join(lines)


def _details_block(consumed: Sequence[PrArtifact], task_id: str) -> str:
    if not consumed:
        return ""
    sections = "\n\n".join(
        _clip_block(artifact_markdown(artifact), ARTIFACT_LIMIT, task_id, artifact.name)
        for artifact in consumed
    )
    return f"<details><summary>Details</summary>\n\n{sections}\n\n</details>"


def render_pr_body(template: str, inputs: PrBodyInputs) -> str:
    summaries = _values_with_role(inputs.consumed, PrRole.SUMMARY)
    clipped = {
        name: _clip_block(text, ARTIFACT_LIMIT, inputs.task_id, name)
        for name, text in inputs.artifacts.items()
    }
    values = {
        **clipped,
        "task": inputs.task_id,
        "cost": f"{inputs.cost_usd:.2f} USD",
        "attempts": str(inputs.runs),
        "summary": _clip(summaries[0], SUMMARY_LIMIT) if summaries else "",
        "debt": f"Closes debt: {inputs.debt_source}" if inputs.debt_source else "",
        "gates": "\u2705 Checks passed" if inputs.has_gates else "",
        "notes": _notes_block(inputs.consumed),
        "details": _details_block(inputs.consumed, inputs.task_id),
    }
    text = BLANK_RUNS.sub("\n\n", Template(template).substitute(values)).strip() + "\n"
    return _clip_body(text, inputs.task_id)


VERDICT_COMMAND = (
    'code-factory --tasks-dir "{tasks_dir}" manager verdict {decision_id} '
    "--file <path to the JSON file>"
)
VERDICT_SHAPE = """{{
  "verdict": "{allowed}",
  "reason": "one plain sentence",
  "clauses": ["the soul clause you rely on, quoted", "..."],
  "reject_notes": "what to change; required for reject, else null",
  "answer_text": "the answer; required for answer, else null"
}}"""
NO_PRECEDENTS = "No precedents yet. Without a precedent, only a clearly cited clause can decide."
NO_ARTIFACTS = "(none)"


@dataclass(frozen=True)
class ManagerPromptInputs:
    decision_id: str
    task_id: str
    stage: str
    kind: CandidateKind
    soul: str
    artifacts: Mapping[str, str]
    precedents: Sequence[str]
    tasks_dir: Path


def _allowed_verdicts(kind: CandidateKind) -> list[str]:
    return [verdict.value for verdict in VerdictKind if verdict in ALLOWED_VERDICTS[kind]]


MIN_FENCE = 3
FENCE_CHAR = "`"


def _fenced(text: str) -> str:
    longest = max((len(run) for run in re.findall(f"{FENCE_CHAR}+", text)), default=0)
    fence = FENCE_CHAR * max(MIN_FENCE, longest + 1)
    return f"{fence}\n{text.strip()}\n{fence}"


def _artifacts_text(artifacts: Mapping[str, str]) -> str:
    if not artifacts:
        return NO_ARTIFACTS
    return "\n\n".join(f"### {name}\n\n{_fenced(text)}" for name, text in artifacts.items())


def _precedents_text(precedents: Sequence[str]) -> str:
    if not precedents:
        return NO_PRECEDENTS
    return "\n\n".join(
        f"Precedent {number}:\n\n{_fenced(text)}"
        for number, text in enumerate(precedents[:PRECEDENT_LIMIT], 1)
    )


def manager_prompt(template: str, inputs: ManagerPromptInputs) -> str:
    allowed = _allowed_verdicts(inputs.kind)
    values = {
        "decision_id": inputs.decision_id,
        "task_id": inputs.task_id,
        "stage": inputs.stage,
        "kind": inputs.kind.value,
        "soul": inputs.soul.strip(),
        "artifacts": _artifacts_text(inputs.artifacts),
        "precedents": _precedents_text(inputs.precedents),
        "allowed_verdicts": ", ".join(allowed),
        "verdict_command": VERDICT_COMMAND.format(
            tasks_dir=inputs.tasks_dir, decision_id=inputs.decision_id
        ),
        "verdict_shape": VERDICT_SHAPE.format(allowed=" | ".join(allowed)),
    }
    return Template(template).substitute(values).rstrip("\n") + "\n"


@dataclass(frozen=True)
class DeskPromptInputs:
    tasks_dir: Path
    soul_path: Path
    soul_starter: str
    global_soul_path: Path | None


GLOBAL_SOUL_UNCONFIGURED = (
    "The customizations directory is not configured, so the global soul file cannot be "
    "located: ask the human where the global soul file lives, then read it and offer to "
    "refine it. If the human says there is none, run the soul interview from the soul "
    "starter below."
)


def _global_soul_instruction(global_soul_path: Path | None) -> str:
    if global_soul_path is None:
        return GLOBAL_SOUL_UNCONFIGURED
    return (
        f"Global soul (read only): {global_soul_path}\n\n"
        f'At the start of every conversation run `test -f "{global_soul_path}"`. If it '
        "exists, read it and offer to refine it with the human. If it does not, tell the "
        "human the path may simply not be visible from this worktree, and ask the human "
        "before you run the soul interview or write anything. The interview uses the soul "
        "starter below."
    )


def desk_prompt(template: str, inputs: DeskPromptInputs) -> str:
    values = {
        "tasks_dir": str(inputs.tasks_dir),
        "soul_path": str(inputs.soul_path),
        "decisions_path": str(inputs.tasks_dir / MANAGER_DIR / DECISIONS_FILE),
        "global_soul": _global_soul_instruction(inputs.global_soul_path),
        "soul_starter": _fenced(inputs.soul_starter),
    }
    return Template(template).substitute(values).rstrip("\n") + "\n"


def agreement_text(report: AgreementReport) -> str:
    return "\n".join(
        [
            f"approve: the human approved {report.approved_agreed} of {report.approved_total}",
            f"reject: the human rejected {report.rejected_agreed} of {report.rejected_total}",
            f"escalate: the human then approved {report.escalated_then_approved}, "
            f"rejected {report.escalated_then_rejected} (neither agreement nor disagreement)",
            f"undecided: {report.undecided_by_human} still waiting for the human",
            f"closed: {report.closed} decisions whose task ended without a human approve or reject",
            f"applied: {report.applied_approved} approve, {report.applied_rejected} reject, "
            f"{report.applied_answered} answer (autonomous)",
        ]
    )


REJECT_NOTES_BLOCK = re.compile(r"^## Reject notes .*?(?=^## |\Z)", re.MULTILINE | re.DOTALL)
ANSWERS_BLOCK = re.compile(r"^## Answers .*?(?=^## |\Z)", re.MULTILINE | re.DOTALL)


def reject_note_blocks(brief: str) -> list[str]:
    return [block.strip() for block in REJECT_NOTES_BLOCK.findall(brief)]


def answer_blocks(answers: str) -> list[str]:
    return [block.strip() for block in ANSWERS_BLOCK.findall(answers)]
