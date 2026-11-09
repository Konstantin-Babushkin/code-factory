# Phase 3: Full Tick - Context

**Gathered:** 2026-11-09
**Status:** Ready for planning

<domain>
## Phase Boundary

`code-factory tick` drives a task through the configured pipeline to a draft PR at the final human gate. Two-phase stage executors (`start` / `poll`) for the four kinds `agent`, `command`, `rebase`, `publish_pr`; a persisted run lease so a crash, stall or bad report never double-dispatches or loses a result; retry with backoff; gates; `code-factory report`; ESTOP; WIP cap; `answer` / `retry`; PR merged / closed / changes-requested handling; one pure `health` module for stall detection; structured logs (OBS-02).

Out of scope: watchdog, Telegram alerts and dedup, debt feeder (Phase 4); dogfood and pinned install (Phase 5). Clients are done (Phase 2); Phase 3 changes a client only if a caller needs it (L23 port guardrail).
</domain>

<decisions>
## Implementation Decisions

Locked and not re-decided here: L03, L05, L07, L08, L09, L11, L12, L14, L18, L19 (shared `health` module only), L22, L23. Operator priority throughout: simplest, maintainable.

### Run identity and crash windows
- **D-01 Lease is written before `send` (intent first).** At dispatch the runner saves the lease `{key <stage>:<attempt>, baseline latest_run_id from show(), sent_at: null}`, then calls `send`, then fills the T3 `run_id`. A crash in between is reconciled by the next tick: lease without T3 run id -> compare `show().latest_run_id` with the baseline; changed = adopt that run, unchanged = resend. This deliberately breaks "state only after the operation" for the intent record only (an intent is not a result). A timeout on `start_thread` / `send` is `AgentIDEOutcomeUnknown`: the caller checks `find_thread` / `show().latest_run_id` before repeating (closes debt `2026-11-09-t3-outcome-unknown-has-no-consumer`, including dropping `project add` from `MUTATING_OPERATIONS`). — **Reversibility:** costly — `RunLease` shape is persisted in every `task.yaml`; changing it later needs a task-file migration.
- **D-02 Run identity is the lease key.** `run_id = "<stage>:<attempt>"`, set at `Dispatch`. `StageDone` and `RunFailed` carry `run_id`; lifecycle rejects a mismatch with `_illegal`; a replayed or late event is a no-op/typed error, never a double count (closes debt `2026-11-09-stage-events-carry-no-run-id`; needs a replay table test). The T3 run id lives on the lease only for crash adoption (D-01). Command / rebase / publish stages use the same key, so there is one identity scheme.
- **D-03 Failed run goes back to `queued` with a backoff end.** `RunFailed` with attempts left -> status `queued` at the same stage, new `Task` field `not_before` (backoff end, UTC). `Dispatch` stays "queued only"; a "running without lease" state cannot exist. Amends L22 ("RunFailed keeps the running state") and v0 §6/§11; the `_run_failed` table tests and `decide_dispatches` (skips tasks whose `not_before` is in the future, with a reason) change. Closes debt `2026-11-06-run-failed-redispatch-gap`. Attempt counting rules of L22 are unchanged. — **Reversibility:** costly — new persisted `Task` field plus rewritten lifecycle rows.
- **D-04 `command` stages run detached, file-based.** `start()` launches `sh -c '<cmd>; echo $? > exit_code'` in its own session with output to `runs/NN-<stage>/verify.log` and a pid file; `poll()` only checks whether `exit_code` exists; stage timeout kills via the pid file and fails the run. `start()` never relaunches when the run dir already holds pid / exit files (crash re-attach). Reason: `make verify` can take 10 min; inline execution would hold the tick lock, blind the other tasks' reconcile, ignore ESTOP and trip the L19 `tick_silent` threshold. The run dir is the only state; no pid-liveness engine.

