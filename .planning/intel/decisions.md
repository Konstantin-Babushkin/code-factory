# Decisions (ADR intel)

Source: docs/architecture/decision_log.md (single ADR file bundling L01-L14). All entries locked per operator statement; file has no explicit Status field. Reasons preserved verbatim from source.

## L01: Stack
- source: docs/architecture/decision_log.md
- status: locked
- decision: Python 3.14 + uv, mypy strict, ruff, pytest, import-linter. Typed boundaries via "Pydantic-style schemas" for task files and agent outputs; easy subprocess/git orchestration; matches the operator's house values.
- scope: language/toolchain, typed schemas for task files and agent outputs

## L02: Standalone, dev-only tool
- source: docs/architecture/decision_log.md
- status: locked
- decision: code-factory is its own repo, used only by developers, like a library/tool for building software. It drives work in target repos; it is never deployed as a service. (Operator decision 2026-11-06)
- scope: product shape, deployment model

## L03: File-based task store, one writer
- source: docs/architecture/decision_log.md
- status: locked
- decision: Tasks are a data structure in a dedicated directory (inside or outside the target repo, set by config): one directory per task. The runner is the only writer of task state; agents write only their stage artifacts. Reason: durable, diffable, readable by agents and humans without a server; single writer avoids the multi-writer drift observed in Gas Town.
- scope: task store, state ownership

## L04: Alignment gate is configurable, human approval by default
- source: docs/architecture/decision_log.md
- status: locked
- decision: Before implementation, an agent restates the task as a spec with acceptance checks. By default the human approves it before work starts; the gate mode is configurable. (Operator decision 2026-11-06; human effort moves to the spec because review bandwidth is the bottleneck.)
- scope: alignment gate, approval

## L05: WIP cap on work awaiting human review
- source: docs/architecture/decision_log.md
- status: locked
- decision: New implementation work pauses while the number of tasks awaiting final human review is at the cap. Cap is configurable in the 5-10 range. (Operator decision 2026-11-06; limits stale branches and review rot.)
- scope: WIP cap, awaiting_review, dispatch

## L06: Dogfood: first target repo is code-factory itself
- source: docs/architecture/decision_log.md
- status: locked
- decision: v0 is built by hand (gsd); once the loop works, code-factory processes its own backlog. The runner executes from a pinned install, not from the working tree it is modifying. (Operator decision 2026-11-06)
- scope: first target repo, runner install, bootstrapping

## L07: Deterministic tick, LLM watchdog
- source: docs/architecture/decision_log.md
- status: locked
- decision: `code-factory tick` is plain Python and owns every task state transition. A watchdog agent woken by a T3 scheduled task runs `tick`, reads `status --json`, diagnoses stuck/failed tasks and escalates; it never edits task files. Any scheduler (cron, systemd) can call `tick`. Reason: an LLM driving transitions is nondeterministic, spends tokens every tick and can invent a transition; Gas Town moved its patrols into code for the same reason. (Operator decision 2026-11-06)
- scope: tick runner, watchdog, state transitions

## L08: One task = one T3 thread; tick sends stages
- source: docs/architecture/decision_log.md
- status: locked
- decision: Each task runs in its own T3 Code thread with its own worktree (`t3 thread start --worktree --branch --json`). Tick drives the thread one message per stage (`t3 thread send`) and polls it (`t3 thread show --json`). The thread's agent may delegate inside the stage (e.g. verify to Codex via delegate_task). Stage results come back through `code-factory report`, which validates them and lets the runner write state (L03). Reason: every task is watchable live in T3; transitions stay in code (L07). (Operator decision 2026-11-06)
- scope: T3 thread per task, stage dispatch, report contract

## L09: Spec format: own prompt + schema
- source: docs/architecture/decision_log.md
- status: locked
- decision: The align stage uses a code-factory prompt template and a validated spec schema (goal, non-goals, acceptance checks as commands, open questions), not `gsd-spec-phase`. gsd is used inside the implement stage only. Reason: no per-task gsd roadmap scaffolding, no coupling to gsd internals. (Operator decision 2026-11-06)
- scope: align stage, spec schema, gsd usage boundary

## L10: Container from day one
- source: docs/architecture/decision_log.md
- status: locked
- decision: Agents never run on the operator's host. One Docker image `factory` runs `t3 serve` + claude + codex + gsd-core (pinned) + git + uv + code-factory, linked into the operator's T3 as an environment. Worktrees, task store and agent sessions live only inside it; secrets are passed in explicitly. Reason: agents run unattended with bypass permissions; a worktree isolates git, not the machine. (Operator decision 2026-11-06: no saving on infra and monitoring.)
- scope: Docker container, sandboxing, secrets

## L11: Monitoring baseline: structured logs + status + Telegram alerts
- source: docs/architecture/decision_log.md
- status: locked
- decision: Structured JSON logs (task, stage, attempt, thread id, cost), `status --json`, an append-only transition journal per task, and Telegram bot alerts on `blocked`, `failed`, `awaiting_approval`, `awaiting_review`, budget breach, and tick silence. No metrics stack in v0. (Operator decision 2026-11-06)
- scope: logging, status, journal, alerts

## L12: Final review via draft PR on GitHub
- source: docs/architecture/decision_log.md
- status: locked
- decision: When a task reaches `awaiting_review`, the runner pushes `cf/<task>` and opens a draft PR carrying the spec, verifier verdict, verify output and cost. The target repo's CI is an extra gate. The operator merges; code-factory never merges. Reason: review from any device, CI as a second gate. (Operator decision 2026-11-06)
- scope: final review, draft PR, merge authority

## L13: Task store lives outside the target repo
- source: docs/architecture/decision_log.md
- status: locked
- decision: Default task store: a container volume, e.g. `/factory/tasks/<repo>/`. Task history never enters the target repo's git; agents cannot commit it by accident. Backup = volume snapshot. (Operator decision 2026-11-06)
- scope: task store location, backup

## L14: Prompt templates use stdlib `string.Template`
- source: docs/architecture/decision_log.md
- status: locked
- decision: Stage prompts are `string.Template` files rendered with `substitute()` (fails on unknown variables). No loops or conditionals in templates; logic stays in code. Reason: no new dependency. (Operator decision 2026-11-06)
- scope: prompt templating
