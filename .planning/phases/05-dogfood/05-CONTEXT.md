# Phase 5: Dogfood - Context

**Gathered:** 2026-11-10
**Status:** Ready for planning

<domain>
## Phase Boundary

Two deliverables, in this order of priority:

1. **MVP gate (L20):** code-factory processes its own tech-debt items on a pinned runner, unattended apart from gate approvals, answers and the final human check, and a pipeline override runs.
2. **Measurement add-on:** enough recorded facts and a read-only `stats` command to see which stage fails and why, plus replay fixture export. This is the groundwork for later factory self-improvement. It does not close that loop.

New in this phase beyond the original ROADMAP text: an `acceptance_run` stage in the shipped default pipeline, a rename of the other pipeline stages, and tech-debt labels assigned by agents.

Out of scope: replay runner and model comparison, LLM judge, automatic failure-to-debt-task loop (all in `docs/ideas/`), user telemetry, cloud sandbox per task, model routing.

Depends on Phase 4 being landed for execution. This context was gathered while Phase 4 was still executing; Phase 4 shapes used here (feeder, `prefer`, `Effort:` in TEMPLATE, daemon, `day_spend.json`) come from `04-CONTEXT.md` and may need a re-check at plan time.
</domain>

<decisions>
## Implementation Decisions

Locked and not re-decided here: L03 (runner is the only writer of task state), L06, L08, L10, L13, L18, L21, L22, L24, L25. Operator rules stated in this discussion: humans do not assign labels (agents do); discuss and plan human gates are mandatory; review is mostly automatic.

### Pinned runner (DOG-01)
- **D-01:** **Bake the runner into the `factory` image from a clean git sha.** `ARG CODE_FACTORY_REF`; the build input is `git archive <ref>`, never the working tree or uncommitted state. Same pattern as the T3, Claude Code, Codex and gsd pins in the Dockerfile. Replaces the manual install that plan 04-04 assumed until Phase 5. — **Reversibility:** reversible — switching to a volume venv later is a Dockerfile and Makefile change only.
- **D-02:** **Pin updates are documented, not scripted.** Sequence in the operator guide: `code-factory stop`, wait for no run in flight, `make factory.build REF=<sha>`, `make factory.up`, `code-factory start`. Rollback is the same sequence with the old sha. Skipping the drain is safe (replay-safe reconcile, L24) but burns a retry attempt. No guarded make target.
- **D-03:** **The runner records its own pinned sha** (for attribution in the journal, D-12). How the sha is embedded in the image is the planner's choice.

### Dogfood run protocol (DOG-02, DOG-03)
- **D-04:** **Tech-debt labels are assigned by agents, never by a human.** `docs/tech_debt/TEMPLATE.md` makes `Severity:` and `Effort: low | high` required, with a one-line rubric for `low | high`. `AGENTS.md` states that the filing agent sets both. A one-off agent pass backfills `Effort:` on the existing 51 active items (docs-only change; all 51 already have `Severity:`: 38 `must`, 13 `nice`, 0 `blocker`). A pytest over `docs/tech_debt/active/**` fails `make verify` when a file lacks a valid `Severity:` or `Effort:`. The feeder parser stays lenient (Phase 4 D-20); the test is the strict gate. Phase 4 D-21 adds `Effort:` to the TEMPLATE; check for overlap when Phase 4 lands.
- **D-05:** **The feeder runs the dogfood.** `debt_feeder.prefer: effort`, so low-effort items go first and the feeder queues them itself, which also exercises Phase 4's feeder in a real run. The operator does not hand-queue.
- **D-06:** **Gates:** discuss and plan are human gates on every dogfood task (shipped default). The final human check is the draft PR (D-09). Dogfood runs on the shipped default pipeline, so the scores describe the pipeline users get.
- **D-07:** **Stop rule:** stop when 5 tasks reached a final status (`done`, `failed` or `cancelled`) and at least one reached `human_review` with no operator input beyond gate approvals and answers. Hard cap of 10 tasks. Failed and cancelled tasks count as data for `stats`.
- **D-08:** **Criterion 4 override:** a `lifecycle:` override in `factory.yaml` that removes `acceptance_run` and adds a trivial `command` stage (for example an import-linter run) passes `lifecycle check` and runs one task. Human gates are untouched. This replaces the ROADMAP/L20 wording "drops the `plan` gate", because the operator ruled that the plan gate is mandatory. **Amends L20's MVP-done wording; log it in the decision log.**

