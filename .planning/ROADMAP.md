# Roadmap: code-factory

## Overview

code-factory is built by hand with gsd until its own loop works, then it processes its own backlog (L06). The five phases map 1:1 to design v0 section 14 milestones M1-M5. M0 (the `factory` container, `infra/factory/`) is already shipped and recorded as Validated in PROJECT.md, so numbering starts at Phase 1 = M1. The order is: pure, agent-free core (models, store, lifecycle, operator CLI), then typed clients for the outside world, then the full tick that wires them, then monitoring and the debt feeder, then the dogfood run that proves the success metric.

## Phases

**Phase Numbering:**
- Integer phases (1, 2, 3): Planned milestone work
- Decimal phases (2.1, 2.2): Urgent insertions (marked with INSERTED)

- [x] **Phase 1: Store and Lifecycle** - Typed models, file task store, pure lifecycle and dispatch policy, operator CLI; no agents (M1)
- [ ] **Phase 2: Clients** - Typed git, T3, GitHub and Telegram clients with fakes (M2)
- [ ] **Phase 3: Full Tick** - Reconcile, leases, retries, budgets, ESTOP, reports, rebase and draft-PR publish (M3)
- [ ] **Phase 4: Watchdog, Alerts and Debt Feeder** - Telegram alerts, tick-silence detection, LLM watchdog, tech-debt feeder (M4)
- [ ] **Phase 5: Dogfood** - code-factory processes its own backlog unattended (M5)

## Phase Details

### Phase 1: Store and Lifecycle
**Goal**: The operator can queue, inspect and steer tasks through a CLI backed by a typed, crash-safe file store and a pure, table-tested lifecycle policy, with no agent, T3, git, GitHub or Telegram involved
**Depends on**: Nothing (first phase; M0 container already complete)
**Requirements**: MODEL-01, MODEL-02, MODEL-03, MODEL-04, STORE-01, STORE-02, STORE-03, STORE-04, STORE-05, LIFE-01, LIFE-02, LIFE-03, LIFE-04, LIFE-05, OPS-01, OPS-02, OPS-03, OPS-04, OPS-05, OPS-06, OPS-07, OPS-08, OPS-09, OPS-10, ARCH-01, ARCH-02, OBS-01
**Success Criteria** (what must be TRUE):
  1. Operator can run `init`, `add`, `status [--json]` and `show` against a task store and see a new task `queued` with its brief, priority and gate; `status --json` parses as stable JSON for the watchdog
  2. Operator can `approve`, `reject --notes`, `hold`, `resume` and `cancel` tasks (fixtures place tasks in `awaiting_approval` / `awaiting_review`, since no agents run yet); each change atomically rewrites `task.yaml` and appends exactly one `journal.jsonl` line, and an illegal command exits nonzero and changes nothing
  3. A malformed `task.yaml` shows up as an explicit error for that task in `status` while other tasks still load, an interrupted write leaves the previous `task.yaml` intact, and a second `.tick.lock` holder is refused
  4. `tick --dry-run` prints, per task, what would be dispatched or why not (max_running, per-stage caps, WIP cap, feature-before-debt, priority order) and leaves the task store byte-identical
  5. The v0 section 6 lifecycle policy is executable: one named table test per transition row, `make verify` passes, and the import-linter contract holds that `lifecycle` imports only `models`
**Plans**: 4/4 plans executed

Plans:
- [x] 01-01-PLAN.md — Tracer init -> add -> status --json through cli/operations/store/models; typed model validation (wave 1)
- [x] 01-02-PLAN.md — Pure lifecycle transition table + dispatch decision; exact lifecycle import allowlist test + import-linter contracts ARCH-01/02 (wave 2)
- [x] 01-03-PLAN.md — Crash-safe store: atomic writes, journal, tick lock, per-task load errors; complete init/add/status (wave 2)
- [x] 01-04-PLAN.md — approve/reject/hold/resume/cancel, show, status <id>, tick --dry-run, JSON logs; docs + L16 M1 gap resolutions (wave 3)

### Phase 2: Clients
**Goal**: Every external tool the conveyor needs (git, T3, GitHub, Telegram) sits behind a typed client that the rest of the code can fake, with vendor shapes and secrets contained inside the client
**Depends on**: Phase 1 (shared typed models)
**Requirements**: CLIENT-01, CLIENT-02, CLIENT-03, CLIENT-04, CLIENT-05, ARCH-03, SEC-01
**Success Criteria** (what must be TRUE):
  1. The git client rebases a branch onto `base_ref`, commits leftovers as `chore(cf): stage leftovers`, pushes and cleans up worktree and branch, verified against real temp git repos, with clean and conflict outcomes returned as typed results
  2. The T3, GitHub and Telegram clients return typed models (`ThreadState` idle/busy/waiting_for_answer/failed, draft-PR create and PR state, alert sent) and each ships a fake with the same interface; no CLI flag or JSON shape appears outside its client module
  3. Tokens never appear in task store files, rendered prompts, logs or error text, proven by redaction tests at each client
  4. `make verify` passes with the import-linter contract that `clients/*` never import `lifecycle`, `tick`, or each other; an opt-in smoke run exercises the real `t3` in the container (live `gh` and Telegram smoke deferred by the operator, tech debt `2026-11-06-gh-telegram-live-smoke-deferred`)
