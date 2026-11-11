# Requirements: code-factory

**Defined:** 2026-11-06
**Core Value:** Queued tasks come back as verified, spec-matching draft PRs ready for human review, with every state transition decided by deterministic code and never by an LLM.

Source: derived from `docs/design/v0.md` (SPEC) and locked decisions L01-L15; no PRDs were ingested. Section references (`v0 §N`) point to the design doc. M0 (container) is already shipped and is not a requirement here.

## v1 Requirements

### Lifecycle Pipeline (Phase 1, L18/L21/L22)

- [x] **PIPE-01**: `Stage` and `TaskState` enums are gone; `Task` carries `(stage, status)` with stage ids defined by the pipeline; `stage_attempts`, `stage_caps` and `stage_timeout_minutes` key on pipeline stage names; the resolved pipeline is pinned per task at creation (D-05); `make verify` passes
- [x] **PIPE-02**: `lifecycle.py` stays pure and interprets any valid pipeline through one `StageDone(outcome)` event (`ok|fail|needs_human|questions`) plus operator events; every transition has a named table test, rewritten from the old cases
- [x] **PIPE-03**: The pipeline loader/validator rejects, with a load error rather than a runtime failure: a `consumes` name no earlier stage produces (`brief` is always available), a `gate_field` no consumed or produced schema declares, an unknown prompt placeholder (checked against `consumes` plus `$produces_schema`, `$feedback`, `$task`), an unknown `kind`, a bad `on_reject` / `on_fail` target
- [x] **PIPE-04**: `produces.fields` yaml specs build typed report models (`pydantic.create_model`; types `str|int|float|bool|enum|list[str]|path`), every artifact inherits `outcome`, and built-in `verify_log` / `rebase_result` schemas exist
- [x] **PIPE-05**: `code-factory lifecycle dump` prints the default pipeline and `lifecycle check` validates an override (a `lifecycle:` list fully replaces the default, no merging) with a nonzero exit and the offending stage on failure
- [x] **PIPE-06**: Operator commands, `status --json` and `tick --dry-run` still work against the new state shape; WIP cap and alert hooks read "waiting at a human gate of kind X" from the pipeline, and no module outside `lifecycle.py` names a stage or status, except the `Status` enum in `status.py` (L22); an AST test enforces it

### Models (Baseline: old M1, pre-L18)

- [x] **MODEL-01**: `Task` is a pydantic v2 model carrying every v0 §5 `task.yaml` field (id, slug, kind, priority, gate, state, attempt, stage_attempts, branch, worktree, base_ref, base_sha, verified_base_sha, thread_id, pr_url, run lease, last_error, cost_usd); malformed input is rejected with an explicit validation error (L15) — superseded by PIPE-01 (L18/L21)
- [x] **MODEL-02**: Task states cover all 13 v0 §6 states (queued, aligning, awaiting_approval, approved, implementing, verifying, rebasing, awaiting_review, blocked, failed, held, done, cancelled); a task in `held` or `blocked` records the state it returns to — superseded by PIPE-01 (L18/L21)
- [x] **MODEL-03**: `FactoryConfig` models the v0 §9 `factory.yaml` (target, caps, timeouts, backoff, budgets, gate defaults); invalid or missing config fails loudly with nothing changed; `wip_review_cap` outside 5-10 is rejected (L05) — superseded by PIPE-01 (L18/L21)
- [x] **MODEL-04**: `JournalEntry` model records timestamp, from-state, to-state, reason and run id — superseded by PIPE-01 (L18/L21)

### Task Store (Baseline: old M1, pre-L18)

