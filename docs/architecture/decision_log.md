# Decision log

Locked decisions. Cite by id (L01, L02, ...). Agents must not re-litigate a
logged decision; to change one, add a new entry that supersedes it.

## L01 — Stack

Python 3.14 + uv, mypy strict, ruff, pytest, import-linter. Reason: typed
boundaries (Pydantic-style schemas for task files and agent outputs), easy
subprocess/git orchestration, matches the operator's house values.

## L02 — Standalone, dev-only tool

code-factory is its own repo, used only by developers, like a library/tool for
building software. It drives work in *target* repos; it is never deployed as a
service. Reason: operator decision (2026-11-06).

## L03 — File-based task store, one writer

Tasks are a data structure in a dedicated directory (inside or outside the
target repo, set by config): one directory per task. The runner is the only
writer of task state; agents write only their stage artifacts. Reason: durable,
diffable, readable by agents and humans without a server; single writer avoids
the multi-writer drift observed in Gas Town.

## L04 — Alignment gate is configurable, human approval by default

Before implementation, an agent restates the task as a spec with acceptance
checks. By default the human approves it before work starts; the gate mode is
configurable. Reason: operator decision (2026-11-06); practitioner reports name
review bandwidth as the bottleneck, so human effort moves to the spec.

## L05 — WIP cap on work awaiting human review

New implementation work pauses while the number of tasks awaiting final human
review is at the cap. Cap is configurable in the 5-10 range. Reason: operator
decision (2026-11-06); limits stale branches and review rot.

## L06 — Dogfood: first target repo is code-factory itself

v0 is built by hand (gsd); once the loop works, code-factory processes its own
backlog. The runner executes from a pinned install, not from the working tree it
is modifying. Reason: operator decision (2026-11-06).

## L07 — Deterministic tick, LLM watchdog

`code-factory tick` is plain Python and owns every task state transition. A
watchdog agent woken by a T3 scheduled task runs `tick`, reads `status --json`,
diagnoses stuck/failed tasks and escalates; it never edits task files. Any
scheduler (cron, systemd) can call `tick`. Reason: an LLM driving transitions is
nondeterministic, spends tokens every tick and can invent a transition; Gas Town
moved its patrols into code for the same reason. Operator decision (2026-11-06).

## L08 — One task = one T3 thread; tick sends stages

Each task runs in its own T3 Code thread with its own worktree
(`t3 thread start --worktree --branch --json`). Tick drives the thread one
message per stage (`t3 thread send`) and polls it (`t3 thread show --json`).
The thread's agent may delegate inside the stage (e.g. verify → Codex via
delegate_task). Stage results come back through `code-factory report`, which
validates them and lets the runner write state (L03). Reason: every task is
watchable live in T3; transitions stay in code (L07). Operator decision
(2026-11-06).

## L09 — Spec format: own prompt + schema

The align stage uses a code-factory prompt template and a validated spec schema
(goal, non-goals, acceptance checks as commands, open questions), not
`gsd-spec-phase`. gsd is used inside the implement stage only. Reason: no
per-task gsd roadmap scaffolding, no coupling to gsd internals. Operator
decision (2026-11-06).

## L10 — Container from day one

Agents never run on the operator's host. One Docker image `factory` runs
`t3 serve` + claude + codex + gsd-core (pinned) + git + uv + code-factory,
linked into the operator's T3 as an environment. Worktrees, task store and agent
sessions live only inside it; secrets are passed in explicitly. Reason: agents
run unattended with bypass permissions; a worktree isolates git, not the machine.
Operator decision (2026-11-06): no saving on infra and monitoring.

## L11 — Monitoring baseline: structured logs + status + Telegram alerts

Structured JSON logs (task, stage, attempt, thread id, cost), `status --json`,
an append-only transition journal per task, and Telegram bot alerts on
`blocked`, `failed`, `awaiting_approval`, `awaiting_review`, budget breach, and
tick silence. No metrics stack in v0. Reason: operator decision (2026-11-06).

## L12 — Final review via draft PR on GitHub

When a task reaches `awaiting_review`, the runner pushes `cf/<task>` and opens a
draft PR carrying the spec, verifier verdict, verify output and cost. The target
repo's CI is an extra gate. The operator merges; code-factory never merges.
Reason: review from any device, CI as a second gate. Operator decision
(2026-11-06).

## L13 — Task store lives outside the target repo

Default task store: a container volume, e.g. `/factory/tasks/<repo>/`. Task
history never enters the target repo's git; agents cannot commit it by accident.
Backup = volume snapshot. Reason: operator decision (2026-11-06).

## L14 — Prompt templates use stdlib `string.Template`

Stage prompts are `string.Template` files rendered with `substitute()` (fails on
unknown variables). No loops or conditionals in templates; logic stays in code.
Reason: no new dependency. Operator decision (2026-11-06).

## L15 — Runtime dependencies: pydantic + pyyaml

Task files, config, journal entries and agent outputs are pydantic v2 models;
YAML files are read with `yaml.safe_load` and written with `yaml.safe_dump`.
Dev-only additions: `types-PyYAML` and the pydantic mypy plugin for mypy strict.
Reason: stdlib has no YAML parser, and hand-written validation of nested task
and config shapes (enums, datetimes, leases) is more code and more bugs than a
schema library. Operator decision (2026-11-06).

## L16 — M1 gap resolutions

Gaps found when ingesting the design for Phase 1, closed as follows:

- D-01: optional `factory.yaml` key `stage_caps` per stage; a missing stage
  means only `max_running` applies.
- D-02: task store from `--tasks-dir`, else env `CODE_FACTORY_TASKS_DIR`; no
  implicit default path.
- D-03: `reject` from `awaiting_review` goes to `implementing`, with
  `--respec` to `queued`; from `awaiting_approval` to `queued`; notes are
  appended to `brief.md`.
- D-04: `Task.resume_state` is set on entering `held`/`blocked` and cleared on
  leaving; `hold` is refused on `held` and `blocked`.
- D-05: `cancel` is allowed from any non-terminal state (terminal = `done`,
  `cancelled`).
- D-06: `FactoryConfig` requires only `target`; every other section is
  optional until a later phase uses it.
- D-07: `Task` gains `title` and `created_at`; ids are `T-NNNN` (max + 1);
  slug is lowercase ascii, non-alphanumeric runs become `-`, max 40 chars.
- D-08: `task.yaml` is written atomically before its `journal.jsonl` line, so
  a crash loses at most one journal line, never task state.

Reason: closes M1 gaps found at ingest. Operator decision (Phase 1 plan
review, 2026-11-06).

## L17 — `init` creates the T3 project (O10)

`code-factory init` registers the target checkout as a T3 project
(`t3 project add <checkout>`); the operator does not do it by hand.

Reason: one setup step instead of two, and the conveyor can't start a task
thread without the project. Operator decision (2026-11-06).