### Report and completion flow
- **D-05 `code-factory report` writes the artifact only.** It reads `task.yaml` read-only, checks stage and attempt against the live lease, validates against the stage's `produces` schema (invalid -> rejected with the validation error so the agent fixes it in the same turn), copies `path` fields into the task store and writes `runs/NN-<stage>/report.json` atomically. It never writes `task.yaml` and never takes the tick lock. The next tick `poll` sees the file and fires `StageDone(run_id, outcome)`. A stale or duplicate report is rejected or overwritten, harmless. L03 holds: only the runner writes task state.
- **D-06 Question text for `blocked`.** `StageReport` base (beside `outcome`) gets an optional `questions: str`. `outcome: questions` -> runner writes `questions.md` from it. A thread in `waiting_for_answer` with no report -> `questions.md` from `ThreadState.last_message`. `answer --file` writes `answers.md` and returns the task to `queued` (L22); the rerun prompt includes the answers. No stage-specific field name enters core (L18 coupling rule).
- **D-07 Idle thread without a report: nudge once, then fail.** Tick sends one short message ("call report or explain"); `nudged` is recorded on the lease. Still idle without a report on the next poll -> `RunFailed` (counts an attempt, D-03 backoff).
- **D-08 Prompt rendering.** Consumed artifacts render as a yaml field block; `path` fields render as the absolute task-store path and the agent reads the file itself. Built-ins stay `$produces_schema`, `$feedback`, `$task` (L18); answers reach the rerun the same way as `$feedback`. Prompts stay normal and concise: no defensive rules about `ROADMAP.md` / `STATE.md` (operator, 2026-11-09). The "rendered prompts never hold a token" half of ROADMAP SC4 (deferred from Phase 2, L23) is proven here.

### Rebase conflict and final gate
- **D-09 The `rebase` executor drives the agent on conflict (operator).** `rebase` stage: `GitClient.rebase`; Clean -> done. `Conflict(files)` -> leave the rebase in progress (P2-D11), send "resolve these files, then report" to the task thread through `AgentIDE`, on idle call `continue_rebase()` (P2-D12); `Conflict` again -> resend, bounded by `max_attempts_per_stage`; exhausted -> `abort_rebase()` and the task goes to `blocked` with the file list in `questions.md`. Pipeline yaml unchanged. Amends L08 ("non-agent stages do not use the thread"), STAGE-04 and v0 §8 (these say conflict -> blocked immediately); the executor needs its own nudge/stall handling, so plan it as a second agent-driving path that reuses the agent-executor lease/poll code, not a copy. — **Reversibility:** costly — hybrid executor and an L08 exception.
- **D-10 Default pipeline order: `implement -> rebase -> verify_cmd -> verify_review -> review`.** Verification always runs on the rebased code; no `verified_base_sha` comparison needed. Yaml-only change to `default_pipeline.yaml`, `lifecycle dump` output, docs and tests that name the order. The base can still move during `verify_review`; the human merge catches that.
- **D-11 PR `changes requested` -> `reject` with a pointer.** Tick maps PR state at the final gate: merged -> `approve` (task `done`, then worktree and branch cleanup via `GitClient.clean_up`), closed unmerged -> `cancel`, changes requested -> `reject` whose `$feedback` is a fixed note: "Reviewer requested changes on <pr_url>; read the review comments with gh and address them". No new `CodeHost` method; the agent uses the container's gh auth.
- **D-12 Draft PR body is a template.** `pr_body.md` is a `string.Template` file (L14): shipped default, overridable in `<tasks_dir>/templates/`, placeholders validated at load like prompts (consumed artifact names, `$task`, `$cost`, `$attempts`). The body is concise: what was done and why (from `spec` + `implementation`), then proof. **Proof is runner-produced evidence only:** `verify_log` (exit code and output tail, verbatim). The agent's `verdict` is labelled "reviewer verdict", never as proof. No `path` file dumps; no artifact name is special to core (L18). Saved as `review.md` in the task dir. `publish_pr` order is replay-safe: push (`--force-with-lease`), `find_pr(head)` before `create_draft_pr`, `PrAlreadyExists` treated as found.