- [x] **STORE-01**: Each task lives in its own directory `<tasks_dir>/T-NNNN-<slug>/` holding `task.yaml` and `brief.md`; YAML is read with `safe_load` and written with `safe_dump` (L03, L13, L15)
- [x] **STORE-02**: Every `task.yaml` write is atomic (temp file + rename); an interrupted write leaves the previous file intact
- [x] **STORE-03**: Each state change appends exactly one entry to the task's append-only `journal.jsonl`; transition history is not duplicated in `task.yaml` (L11)
- [x] **STORE-04**: `<tasks_dir>/.tick.lock` is an exclusive flock; a second holder is refused and returns without acting
- [x] **STORE-05**: A malformed `task.yaml` surfaces as an explicit per-task load error (never defaulted, never fatal to other tasks) and is visible in `status`

### Lifecycle (Baseline: old M1, pre-L18)

- [x] **LIFE-01**: `transition(task, event)` is a pure function implementing every row of the v0 §6 transition table (gate human/auto with ambiguity threshold, retry-or-fail, hold/resume) plus the operator exits from the §6 states table (answer, retry, cancel); no I/O — superseded by PIPE-02 (L18/L21)
- [x] **LIFE-02**: An event not valid for the task's current state raises a typed error; there is no silent no-op and no invented transition — superseded by PIPE-02 (L18/L21)
- [x] **LIFE-03**: Table tests have one named case per transition row, reading like the requirement (e.g. "awaiting_review + reject with notes -> implementing") — superseded by PIPE-02 (L18/L21)
- [x] **LIFE-04**: The dispatch decision orders eligible tasks by (feature before debt, priority with 1 highest, created_at) and returns a reason for every task dispatched or skipped — superseded by PIPE-06 (L18/L21)
- [x] **LIFE-05**: The dispatch decision enforces `max_running`, per-stage caps, and the WIP cap (L05): no `approved` task is dispatched to `implementing` while the `awaiting_review` count is at or above `wip_review_cap` — superseded by PIPE-06 (L18/L21)

### Operator CLI (Baseline and Phase 3)

- [x] **OPS-01**: `init --target <repo_url>` creates the task store directory with a valid `factory.yaml` for the target; re-running does not overwrite an existing config
- [x] **OPS-02**: `add "<title>" [--brief file] [--priority N] [--gate human|auto]` creates a `queued` feature task with the next sequential id, a slug from the title, `brief.md`, and the config default gate when none is given — superseded by PIPE-06 (L18/L21)
- [x] **OPS-03**: `status [--json] [<id>]` lists tasks with state, kind, priority and attempt; `--json` is stable machine-readable output for the watchdog (L07, L11) — superseded by PIPE-06 (L18/L21)
- [x] **OPS-04**: `show <id>` prints the task record, brief, journal history, and any spec, verdict, PR and cost already recorded
- [x] **OPS-05**: `approve <id>` moves an `awaiting_approval` task to `approved` — superseded by PIPE-06 (L18/L21)
- [x] **OPS-06**: `reject <id> --notes "..."` appends the notes to the brief and moves `awaiting_approval` to `queued`; from `awaiting_review` it moves the task to `implementing` (or `queued` when the spec was wrong) — superseded by PIPE-06 (L18/L21)
- [x] **OPS-07**: `hold <id>` moves any non-terminal task to `held`, remembering its state; `resume <id>` returns it to that state — superseded by PIPE-06 (L18/L21)
- [x] **OPS-08**: `cancel <id>` moves a non-terminal task to `cancelled`
- [x] **OPS-09**: `tick --dry-run` loads config and tasks, runs the pure dispatch decision, prints each task's would-be dispatch or skip reason, and writes nothing — superseded by PIPE-06 (L18/L21)
- [x] **OPS-10**: Every state-changing command goes `cli.py` -> `operations.py` -> `lifecycle.transition` -> atomic `task.yaml` write -> journal append; an invalid command exits nonzero with a clear error and changes nothing; `cli.py` only parses arguments and builds dependencies
- [x] **OPS-11**: `answer <id> --file answers.md` records the answers and returns a `blocked` task to its prior state (Phase 3)
- [x] **OPS-12**: `retry <id>` returns a `failed` task to work (Phase 3)

### Architecture Contracts (Baseline and Phase 2)