### Pipeline: new stage and renames
- **D-09:** **New stage `acceptance_run` in the shipped default**, after `ai_review` and before `human_review`, with no gate of its own. Its job is to make sure the actual behavior meets expectations: the agent reproduces every case from the spec's `acceptance_checks` by really running it against the built code as a user would, compares the observed result with the expected one, and records the case, the command, the expected result, the observed output and pass/fail in an `acceptance_report` artifact. Rules: a pass needs an observed result that matches the expectation, never a reading of the code; a case that cannot be reproduced counts as a fail, not a skip. `on_fail: implement`. `human_review` consumes the report and the PR body carries it (criterion 3). The human's final check is the draft PR; they read the evidence and merge. Order "UAT before the PR" confirmed by the operator.
- **D-09a:** **Consequence for `discuss`.** For a case to be reproducible, each `acceptance_checks` item must carry its steps and its expected result. Today the field is a plain `list[str]`. Whether the `discuss` prompt requires "steps + expected" inside each string or the schema becomes structured is the planner's choice. Reproducing the original problem on the base ref before the fix (red, then green) is a separate, unconfirmed idea and overlaps the deferred red-base check (`docs/ideas/2026-11-09-red-base-check.md`); not part of this decision.
- **D-10:** **`acceptance_run` runs in a fresh session, not the implementer's thread**, on the same worktree and branch with write access, so it cannot grade its own work. Today's verifier is a fresh thread in a read-only sandbox (v0 section 8). Whether the agent executor can start "fresh thread, write access, implementer provider" is **unverified; the planner checks it**. `ai_review` stays read-only and judges only; execution belongs to `acceptance_run`.
- **D-11:** **Rename the four stages by who does the work:** `verify_cmd` to `run_checks` (runner executes `make verify`), `verify_review` to `ai_review` (second model, read-only), `review` to `human_review` (draft PR plus human gate), new `acceptance_run`. Prompt file `verify_review.md` becomes `ai_review.md`; artifact names (`verify_log`, `verdict`) stay. Scope: live files only (`default_pipeline.yaml`, prompts, tests, docs). `.planning/` history and old decision-log entries are not rewritten; a new decision-log entry records the amendment. Per-task pinned pipelines (L21) keep their old names, so existing tasks are unaffected. Resulting default: `discuss [H] → plan [H] → implement → rebase → run_checks → ai_review → acceptance_run → human_review [H]`; `run_checks`, `ai_review` and `acceptance_run` fail back to `implement`, a human reject on `human_review` also goes back to `implement` with feedback.

### Score facts (measurement)
- **D-12:** **Journal facts plus derived views.** The non-derivable facts become optional typed fields on `JournalEntry`, written only by tick `_commit` (the single writer): `failure` (closed enum, D-13), `diff` (files, added, removed), `runner_sha`, `models`. `RunScore` and `TaskOutcome` are pure functions over journal, `task.yaml` and the pinned prompt and pipeline files (prompt hash and pipeline hash computed on read), used by `stats` and `export`. No separate `scores.jsonl`, no second copy of attempts, cost or outcome. No LLM judge; no agent writes any record (L03). — **Reversibility:** reversible — optional fields; a separate score file can be derived later.
- **D-13:** **`failure` is a closed enum.** Minimum set: `checks_failed` (`run_checks`), `review_rejected` (`ai_review` verdict not met), `acceptance_failed`, `human_rejected`, `stalled`, `conflict`, `setup_failed`, `budget_exceeded`. Exact list and names are the planner's, within this scope. The journal `reason` stays free text.
- **D-14:** **Human reject feedback stays free text.** It is counted, never labeled by the human. Classifying it is the deferred LLM-judge idea.
- **D-15:** **Facts captured when the event happens**, because they cannot be derived later: diff size (the worktree is cleaned up after finish and no diffstat code exists today), `runner_sha`, and `models` (actual model per Claude message from `TokenUsage.model`; the Codex verifier has only the `verifier:` config). The capture point per fact is the planner's choice.