### Cost, budgets and unverified behaviors
- **D-13 Cost = tokens x configured price.** `factory.yaml` gets a price table (USD per 1M tokens, per model; input / output / cache fields), editable by operator or agent. The researcher must find a reliable **token-count source** (t3 thread data beyond `show`, Claude session logs in the container). If one exists, a typed boundary reads it and `cost_usd` is computed; budgets (`per_task`, `per_day`) then work as in v0 §11 (`BudgetExceeded` -> failed / pause). If none is reliable: ship a runs-count cap, leave `cost_usd` at 0, omit the PR cost line, file TICK-08 cost budgets as tech debt with a trigger. Never an invented number, never an agent-reported cost.
- **D-14 Usage-limit pause is deferred.** No text detection against unseen output. A limit-hit run is a normal stalled / failed run (counted attempt, backoff). Tech debt item with trigger "first real limit hit"; the global-pause half of TICK-08 leaves Phase 3.
- **D-15 Red-base check (TICK-09) is deferred to `docs/ideas/`.** The pipeline cannot express "failed command -> blocked"; a red base makes `verify_cmd` fail every attempt and the verify -> implement loop is already bounded, so the task ends `failed` with the red output in `last_error`. TICK-09 leaves Phase 3.
- **D-16 The three gsd unknowns are probed by the SC7 real run, not by a prior spike.** (Do `discuss` / `plan` need a phase in the target `ROADMAP.md`; do parallel tasks collide on `ROADMAP.md` / `STATE.md`; what does `/gsd-quick` commit.) Record what gsd actually did; surprises become tech debt and fix the prompts afterwards. Non-code-factory targets stay out of scope until Phase 5.

### Claude's Discretion (not discussed; planner/researcher decide within these bounds)
- Module layout under `stages/` and `tick.py`; `stages` must not import `task_store` and `health` imports neither `lifecycle` nor the store writer (ROADMAP SC1, SC6; import-linter).
- `health` module shape and thresholds: stall = running lease whose heartbeat (`ThreadState.last_activity`) is older than `stall_timeout_minutes`; stage timeout from `stage_timeout_minutes`; pure functions over a read-only store view.
- Backoff formula (`base_seconds`, `max_seconds` exist in config; exponential), ESTOP (`STOP` file, `stop` / `start`), `answer` / `retry` / `hold` / `resume` command wiring (OPS-11, OPS-12), `last_tick_at` write.
- Verifier session: how `verify_review` uses a different model while L08 says one thread per task is NOT decided here. Interim stays a fresh Claude session on another model (debt `2026-11-06-codex-verifier-deferred`); the planner must surface the L08 conflict before building it.
- Typed error classification for Phase 3 backoff (transient vs permanent), `ThreadStatus.FAILED` handling.
- SC7 target repo and operator checkpoint (opt-in smoke in the container, like Phase 2); the first stage of an overridden pipeline being a non-agent stage (no worktree yet) is a loader/executor edge for the planner.

### Requirement re-map (for the planner)
Phase 3 covers: TICK-01..08 (08 per D-13 / D-14), TICK-10, REPORT-01, REPORT-02, PROMPT-01, STAGE-01..04 (STAGE-04 amended by D-09 / D-10), E2E-01, E2E-02, OBS-02, OPS-11, OPS-12, ARCH-02 (complete). TICK-09 -> idea (D-15). ALERT-* and WATCH-01 stay Phase 4.
</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Project rules
- `AGENTS.md` (symlinked as `CLAUDE.md`) — gate (`make verify`), invariants, finishing-work and debt-filing rules.
- `docs/CODING_VALUES.md` — coding standard.

### Decisions
- `docs/architecture/decision_log.md` — L03, L05, L07, L08 (D-09 amends), L09, L11, L12, L14, L18, L19, L22 (D-03 amends), L23. New entry needed: one `L24` logging D-01..D-16.
- `docs/architecture/ideal_decisions.md` — I01-I05, must not be blocked.

### Design
- `docs/design/v0.md` §5 (task layout), §6 (lifecycle; D-03 amends), §7 (tick algorithm), §8 (stages and agent contract; D-09 / D-10 amend), §9 (config; price table, runs cap added), §10 (CLI), §11 (failure handling; D-03, D-14 amend), §13 (modules).

### Phase inputs
- `.planning/ROADMAP.md` Phase 3 goal and success criteria; spike table.
- `.planning/REQUIREMENTS.md` — Tick Engine, Reports and Prompts, Stages, End-to-End Proof sections (re-map per the list above).
- `.planning/phases/02-clients/02-CONTEXT.md` — P2-D11..P2-D17 (rebase, replay-safe start, ports).
- `.planning/phases/02-clients/02-VERIFICATION.md`, `02-UAT.md` — live-smoke evidence for the T3 / Telegram clients.
- `.planning/phases/01-lifecycle-rewrite/01-CONTEXT.md` — D-01..D-08 lifecycle gaps.