- [x] **ARCH-01**: An import-linter contract enforces that `code_factory.lifecycle` imports only `code_factory.models` (and stdlib) — widened by L22: lifecycle may also import the leaf `code_factory.status`
- [ ] **ARCH-02**: The pure core and store (`models`, `lifecycle`, `task_store`) make no calls to agents, T3, git, GitHub or Telegram (no subprocess or network use), enforced by a forbidden-import contract (re-scoped in Phase 2, P2-D08; external calls live in `clients/*`)
- [x] **ARCH-03**: An import-linter contract enforces that `clients/*` never import `lifecycle`, `tick`, or each other (Phase 2)

### Observability (Baseline and Phase 3)

- [x] **OBS-01**: Dispatch decisions and operator transitions emit structured log lines (task id, from/to or decision, reason, attempt); prompts and raw payloads are never logged
- [x] **OBS-02**: Structured JSON logs carry task, stage, attempt, run id, thread id and cost; prompts, transcripts and diffs are redacted by default (L11) (Phase 3)

### Clients (Phase 2)

- [x] **CLIENT-01**: `clients/git.py` rebases onto `base_ref` (clean or conflict outcome; a conflict leaves the rebase in progress, with `continue_rebase` / `abort_rebase` / `rebase_in_progress`), commits leftovers with a caller-supplied message (`chore(cf): stage leftovers`), pushes `cf/<task>` with `--force-with-lease`, and removes worktree and branch after a merged PR; results are typed; tested against real git repos in temp dirs
- [x] **CLIENT-02**: `clients/t3.py` hides `t3 thread start/send/show` flags and JSON and returns a typed `ThreadState` (idle, busy, waiting_for_answer, failed; last activity; last message); thread start takes worktree and branch, `find_thread(checkout, branch)` supports replay-safe start, and `send` returns the run id
- [x] **CLIENT-03**: `clients/github.py` creates a draft PR (body from a file the `publish_pr` executor renders from the consumed artifacts, L18), finds an existing PR for a branch, and reads PR state (open, merged, closed, changes requested) as a typed result
- [x] **CLIENT-04**: `clients/telegram.py` sends an alert to the configured chat; the bot token comes from a container secret, never from `factory.yaml`
- [x] **CLIENT-05**: Vendor and CLI shapes stop at the client: each client returns its own typed models, owns timeouts, env, output parsing and log redaction, and raises typed errors; t3, github and telegram ship fakes implementing the same interface for tests
- [x] **SEC-01**: Tokens (claude/codex auth, GitHub, Telegram) are never written to the task store, rendered prompts or logs; redaction is tested at each client (L10)

### Tick Engine (Phase 3)

