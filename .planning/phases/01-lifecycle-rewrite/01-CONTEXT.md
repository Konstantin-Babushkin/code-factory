# Phase 1: Lifecycle Rewrite - Context

**Gathered:** 2026-11-07
**Status:** Ready for planning

<domain>
## Phase Boundary

Make the task lifecycle data (L18, L20 step 1). A yaml stage pipeline (shipped default, or a full `lifecycle:` override in `factory.yaml`) is loaded and validated. Task state is `(stage, status)`. The pure `lifecycle.py` interprets any valid pipeline through one `StageDone(outcome)` event plus operator events.

In scope: pipeline loader and validator, `produces.fields` to typed models via `pydantic.create_model`, built-in `verify_log` / `rebase_result` schemas, `lifecycle dump|check`, rewrite of `models.py` / `lifecycle.py` / `operations.py` / `cli.py` callers of the old enums, rewritten table tests, operator commands and `tick --dry-run` on the new state shape, import-linter / AST enforcement that no module outside `lifecycle.py` names a stage or status.

Out of scope: stage executors, `stages/registry.py`, clients, real `tick`, leases in use, reports (`code-factory report`), watchdog, debt feeder.

Baseline reused as-is: task store (atomic `task.yaml`, journal, `.tick.lock`, per-task load errors), config loading, CLI shell. Superseded old M1 artifacts live in `baseline-m1/`.
</domain>

<decisions>
## Implementation Decisions

Logged as `L21` in `docs/architecture/decision_log.md`.

### Status vocabulary
- **D-01:** Statuses are a fixed set in code, not yaml: `queued`, `running`, `waiting`, `blocked`, `failed`, `held`, `done`, `cancelled`. Stage ids appear only in the pipeline yaml; status names only in `lifecycle.py`. `Task` carries `(stage, status)`. `waiting` = at a human gate of the current stage. — **Reversibility:** costly — every caller, table test and the on-disk `task.yaml` shape key on it.
- **D-02:** `queued` and `done`/`cancelled` have no active stage; the planner decides how `stage` is represented for them (e.g. `None`). `resume_status` (L16 D-04) is re-expressed on `held`/`blocked`.

### Outcome routing
- **D-03:** One fixed rule, no per-stage routing tables in yaml. `ok` advances to the next stage. `fail` goes to the stage's `on_fail` target if set, else retries the same stage until `max_attempts_per_stage`, then status `failed`. `needs_human` and `questions` go to `blocked`. — **Reversibility:** costly — adding per-stage routing later changes the pipeline schema and the interpreter.
- **D-04:** `stage_attempts`, `stage_caps` (L16 D-01) and `stage_timeout_minutes` are keyed on pipeline stage names (plain `str`, validated against the task's pinned pipeline).

### Pipeline vs tasks in flight
- **D-05:** The resolved pipeline is copied into the task directory at creation (pinned). Later edits to `factory.yaml` or the shipped default do not affect tasks in flight. — **Reversibility:** costly — adds a per-task file and a `task.yaml` / store contract.
- **D-06:** Old `task.yaml` files with `state:` are not migrated; they fail to load as a per-task load error. ASSUMPTION (unverified): no real task exists outside tests.

### Gate source
- **D-07:** The stage `gate: human|auto|none` in the pipeline is the only gate source. Remove `Task.gate`, `gate_default`, `add --gate` and `debt_feeder.gate`. Debt tasks run the same pipeline. `auto_gate_max_ambiguity` stays and is read against the stage's `gate_field`. — **Reversibility:** reversible — a per-task override can be added later.

### Claude's Discretion
- Module layout: where pipeline spec models, loader and the `create_model` schema builder live, kept consistent with the ARCH-01 contract (`lifecycle` imports only models). If the contract must widen, surface it as a decision, do not widen silently.
- Default prompt files for the default pipeline (loader validates placeholders against them): real minimal prompts or the smallest valid ones; no stubs presented as finished.
- How the "no module outside `lifecycle.py` names a stage/status" rule is enforced (import-linter cannot see string literals; an AST test is the likely tool).
- Event names for operator events (`approve`, `reject`, `hold`, `resume`, `cancel`, `answer`, `retry`) beyond `StageDone(outcome)`.
- REQUIREMENTS.md re-mapping to the new scope; the old 498-case matrix is not carried over blindly.
</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Decisions
- `docs/architecture/decision_log.md` L18 (pipeline), L20 (build order), L21 (this phase's simplifications), L16 (D-01 stage_caps, D-03 on_reject, D-04 resume_state, D-05 cancel), L04 (gates), L05 (WIP cap), L14 (string.Template prompts), L15 (pydantic + pyyaml), L03 (single writer)
- `docs/architecture/ideal_decisions.md` — I01-I05, out of MVP; do not block them

### Project
- `.planning/ROADMAP.md` Phase 1 — goal and 6 success criteria
- `.planning/REQUIREMENTS.md` — still maps the old scope; re-map at planning
- `docs/CODING_VALUES.md` — coding standard
- `CLAUDE.md` (AGENTS.md) — project invariants, gate `make verify`

### Superseded, do not follow
- `docs/design/v0.md` §6, §8, §13, §14, §15 and `docs/architecture/workflow.md` §2 describe the old fixed lifecycle; the log wins. Tech debt `docs/tech_debt/active/2026-11-07-design-docs-old-lifecycle.md` is resolved by this phase's landing.
- `.planning/phases/01-lifecycle-rewrite/baseline-m1/` — old plans, summaries, verification, context
</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `src/code_factory/task_store.py`: atomic `task.yaml`, journal, `.tick.lock`, per-task load errors — kept
- `src/code_factory/models.py`: `FrozenModel`, `RunLease`, `FactoryConfig` sections, `JournalEntry` — kept except enum-keyed fields
- `src/code_factory/process.py`: process runner

### Established Patterns
- Frozen pydantic v2 models with `extra="forbid"`; `lifecycle.py` pure with frozen slotted dataclass events and one handler per event
- mypy strict with `disallow_any_explicit`; import-linter contracts in `tests/test_architecture.py` and pyproject

### Integration Points (to rewrite)
- `models.py`: `TaskState`, `Stage`, `Gate`, `INVALID_RESUME_TARGETS`, `PARKED_STATES`, `Task.state/gate/resume_state/stage_attempts`, `default_stage_timeouts`, `FactoryConfig.gate_default/stage_caps/stage_timeout_minutes`, `DebtFeederConfig.gate`, `JournalEntry.from_state/to_state`
- `lifecycle.py` (472 lines, ~20 per-stage events collapse into `StageDone`), `operations.py` (`TaskState.QUEUED` on add, gate handling), `cli.py` (`status --json`, `add --gate`)
- Tests: `test_lifecycle.py`, `test_dispatch.py`, `test_models.py`, `test_operator_commands.py`, `test_show_and_tick.py`, `test_cli.py`, `factories.py`
</code_context>

<specifics>
## Specific Ideas

User priority for every choice: simplicity, maintainability, low coupling. Pick the smaller mechanism when two work.
</specifics>

<deferred>
## Deferred Ideas

- Per-task gate override (`add --gate`) — add only if a real need appears (D-07)
- Per-stage routing tables in yaml — only if the fixed rule cannot express a real project (D-03)
- Pipeline migration for in-flight tasks — not needed while tasks are pinned (D-05)
</deferred>

---

*Phase: 1-Lifecycle Rewrite*
*Context gathered: 2026-11-07*
