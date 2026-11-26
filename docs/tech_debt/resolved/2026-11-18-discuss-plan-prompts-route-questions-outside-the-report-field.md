# Discuss and plan prompts send questions to fields the manager does not read

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: re-review of fix wave 2 of the manager agent
Related files:
- src/code_factory/prompts/discuss.md (line ~52, `open_questions`)
- src/code_factory/prompts/plan.md (line ~38, "in your summary")
- src/code_factory/render.py (the autonomous no-asking paragraph)
- src/code_factory/reports.py (`StageReport.questions`, required `produces` fields)

## Context
The runner only writes the task's questions file and blocks the task from a report with outcome `questions` and the
`questions` text. discuss.md tells the agent to put open questions in `open_questions` and plan.md in its summary, so a
question raised that way never reaches the manager as a `questions` block; it reaches the human gate as spec text. In
autonomous mode every agent stage now also says "report outcome `questions`", which agrees with the runner but not with
those two prompts. A `questions` report still has to fill the stage's required `produces` fields (placeholders). The
rebase conflict message and the stage nudge carry no no-asking paragraph and rely on the earlier turn.

## Why it matters
The manager's `answer` path is rarely reachable in practice, and an agent given two channels may fill both or neither.
Nothing breaks: the question still reaches a gate or the human.

## Next step
Align discuss.md and plan.md with the `questions` outcome (or say explicitly that open questions belong in the spec for
the gate to read), and decide whether a `questions` report may omit required `produces` fields.