- [x] **TICK-01**: When `<tasks_dir>/STOP` exists `tick` logs and does nothing; `stop` / `start` create / remove it
- [x] **TICK-02**: A `factory.yaml` that fails to load, or a `gsd_version` that mismatches the installed gsd, makes `tick` log, exit nonzero and change nothing
- [x] **TICK-03**: Reconcile runs before dispatch and skips `held` tasks; per run lease: idle + valid `report.json` applies the outcome; idle + missing/invalid report nudges once, then counts a failed attempt; waiting-for-answer moves to `blocked` with the question copied to `questions.md`; busy + stale heartbeat interrupts and counts an attempt; busy is left alone. Reading (L24): t3 0.1.7 has no interrupt, so "interrupts" is the executor's cancel hook (log line for an agent run, process-group signal for a command) plus a counted failed attempt; a waiting-for-answer thread becomes outcome `questions`
- [x] **TICK-04**: For `awaiting_review` tasks `tick` polls PR state: merged -> `done` (worktree removed, thread archived); closed unmerged -> `cancelled`; changes requested -> `implementing`. Readings (L24): thread archive is not possible in t3 0.1.7 (an info line records it); "changes requested" rejects to the stage's `on_reject` with a fixed note that points at the review comments (D-11); merge cleans up the worktree and branch before the task is `done`
- [x] **TICK-05**: Dispatch ensures the thread (first stage only), renders the prompt, sends it and writes the lease; state is written only after the git/T3/gh operation it records succeeded
- [x] **TICK-06**: `tick` is idempotent and replay-safe: a second run with no external change dispatches nothing, and a crash at any point is reconciled by the next `tick` without double-dispatch or a lost result
- [x] **TICK-07**: Stage failure, stall or missing report retries with exponential backoff, bounded by `max_attempts_per_stage` and stage timeouts; exhausted -> `failed` with `last_error`
- [x] **TICK-08**: Dispatch also honors backoff windows, a global usage-limit pause (no attempt consumed), and per-task and per-day budgets (`failed` / pause). Amended (L24): the global usage-limit pause is deferred (D-14, debt `2026-11-09-usage-limit-pause-deferred`, trigger: first real limit hit); a limit hit is a normal failed run. Budgets use cost = Claude transcript tokens times `factory.yaml` `prices` (D-13). Amended (L25): usage is read per provider; a provider with no reader is cost-unknown and does not refuse the tick
- [ ] **TICK-09**: Before implement, the runner runs `verify_command` on the base once per base sha; red -> `blocked` ("base is red") with no agent spend. Deferred to `docs/ideas/2026-11-09-red-base-check.md` (L24, D-15): the pipeline cannot express "failed command -> blocked"
- [x] **TICK-10**: A malformed `task.yaml` found by `tick` marks that task `failed` with the parse error and leaves other tasks unaffected. Reading (L24): "marks failed" means the task is reported `failed` by `status` and logged at error level on every tick; the file is never rewritten (STORE-05)

### Reports and Prompts (Phase 3)

- [x] **REPORT-01**: `report <id> <stage> --file <path>` validates against the stage schema and rejects invalid input with the validation error so the agent can fix it in the same turn; only the runner writes task state (L03, L08)
- [x] **REPORT-02**: Typed stage schemas: spec (goal, non-goals, acceptance checks as commands, open questions, ambiguity 0-1), implement report (summary, files touched), verdict (`pass`/`fail`/`needs_human`, `goal_met`, `checks_run[]`, `issues[]`)
- [x] **PROMPT-01**: Stage prompts are `string.Template` files rendered with `substitute()` (L14); defaults ship with the package and are overridable per target in the task store `templates/`; every stage message ends with the exact `code-factory report` call

### Stages (Phase 3)

- [x] **STAGE-01**: Align: the aligner restates brief and answers as `spec.md` using the code-factory template (L09); gate human -> `awaiting_approval`; gate auto routes by the ambiguity threshold; agent-written `questions.md` -> `blocked`
- [x] **STAGE-02**: Implement: the implementer runs `/gsd-quick --validate` against the approved spec in the task worktree on `cf/<task>`, with prior verdict issues fed back; the runner commits stage leftovers
- [x] **STAGE-03**: Verify: the runner runs `verify_command` itself (retried once before blaming the change); a verifier of a different provider or model than the implementer (interim: fresh Claude on a different model, O9) runs read-only and produces a schema-valid `verdict.json`; an agent's "tests pass" is never evidence
- [x] **STAGE-04**: Rebase and publish: base unchanged since `verified_base_sha` -> publish; otherwise rebase and re-verify; conflict -> `blocked` with the branch kept; publish pushes `cf/<task>` and opens a draft PR with `review.md` (spec, verdict, verify output, cost); code-factory never merges (L12). Amended (L24): the pipeline order is `rebase` before `verify_cmd` (D-10), so there is no `verified_base_sha` comparison; a rebase conflict is resolved by the task thread and settled by `continue_rebase` (D-09), and only exhausted rounds end `blocked` with the branch kept

### End-to-End Proof (Phase 3)

- [x] **E2E-01**: A scripted end-to-end test with a fake T3 client drives one task from `queued` to `awaiting_review`
- [x] **E2E-02**: One real run in the `factory` container takes a trivial task to a draft PR (opt-in smoke)