**Plans**: 1/6 plans executed

Plans:
- [x] 02-01-PLAN.md — process runner, redaction, ARCH-03 contracts, smoke marker (wave 1)
- [ ] 02-02-PLAN.md — git client against real temp repos (wave 2)
- [ ] 02-03-PLAN.md — T3 client, ThreadState mapping, operator-run smoke (wave 2)
- [ ] 02-04-PLAN.md — GitHub and Telegram clients (wave 2)
- [ ] 02-05-PLAN.md — fakes, init --checkout with T3 project, T3Config change (wave 3)
- [ ] 02-06-PLAN.md — L18 and design docs, debt items (wave 3)

### Phase 3: Full Tick
**Goal**: `code-factory tick` drives a task from `queued` to a draft PR in `awaiting_review`, recovering from crashes, stalls, bad reports and exhausted budgets without double-dispatching or losing a result
**Depends on**: Phase 1, Phase 2
**Requirements**: TICK-01, TICK-02, TICK-03, TICK-04, TICK-05, TICK-06, TICK-07, TICK-08, TICK-09, TICK-10, REPORT-01, REPORT-02, PROMPT-01, STAGE-01, STAGE-02, STAGE-03, STAGE-04, OPS-11, OPS-12, OBS-02, E2E-01, E2E-02
**Success Criteria** (what must be TRUE):
  1. With a fake T3 client, repeated `tick` calls carry one task through align, operator `approve`, implement, verify, rebase and publish to `awaiting_review` with a draft PR; every stage message ends with the exact `code-factory report` call and an invalid report is rejected with its validation error
  2. Running `tick` twice with no external change dispatches nothing the second time, a crash mid-tick is reconciled by the next `tick` with no double-dispatch or lost result, and an overlapping `tick` is refused by the lock
  3. A stalled or report-less stage retries with exponential backoff and ends in `failed` with `last_error` once attempts are exhausted; a red base yields `blocked` "base is red" with no agent spend; budget breach and usage-limit pause behave as specified; `stop` makes `tick` a no-op until `start`
  4. Operator can unblock with `answer`, revive a failed task with `retry`, and `hold`/`resume` a task without `tick` treating the idle thread as a crash; merged, closed and changes-requested PRs move the task to `done`, `cancelled` and `implementing`
  5. One real run in the `factory` container takes a trivial task to a draft PR that the operator merges by hand (code-factory never merges)
**Plans**: TBD

### Phase 4: Watchdog, Alerts and Debt Feeder
**Goal**: The conveyor runs 24/7 without silent failure: the operator is alerted on every event that needs a human, a watchdog notices a stuck conveyor, and an empty feature queue is refilled from the target's tech-debt backlog
**Depends on**: Phase 3
**Requirements**: ALERT-01, ALERT-02, WATCH-01, DEBT-01, DEBT-02
**Success Criteria** (what must be TRUE):
  1. Operator receives one Telegram message per task+state for awaiting_approval, awaiting_review (with PR link), blocked (with question), failed (with last_error), budget breach and global pause, and repeated ticks do not resend
  2. When ticks stop, a tick-silence alert arrives once `last_tick_at` is older than 3x the schedule interval
  3. A T3 scheduled watchdog wakes, runs `tick`, reads `status --json`, escalates a stuck or failed task, and leaves every task file untouched
  4. With no eligible feature task, exactly one `debt` task appears from `docs/tech_debt/active/**/*.md` under the configured gate; a feature task queued later is dispatched ahead of it, and the same backlog item is never queued twice
**Plans**: TBD

### Phase 5: Dogfood
**Goal**: code-factory processes its own backlog unattended, every task passing `make verify` and a cross-model verdict before a draft PR
**Depends on**: Phase 4
**Requirements**: DOG-01, DOG-02, DOG-03
**Success Criteria** (what must be TRUE):
  1. The runner executes from a pinned install, so a task that edits the code-factory working tree cannot change the runner mid-run
  2. code-factory is configured as its own target with `verify_command: make verify`, and operator-queued items plus tech-debt items are the work source
  3. Multiple tasks reach `awaiting_review` unattended, each draft PR carrying the spec, a green `make verify` and a passing cross-model verdict, with the WIP cap respected and nothing merged by code-factory
  4. Across the run the operator's only inputs are approvals, answers, and PR review and merge; no task file is hand-edited
**Plans**: TBD

## Progress

**Execution Order:**
Phases execute in numeric order: 1 → 2 → 3 → 4 → 5

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Store and Lifecycle | 4/4 | Complete | 2026-11-06 |
| 2. Clients | 1/6 | In Progress | - |
| 3. Full Tick | 0/TBD | Not started | - |
| 4. Watchdog, Alerts and Debt Feeder | 0/TBD | Not started | - |
| 5. Dogfood | 0/TBD | Not started | - |