### Debt closed or affected by this phase
- `docs/tech_debt/active/2026-11-06-run-failed-redispatch-gap.md` — closed by D-03.
- `docs/tech_debt/active/2026-11-09-stage-events-carry-no-run-id.md` — closed by D-02.
- `docs/tech_debt/active/2026-11-09-t3-outcome-unknown-has-no-consumer.md` — closed by D-01.
- `docs/tech_debt/active/2026-11-06-task-store-crash-windows.md` — revisit: reconcile reads the journal.
- `docs/tech_debt/active/2026-11-06-codex-verifier-deferred.md`, `2026-11-06-stale-gsd-installs.md` — unchanged, interim verifier.

### Code
- `src/code_factory/{lifecycle,models,reports,pipeline,task_store,operations,cli,ports,process,status}.py`, `src/code_factory/default_pipeline.yaml`, `src/code_factory/prompts/*.md`, `src/code_factory/clients/*.py`.
- `tests/fakes.py`, `tests/test_ports_contract.py`, `tests/stubs.py`, `tests/test_architecture.py` (import contracts, AST stage/status guard).
</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `lifecycle.py`: pure `transition` over events `Dispatch`, `StageDone`, `RunFailed`, `BudgetExceeded`, `Approve`, `Reject`, `Hold`, `Resume`, `Answer`, `Retry`, `Cancel`; `decide_dispatches` with `DecisionReason`; `waiting_gate_kind`.
- `models.py`: `RunLease(id, sent_at, heartbeat_at)` (grows per D-01 / D-07), `Task`, `FactoryConfig` (backoff, budgets, timeouts already present), `ThreadState`, `Clean | Conflict`.
- `reports.py`: `StageReport` base, `VerifyLog`, `RebaseResult`, `create_model` builders.
- `task_store.py`: atomic writes, journal, `.tick.lock`, pinned pipeline, `read_artifacts`.
- `ports.py` + `tests/fakes.py`: `AgentIDE`, `CodeHost`, `Notifier` and recording fakes with a shared contract suite.
- `clients/git.py`: `rebase` / `continue_rebase` / `abort_rebase` / `commit_leftovers` / `push` / `clean_up`.

### Established Patterns
- Pure decision modules with named table tests; I/O behind intent-named boundaries; collaborators built in `cli.py`.
- Typed results over exceptions for expected outcomes; frozen pydantic models.
- AST guard: no stage id or status name outside `status.py` / `lifecycle.py` (clients exempt) — executors must not name default-pipeline stages.

### Integration Points
- New: `tick.py`, `stages/{registry,agent,command,rebase,publish_pr}.py`, `health.py`, `report` / `stop` / `start` / `answer` / `retry` CLI commands; `code-factory tick` replaces the `--dry-run`-only plan with real dispatch while keeping `--dry-run`.
- Import-linter contracts to add: `stages` -> `clients`, `models`, `ports` but never `task_store`; `health` -> neither `lifecycle` nor the writer half of the store, no subprocess / network.
</code_context>

<specifics>
## Specific Ideas

- Operator asked repeatedly for the simplest, easiest-to-maintain option; explanations were requested in simple Russian when a question was unclear.
- PR body: "very concise info on what was done, why, proofs it is done as spec said. Proofs should be real, not imagined. Text template may be customized."
- Cost: "taken from config, $ per 1M tokens. User or agent can update config."
- Prompts: "keep prompts normal and concise" — no defensive prompt rules.
- Operator wants the agent to try resolving rebase conflicts itself (Phase 2 intent, confirmed here as D-09).
</specifics>

<deferred>
## Deferred Ideas

- Red-base check before `implement` (TICK-09) — `docs/ideas/`, needs a way for a pipeline stage to end in `blocked`.
- Usage-limit detection and global pause — tech debt, trigger: first real limit hit.
- Cost budgets, if no reliable token source exists — tech debt with trigger.
- Fetching PR review comments into `$feedback` (`CodeHost.review_comments`) — only if the pointer approach (D-11) proves too weak.
- Codex cross-model verifier — unchanged, Phase 5 interim (debt `2026-11-06-codex-verifier-deferred`).

### Reviewed Todos (not folded)
None — no todos matched this phase.
</deferred>

---

*Phase: 03-full-tick*
*Context gathered: 2026-11-09*