### Alerts and Watchdog (Phase 4)

- [x] **ALERT-01**: The watchdog (the only alert sender, D-01) sends one Telegram message per event: a task waiting at a human gate (PR link at the final gate), blocked (with question), failed (with `last_error`, including an unreadable `task.yaml`), budget breach and tick silence. Deduped through `alerts.jsonl` by task + stage + status + entry time, sent then recorded, failed sends retried up to `alerts.max_send_attempts`, text clipped (L11, L26)
- [x] **ALERT-02**: `tick` writes `last_tick_at`; the `tick_silent` check fires when it is older than `watchdog.checks.tick_silent.threshold_minutes` (L19), once per outage
- [x] **WATCH-01**: Code-only `code-factory watchdog` (no LLM, L07/L19): the nine checks (`tick_silent`, `run_stalled`, `stuck_in_state`, `retry_loop`, `thread_missing`, `wip_over_cap`, `budget_breach`, `t3_unreachable`, `disk_low`) each yield `{check, task, observed, threshold, source}`; thresholds and actions come from `watchdog.checks` with built-in defaults; actions are `alert` and `run_tick` (a finding that survives the tick is alerted); it never writes a task file (L03)

### Debt Feeder (Phase 4)

- [x] **DEBT-01**: When no task is queued or running and the feeder is enabled, `tick` creates one `debt` task from the target backlog read at the fetched base (`debt_feeder.source_glob`, lenient field parsing, ranked by `debt_feeder.prefer`, then the other key, then oldest `Date`); a feature task queued later is dispatched first (D-15, D-16, D-18..D-21)
- [x] **DEBT-02**: The feeder is idempotent: the repo-relative path is the key forever (`Task.source`), so the same backlog item never yields two tasks, including after a failed or cancelled one; only the operator re-queues it (D-17)

### Scheduling and secrets (Phase 4)

- [x] **SCHED-01**: `code-factory daemon` runs `tick` and `watchdog` inside the container on the intervals in `factory.yaml`, each as a subprocess with a timeout that kills a hung run, one daemon per task store (D-13)
- [x] **SECRET-01**: The Telegram token is a container secret that reaches only the daemon and its watchdog runs, never `t3 serve` or the tick run (D-14)

### Dogfood (Phase 5)