### stats and fixtures
- **D-16:** **`code-factory stats`** is read-only: attempts per stage, `fail` rate, cycle time and cost per task; text output plus `--json`; pure aggregation with named table tests. It flags a recurring failure when the same (stage, failure kind) pair appears in at least 3 distinct tasks (tasks, not runs); the threshold is `stats.flag_after` in `factory.yaml`, default 3. The operator files the debt item by hand; no automation.
- **D-17:** **`export` writes a replay fixture** to `<tasks_dir>/fixtures/<task-id>/` (outside the target repo, L13): brief, base sha, spec, outcome and verdict. The replay runner is out of scope.
- **D-18:** **Boundary:** shipped prompts and the default pipeline are samples; users own their overrides. The improvement loop is per installation (local `stats`, journal facts and export); there is no user telemetry. Dogfood measures only this repo, so a change to a shipped default stays a hypothesis until it has run on at least one other target repo, which needs the L09 `.planning/ROADMAP.md` question answered. `<tasks_dir>/templates/` stays empty during measurement so the measured surface equals the repo; the prompt hash in the derived record tells a shipped prompt from an override.
- **D-19:** **One new decision-log entry** logs D-11 to D-17 with the options considered, and amends the L18 default pipeline and the L20 MVP-done wording (D-08). The planner writes it. Number: `L27` if Phase 4 takes `L26` as its context says (**ASSUMPTION**, check when Phase 4 lands).

### Claude's Discretion (not discussed; researcher and planner decide within these bounds)
- Exact `failure` enum names, field names on the journal line, the capture point of `diff` and `models`, and how the runner sha is embedded in the image.
- Text layout of `stats`, the fixture file formats, and how `export` finds the final outcome.
- Content of the `acceptance_run` prompt and of `acceptance_report` fields, and what "end to end" means for each `acceptance_checks` item on a Python CLI tool.
- Whether the three unspiked L09 gsd questions are already answered by the Phase 3 SC7 probe record (`03-UAT.md`); only a non-code-factory target needs them.
- Test layout and import-linter contracts for the new `stats` and scoring modules (pure, no I/O, no `lifecycle` writers).
</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Project rules
- `AGENTS.md` (symlink `CLAUDE.md`) - gate `make verify`, invariants (runner is the only writer of `task.yaml`), debt-filing rules (D-04 edits the debt rule).
- `docs/CODING_VALUES.md` - coding standard.

### Decisions
- `docs/architecture/decision_log.md` - L03, L06 (pinned install), L08 (verifier), L10 (container), L13 (task store outside the repo), L18 (yaml pipeline; D-11 amends the default), L20 (MVP-done wording; D-08 amends it), L21, L22, L24 (leases, journal, verifier session), L25 (usage).
- `docs/architecture/ideal_decisions.md` - I01-I05 must not be blocked.

### Design
- `docs/design/v0.md` - section 5 (task layout), section 7 (tick), section 8 (stages, agent contract, verifier sandbox), section 9 (config), section 13 (modules).
- `docs/architecture/overview.md`, `docs/architecture/workflow.md`, `docs/HOW_TO_DEVELOP.md`, `docs/guides/factory-container.md` (operator guide for D-02).

### Phase inputs
- `.planning/ROADMAP.md` Phase 5 goal and criteria (reworded per the remap below).
- `.planning/REQUIREMENTS.md` DOG-01, DOG-02, DOG-03.
- `.planning/phases/04-watchdog-alerts-and-debt-feeder/04-CONTEXT.md` - feeder (D-15 to D-21), daemon (D-13), `day_spend.json` (D-12). `04-04-PLAN.md` carries the ASSUMPTION that the image has no code-factory until Phase 5.
- `.planning/phases/03-full-tick/03-CONTEXT.md` - D-01 to D-16 (leases, run ids, executors, cost, gsd probe).
- `.planning/phases/03-full-tick/03-UAT.md` - SC7 real-run and gsd probe record.

### Deferred ideas filed in this phase's planning
- `docs/ideas/2026-11-10-failure-to-debt-task-loop.md`
- `docs/ideas/2026-11-10-replay-benchmark-model-comparison.md`
- `docs/ideas/2026-11-10-llm-judge-run-scoring.md`
- `docs/ideas/2026-11-10-drop-cost-tracking.md` - interacts with `models` and `cost_usd` facts.

### Infra, templates, debt
- `infra/factory/Dockerfile`, `infra/factory/entrypoint.sh`, `infra/factory/compose.yaml`, `Makefile` (`factory.*` targets) - D-01, D-02.
- `docs/tech_debt/TEMPLATE.md`, `docs/tech_debt/INDEX.md`, `docs/tech_debt/active/` - D-04.
- `docs/tech_debt/active/2026-11-06-codex-verifier-deferred.md` - interim verifier is a fresh Claude session.