- [x] **DOG-01**: The runner executes from a pinned install, not from the working tree it is modifying (L06): the `factory` image is built by `make factory.build REF=<sha>` from `git archive` of that commit only, never the working tree or uncommitted state (D-01); a pin update or rollback is the documented stop, drain, rebuild, up, start sequence in the operator guide, with no guarded make target (D-02); the runner reads its own sha from the archived build and tick writes it on every journal line (D-03)
- [ ] **DOG-02**: code-factory is configured as its own target (`verify_command: make verify`); the debt feeder with `debt_feeder.prefer: effort` queues its tech-debt items, so the operator does not hand-queue (D-05); every `docs/tech_debt/active/**` item carries a valid `Severity:` and `Effort: low | high` set by the filing agent, never by a human, and a test in `make verify` fails on a missing or invalid label while the feeder parser stays lenient (D-04)
- [x] **DOG-03**: Unattended dogfood run on the shipped default pipeline with the discuss and plan human gates (D-06): debt tasks run until 5 reached `done`, `failed` or `cancelled` and at least one reached `human_review` with no operator input beyond gate approvals and answers, hard cap 10 (D-07); that task's draft PR carries every artifact `human_review` consumes (spec, implementation, verify_log, verdict, acceptance_report), a green `make verify` and a passing cross-model verdict, and the operator merges it by hand (D-09, L12); a `lifecycle:` override that removes `acceptance_run` and adds a `command` stage passes `lifecycle check` and runs one task with the human gates untouched (D-08, amends L20); `<tasks_dir>/templates/` stays empty during measurement (D-18)
- [x] **DOG-04**: The shipped default pipeline is `discuss [H] -> plan [H] -> implement -> rebase -> run_checks -> ai_review -> acceptance_run -> human_review [H]`: `verify_cmd`, `verify_review` and `review` are renamed by who does the work, the prompt becomes `ai_review.md`, artifact names `verify_log` and `verdict` stay, and per-task pinned pipelines keep their old names (D-11, L21); `acceptance_run` (no gate, `on_fail: implement`) reproduces every `acceptance_checks` item by running it against the built code in a fresh session on the implementer's provider, not the implementer's thread (D-10), records case, command, expected, observed and pass or fail in `acceptance_report`, and its `ok` needs every case passed; an unreproducible case is a fail (D-09); each acceptance check states its steps and expected result (D-09a); `ai_review` stays read-only and judges only
- [x] **DOG-05**: The runner records the facts that cannot be derived later as optional typed journal fields (D-12): a closed `failure` kind on every failing transition (D-13), `diff` (files, added, removed) when the publish stage finishes, `runner_sha`, and `models` per run end (D-15); human reject feedback stays free text and is only counted (D-14); run and task scores are pure derived views over the journal, `task.yaml` and the pinned pipeline; no score file, no LLM judge, no agent-written record (L03)
- [x] **DOG-06**: `code-factory stats [--json]` is read-only: runs and fail rate per stage, cycle time and cost per task, pure aggregation with named table tests; a (stage, failure kind) pair seen in at least `stats.flag_after` distinct tasks (default 3; tasks, not runs) is flagged; the operator files the debt item by hand (D-16)
- [x] **DOG-07**: `code-factory export <task>` writes a finished task's replay fixture (brief, base sha, spec, artifacts, verdict, outcome) to `<tasks_dir>/fixtures/<task-id>/`, outside the target repo (L13); the replay runner is out of scope (D-17)

## v2 Requirements

Acknowledged in the design, deferred. Not in the roadmap.

- **TG-01**: Operator drives approve, reject, answer and hold from a Telegram bot through the shared `operations.py` layer (v0 §13 "future Telegram bot")
- **HB-01**: External heartbeat so a downed container raises an alert (v0 §11 states no external heartbeat was chosen)
- **VER-01**: Verifier provider and model configurable per task kind (v0 §8)

## Out of Scope

| Feature | Reason |
|---------|--------|
| Server, web UI, database | Dev-only CLI; status is a command, watching is in T3 (L02) |
| Auto-merge to base branch | Operator merges; code-factory never does (L12) |
| Multi-repo or multi-operator coordination | v0 targets one repo and one operator |
| Custom agent runtime | Agents run in T3 threads (L08); gsd-core handles per-task workflow |
| Metrics stack | Logs, `status --json`, journal and Telegram are the baseline (L11) |
| Agents on the operator's host | Container only (L10) |
| LLM-driven transitions, agent-written task state | Deterministic tick, single writer (L03, L07) |
| `gsd-spec-phase` for align, dependence on gsd internals | Own prompt + schema (L09) |

## Traceability

| Requirement | Phase | Status |
|-------------|-------|--------|
| PIPE-01 | Phase 1 | Complete |
| PIPE-02 | Phase 1 | Complete |
| PIPE-03 | Phase 1 | Complete |
| PIPE-04 | Phase 1 | Complete |
| PIPE-05 | Phase 1 | Complete |
| PIPE-06 | Phase 1 | Complete |
| MODEL-01 | Baseline | Superseded (PIPE-01) |
| MODEL-02 | Baseline | Superseded (PIPE-01) |
| MODEL-03 | Baseline | Superseded (PIPE-01) |
| MODEL-04 | Baseline | Superseded (PIPE-01) |
| STORE-01 | Baseline | Kept |
| STORE-02 | Baseline | Kept |
| STORE-03 | Baseline | Kept |
| STORE-04 | Baseline | Kept |
| STORE-05 | Baseline | Kept |
| LIFE-01 | Baseline | Superseded (PIPE-02) |
| LIFE-02 | Baseline | Superseded (PIPE-02) |
| LIFE-03 | Baseline | Superseded (PIPE-02) |
| LIFE-04 | Baseline | Superseded (PIPE-06) |
| LIFE-05 | Baseline | Superseded (PIPE-06) |
| OPS-01 | Baseline | Kept |
| OPS-02 | Baseline | Superseded (PIPE-06) |
| OPS-03 | Baseline | Superseded (PIPE-06) |
| OPS-04 | Baseline | Kept |
| OPS-05 | Baseline | Superseded (PIPE-06) |
| OPS-06 | Baseline | Superseded (PIPE-06) |
| OPS-07 | Baseline | Superseded (PIPE-06) |
| OPS-08 | Baseline | Kept |
| OPS-09 | Baseline | Superseded (PIPE-06) |
| OPS-10 | Baseline | Kept |
| ARCH-01 | Baseline | Kept |
| ARCH-02 | Baseline, Phase 2 | Kept (re-scoped P2-D08; `ports` added by plan 02-02) |
| OBS-01 | Baseline | Kept |
| CLIENT-01 | Phase 2 | Complete |
| CLIENT-02 | Phase 2 | Complete |
| CLIENT-03 | Phase 2 | Complete |
| CLIENT-04 | Phase 2 | Complete |
| CLIENT-05 | Phase 2 | Complete |
| ARCH-03 | Phase 2 | Complete |
| SEC-01 | Phase 2 | Complete |
| TICK-01 | Phase 3 | Complete |
| TICK-02 | Phase 3 | Complete |
| TICK-03 | Phase 3 | Complete |
| TICK-04 | Phase 3 | Complete |
| TICK-05 | Phase 3 | Complete |
| TICK-06 | Phase 3 | Complete |
| TICK-07 | Phase 3 | Complete |
| TICK-08 | Phase 3 | Complete |
| TICK-09 | Deferred (idea D-15) | Deferred |
| TICK-10 | Phase 3 | Complete |
| REPORT-01 | Phase 3 | Complete |
| REPORT-02 | Phase 3 | Complete |
| PROMPT-01 | Phase 3 | Complete |
| STAGE-01 | Phase 3 | Complete |
| STAGE-02 | Phase 3 | Complete |
| STAGE-03 | Phase 3 | Complete |
| STAGE-04 | Phase 3 | Complete |
| OPS-11 | Phase 3 | Complete |
| OPS-12 | Phase 3 | Complete |
| OBS-02 | Phase 3 | Complete |
| E2E-01 | Phase 3 | Complete |
| E2E-02 | Phase 3 | Complete |
| ALERT-01 | Phase 4 | Complete |
| ALERT-02 | Phase 4 | Complete |
| WATCH-01 | Phase 4 | Complete |
| DEBT-01 | Phase 4 | Complete |
| DEBT-02 | Phase 4 | Complete |
| SCHED-01 | Phase 4 | Complete |
| SECRET-01 | Phase 4 | Complete |
| DOG-01 | Phase 5 | Complete |
| DOG-02 | Phase 5 | Pending |
| DOG-03 | Phase 5 | Complete |
| DOG-04 | Phase 5 | Complete |
| DOG-05 | Phase 5 | Complete |
| DOG-06 | Phase 5 | Complete |
| DOG-07 | Phase 5 | Complete |

**Coverage:**

- v1 requirements: 76 total (Phase 1: 6, Baseline: 27 of which 12 kept and 15 superseded, Phase 2: 7, Phase 3: 21, Deferred to ideas: 1 (TICK-09), Phase 4: 7, Phase 5: 7)
- Mapped to phases: 75; deferred to an idea: 1
- Unmapped: 0 ✓

---
*Requirements defined: 2026-11-06*
*Last updated: 2026-11-11 after Phase 5 planning (DOG-01..DOG-03 reworded, DOG-04..DOG-07 added; L28)*