### Code
- `src/code_factory/default_pipeline.yaml`, `src/code_factory/prompts/`, `src/code_factory/{models,tick,lifecycle,pipeline,task_store,operations,cli,usage,health}.py`, `src/code_factory/stages/`, `tests/test_architecture.py`, `tests/test_models.py`, `tests/test_lifecycle_command.py`.
</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `models.JournalEntry`: `at, from_stage, from_status, to_stage, to_status, reason, run_id, cost_usd`. Free-text `reason`; no failure type, diff, models or sha yet (D-12 adds them).
- `tick._commit`: the single place that applies events and appends the journal; the one writer for D-12 fields.
- `task_store`: `append_journal_line`, `create_run_dir`, `write_run_file`, `write_artifact`, pinned per-task `pipeline.yaml` and prompt copies (source of the hashes).
- `models.TokenUsage` (per-message `model`), `T3Config`, `VerifierConfig`, `AgentChoice` - sources for `models`.
- `Task`: `cost_usd`, `pr_state`, `stage_attempts`, `base_sha`, `pr_url` - already enough for outcome, attempts and fixture base sha.
- `default_pipeline.yaml` is data; stage ids appear only there (AST guard in `tests/test_architecture.py`), so the rename and the new stage need no lifecycle code change.

### Established Patterns
- Pure decision and aggregation modules with named table tests; I/O behind intent-named boundaries; collaborators built in `cli.py`.
- Typed frozen pydantic models; optional fields keep old journal lines readable.
- One writer per piece of state; derived views are computed, not stored.

### Integration Points
- New: `acceptance_run` stage plus prompt and report schema; `stats` and `export` operator commands (shape follows `operations.py`); a pure scoring module (`RunScore`, `TaskOutcome`); a `stats` config block; Dockerfile build of the runner from a clean sha; operator guide update; debt-label test; TEMPLATE and AGENTS.md edits.
- Gaps found while scouting: no code-factory in the image; no diffstat code; no typed failure reason; `Effort:` on none of the 51 debt items.
</code_context>

<specifics>
## Specific Ideas

- "Tech debts should be created with effort and severity labels. Human doesn't assign them."
- "Human gate is a must for discuss (whole process around human) and planning (end result is reviewed by human); review is mostly automatic (tests, agentic code review, pattern verification). You missed the testing phase: the agent walks through the feature end to end, closes UAT, asks the human to check."
- "Why does review go after UAT? UAT is the final step." Resolved as D-09: the human's final check is the draft PR carrying the UAT evidence.
- Stage names must say who does the work (D-11).
- Operator asked for plain-Russian explanations with examples whenever a question was unclear.
</specifics>

<deferred>
## Deferred Ideas

- Failure-to-debt-task automation (second writer into the target's tech-debt files needs its own decision) - `docs/ideas/2026-11-10-failure-to-debt-task-loop.md`.
- Replay benchmark with model comparison; needs 10+ fixtures, the Codex verifier live and a second target repo - `docs/ideas/2026-11-10-replay-benchmark-model-comparison.md`.
- LLM judge as an advisory field on the score record, never gating - `docs/ideas/2026-11-10-llm-judge-run-scoring.md`.
- A guarded `make factory.update` target (D-02 alternative).
- Renaming the `review` artifact names (`verify_log`, `verdict`) if they start to confuse.
- Per-task variant selection for A/B prompt tests; roughly 20 tasks per variant is the ASSUMPTION for seeing anything but a large effect.

### Reviewed Todos (not folded)
None - no todos matched this phase.
</deferred>

<roadmap_remap>
## ROADMAP and requirements re-map (for the planner)

- Criterion 4: replace "drops the `plan` gate" with D-08 (removes `acceptance_run`, adds a `command` stage). Amends L20.
- Add `acceptance_run` and the stage renames (D-09 to D-11) as a criterion; the default pipeline and `lifecycle dump` show the new list.
- Criterion 5 gains the stop rule (D-07), the feeder-driven queue (D-05) and the debt-label gate (D-04).
- Criterion 7 is the journal-facts design (D-12 to D-15), not a separate score file.
- Criteria 6 and 8 follow D-16 and D-17.
- REQUIREMENTS: DOG-01 (D-01 to D-03), DOG-02 (D-04, D-05), DOG-03 (D-06 to D-10); new ids for pipeline rename, score facts, `stats`, `export` at plan time.
- Decision log entry per D-19; update `docs/design/v0.md` section 8 and 9, `overview.md`, `workflow.md` and the operator guide in the same change as the code.
</roadmap_remap>

---

*Phase: 5-Dogfood*
*Context gathered: 2026-11-10*
