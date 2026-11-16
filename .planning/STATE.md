---
gsd_state_version: "1.0"
milestone: v1.0
current_phase: 5
current_phase_name: Dogfood
status: executing
stopped_at: Completed 05-05-PLAN.md
last_updated: "2026-11-16T06:10:40.894Z"
last_activity: 2026-11-13
last_activity_desc: Phase 4 complete, transitioned to Phase 5
state_head: aec09bda54d07153cd4f3f2e42486ff45798d221
progress:
  total_phases: 5
  completed_phases: 4
  total_plans: 43
  completed_plans: 42
milestone_name: milestone
---

# Project State

## Project Reference

See: .planning/PROJECT.md (updated 2026-11-11)

**Core value:** Queued tasks come back as verified, spec-matching draft PRs ready for human review, with every state transition decided by deterministic code and never by an LLM.
**Current focus:** Phase 5 — Dogfood

## Current Position

Phase: 5 (Dogfood) — EXECUTING
Plan: 6 of 6
Status: Ready to execute
Last activity: 2026-11-14 - Completed quick task 261114-8x8: Park Codex verifier: refresh debt card 2026-11-06-codex-verifier-deferred with T-0038 findings

Progress: [██████████] 98%

Old M1 core and old 02-01 client plumbing are shipped on main as baseline (see ROADMAP "Baseline"); they do not count as completed phases.

## Accumulated Context

### Decisions
Last activity: 2026-11-16 - Completed quick task 261116-87p: T-0047 skip malformed transcript usage lines instead of refusing the tick
Locked decisions L01-L20 live in `docs/architecture/decision_log.md` (PROJECT.md `<decisions>` block may lag).

- [Roadmap]: M0 (container) shipped pre-roadmap, recorded as Validated
- [Roadmap]: 5 phases follow the L20 build order (lifecycle rewrite, clients, full tick, watchdog/alerts/debt feeder, dogfood); old M1-M5 mapping and old Phase 2 plans dropped
- [L15]: pydantic v2 + pyyaml approved as runtime deps; dev adds types-PyYAML and pydantic mypy plugin
- [Ingest]: v0 and workflow.md mutual reference is benign; v0 wins
- [L16]: D-01..D-08 M1 gap resolutions logged
- [L17]: init creates the T3 project (O10); P2-D01..P2-D10, A3 and token wiring deferral confirmed at Phase 2 plan review
- [Phase 1]: [01-02] A-1 implemented as failed + retry -> queued (why-comment cites workflow.md)
- [Phase 1]: [01-01] D-01,D-02,D-04,D-06,D-07,D-08 implemented as confirmed; design v0 sections 5/9/10 updated
- [Phase ?]: Phase 01-02: reject/approve leave stage_attempts and attempt untouched (L22: only failed runs count)
- [Phase ?]: Phase 01-02: WIP-capped stage = stage after last gated stage before publish_pr, else first stage
- [Phase ?]: [Phase 01-03] gate_field checked only for stages whose field specs passed, so one bad spec gives one problem
- [Phase ?]: 02-02: ThreadStatus stays in core models.py; status guard exempts only its members (L22 amendment, plan 02-07 records in L23)
- [Phase ?]: 02-02: ruff N818 ignored project-wide; planned port errors lack Error suffix
- [Phase ?]: 02-03: find_thread skips a thread that vanishes between list and show; unknown t3 status is clipped to 40 chars and redacted
- [Phase ?]: 02-04: already-exists classified on gh stderr text, not exit code; Telegram URL built only inside send and errors raised from None
- [Phase ?]: 02-05: push is always --force-with-lease; conflict stays in progress and is resumable; clean_up tolerates only per-step already-gone messages
- [Phase ?]: 02-06: fakes are recording dataclasses; real client is the reference on fake/real disagreement; FakeCodeHost blocks only OPEN/CHANGES_REQUESTED heads
- [Phase ?]: 02-08: Telegram send errors name only the exception class; timeouts on mutating T3 calls are AgentIDEOutcomeUnknown; continue_rebase scans unmerged plus staged files
- [Phase ?]: 03-01: lease key is <stage>:<attempt> with task-wide attempt; AgentExecutor.start seeds heartbeat and worktree via show() so idle ticks write nothing
- [Phase ?]: 03-02: failed run goes to queued with Task.not_before; run-end events carry run_id; PR-state guard stops reject loops
- [Phase ?]: [03-03] TurnState.FAILED value is run_failed: status-name AST guard rejects the literal failed in stages/
- [Phase ?]: [03-03] Waiting thread uses the agent's own question only for outcome questions; poll never adopts the baseline run as ours
- [Phase ?]: 03-04: spawn_detached uses posix_spawnp setpgroup=0 (setsid unavailable in this interpreter); failed spawn rolls back command.started
- [Phase ?]: 03-05: each task is one commit (tests+impl) because pre-commit runs make verify and --no-verify is forbidden; claude transcript fixture is derived (debt filed)
- [Phase ?]: [03-06] Rebase/publish validate worktree, thread, branch, checkout in prepare (tick catches StageSetupError only there); conflict turn settled by continue_rebase, bounded by max_attempts_per_stage then abort to needs_human
- [Phase ?]: [03-07] report copies path fields only from inside the resolved task worktree (symlinks resolved), 1 MB report and 10 MB file caps; store owns every runner-written task file via atomic helpers
- [Phase ?]: [03-08] REPORT_RESERVED_FIELDS derives from StageReport.model_fields; a publish_pr stage consuming less than the shipped pr_body.md names needs its own templates/pr_body.md
- [Phase ?]: [03-09] Feedback is written only when a failure schedules a retry; a reattached start reads the saved prompt.md; ThreadNotFound in prepare is stage cannot start
- [Phase ?]: [03-09] Transient IDE errors (unavailable, outcome unknown) leave the intent lease for the next tick; permanent per-run errors become RunFailed with backoff; other exceptions propagate
- [Phase ?]: [03-10] retry sends a failed task to its failed stage with counters reset (option-b, operator-chosen); log as L24 in 03-14
- [Phase ?]: [03-11] Malformed task.yaml is never rewritten: logged each tick, listed failed in status (ASSUMPTION on TICK-10, record in L24)
- [Phase ?]: [03-11] Cost per run = tokens x factory.yaml prices, read once per tick before any write; unpriced model or unreadable usage refuses the tick; JournalEntry gains cost_usd
- [Phase ?]: [03-12] Verifier gets a different model via a fresh run-scoped T3 thread (option-a, operator-chosen); amends L08, log as L24 in 03-14
- [Phase ?]: [03-13] A tick step settles runner-owned stages (rebase, command, publish) before the repeat-tick no-op check; log lines gain stage, attempt, run_id and thread_id (no new LOG_FIELDS keys)
- [Phase ?]: [03-14] L24 logs D-01..D-16 and amends L08/L18/L22/L23 inside the entry; retry target (option-b) and fresh verifier thread (option-a) recorded; TICK-09 deferred to docs/ideas
- [Phase ?]: [03-16] SetupFailed counts prepare failures (queued only); bare AgentIDEError is permanent; per-task isolation writes no state, AssertionError propagates; poll runs before the budget check
- [Phase ?]: [03-17] Zero-token transcript records dropped in the reader only; verifier goal_met rule lives in the stage report model (VerifierReport) plus a loader rule, covering the report command and agent poll
- [Phase ?]: [03-18] Usage read per run provider via CompositeUsage (claudeAgent default); unread provider = cost unknown (None), logged and journaled null, never a tick refusal; budgets cannot cap unread providers
- [Phase ?]: [03-19] Worktree bound to the guarded branch inside GitClient via git worktree list --porcelain -z (operator chose option-c); no config key
- [Phase ?]: [03-20] L25: token usage read per agent provider (option 1); L24 amended for CR-01, CR-02, WR-01, WR-03, WR-05, WR-09
- [Phase ?]: 04-01: watchdog is the only alert sender; tick never names Notifier (D-01)
- [Phase ?]: 04-01: missing Telegram token is NoNotifier (undeliverable), retry budget untouched
- [Phase ?]: 04-02: run_stalled has no threshold of its own; uses health.run_health (D-09)
- [Phase ?]: 04-02: tick writes day_spend.json after its spend snapshot; watchdog ignores another UTC day
- [Phase ?]: 04-03: debt backlog read at the sha fetch_base returns; one task per path forever via Task.source; no feed while a task dir is unreadable
- [Phase 04]: 04-04: one daemon thread per job; factory.yaml read once at start; Telegram token only in daemon and watchdog env
- [Phase ?]: Phase 4 plan 05: L26 logged; live container check skipped by operator (skip: not now), WATCH-01/SCHED-01/SECRET-01 stay Pending
- [Phase ?]: 05-01: runner sha embedded by export-subst in runner_sha.txt; image runner built from git archive of one commit (L28)
- [Phase ?]: D-10 acceptance_run session: own worktree branched from the task branch HEAD (operator: a)
- [Phase ?]: D-09a acceptance check format is a prompt rule, not a structured schema
- [Phase ?]: 05-03: stages renamed run_checks/ai_review/human_review; pins keep old names (L21); criterion-4 override drops acceptance_run, plan gate stays human (L28)
- [Phase ?]: 05-04: ten closed FailureKind values, classified by lifecycle.failure_kind from event and stage role flags; Operations._steer writes failure too (flagged ASSUMPTION in L28)
- [Phase ?]: 05-05 D-17: export only finished tasks (done or cancelled); a failed task is refused until retried or cancelled

### Pending Todos

None yet.

### Blockers/Concerns

Open design gaps (Phase 1 gaps closed by L16):

- [Phase 4] Review warnings WR-01..WR-06, WR-08 are recorded only in `04-REVIEW.md` (WR-07 and IN-04 filed as debt); the factory image does not install code-factory (tech debt `2026-11-11-factory-image-lacks-code-factory-and-daemon-logs`).
- [Phase 3/5] O9 deferred: Codex login skipped; interim verifier is a fresh Claude session on a different model (tech debt `2026-11-06-codex-verifier-deferred`). `gsd_version` pin vs stale installs: tech debt `2026-11-06-stale-gsd-installs`.

### Quick Tasks Completed

| # | Description | Date | Commit | Status | Directory |
|---|-------------|------|--------|--------|-----------|
| 261112-3gf | skip unreadable threads in find_thread (T-0005) | 2026-11-12 | d16a6f6 | Verified | [261112-3gf-skip-unreadable-threads-in-find-thread-t](./quick/261112-3gf-skip-unreadable-threads-in-find-thread-t/) |
| 261112-3s1 | clean-up refuses while worktree remains | 2026-11-12 | cfe4803 | Verified | [261112-3s1-clean-up-refuses-while-worktree-remains](./quick/261112-3s1-clean-up-refuses-while-worktree-remains/) |
| 261112-5ul | tests hermetic against runner env | 2026-11-12 | 8df5a4a | Verified | [261112-5ul-tests-hermetic-against-runner-env](./quick/261112-5ul-tests-hermetic-against-runner-env/) |
| 261112-78d | invalid UTF-8 task, config and prompt files report clean errors (T-0008) | 2026-11-12 | b4b1d6d | Verified | [261112-78d-invalid-utf8-task-config-and-prompt-file](./quick/261112-78d-invalid-utf8-task-config-and-prompt-file/) |
| 261112-79y | task threads carry live status in T3 (T-0009, L29) | 2026-11-12 | d56b1c4 | Needs Review | [261112-79y-t-0009-task-threads-carry-live-status-in](./quick/261112-79y-t-0009-task-threads-carry-live-status-in/) |
| 261112-7bl | T-0010 continue_rebase ignores intended conflict-marker lines | 2026-11-12 | 8a994d9 | Verified | [261112-7bl-t-0010-continue-rebase-ignores-intended-](./quick/261112-7bl-t-0010-continue-rebase-ignores-intended-/) |
| 261112-8un | pipeline target checks (T-0012) | 2026-11-12 | f4ddce5 | Verified | [261112-8un-pipeline-target-checks](./quick/261112-8un-pipeline-target-checks/) |
| 261112-i66 | T-0015 verify the pid before command cancel signals it | 2026-11-12 | 0ffbd04 | Verified | [261112-i66-t-0015-verify-the-pid-before-command-can](./quick/261112-i66-t-0015-verify-the-pid-before-command-can/) |
| 261112-i7s | bound six factory.yaml numbers (T-0016) | 2026-11-12 | 91e7d4d | Verified | [261112-i7s-bound-six-factory-yaml-numbers-t-0016](./quick/261112-i7s-bound-six-factory-yaml-numbers-t-0016/) |
| 261113-1wp | JSON logs keep worktree and git context keys (T-0017) | 2026-11-13 | 1cc929c | Verified | [261113-1wp-t-0017-add-dropped-extras-to-log-fields](./quick/261113-1wp-t-0017-add-dropped-extras-to-log-fields/) |
| 261113-24u | T-0018 phase 3 review dead bits | 2026-11-13 | 3f4b6e6 | Verified | [261113-24u-t-0018-phase-3-review-dead-bits](./quick/261113-24u-t-0018-phase-3-review-dead-bits/) |
| 261113-37s | T-0011 static HTML dashboard of task lifecycle (L30) | 2026-11-13 | 58d7fc6 | passed | [261113-37s-t-0011-static-html-dashboard-of-task-lif](./quick/261113-37s-t-0011-static-html-dashboard-of-task-lif/) |
| 261113-8q6 | T-0023 PR body length cap | 2026-11-13 | 17554ef | passed | [261113-8q6-t-0023-pr-body-length-cap](./quick/261113-8q6-t-0023-pr-body-length-cap/) |
| 261113-3g7 | host auto-update of the pinned runner (T-0019, L31) | 2026-11-13 | ec9b5a1 | Verified | [261113-3g7-host-auto-update-of-the-pinned-runner-t-](./quick/261113-3g7-host-auto-update-of-the-pinned-runner-t-/) |
| 261113-9v6 | T-0025 revoke old T3 token session found late by client label | 2026-11-13 | 8c98cf1 | Verified | [261113-9v6-t-0025-revoke-old-t3-token-session-found](./quick/261113-9v6-t-0025-revoke-old-t3-token-session-found/) |
| 261113-8oe | Archive verifier/acceptance session threads when their run lease ends (T-0024) | 2026-11-13 | 06cf491 | Verified | [261113-8oe-archive-verifier-acceptance-session-thre](./quick/261113-8oe-archive-verifier-acceptance-session-thre/) |
| 261113-8mq | debt feeder stops while a debt task is failed; oversized item warned once (T-0021) | 2026-11-13 | dde908e | Verified | [261113-8mq-debt-feeder-stops-while-a-debt-task-is-f](./quick/261113-8mq-debt-feeder-stops-while-a-debt-task-is-f/) |
| 261113-b2y | T-0026 log task id and stage on turn sent and run adopted | 2026-11-13 | 0287075 | Verified | [261113-b2y-t-0026-log-task-id-and-stage-on-turn-sen](./quick/261113-b2y-t-0026-log-task-id-and-stage-on-turn-sen/) |
| 261113-x7l | T-0030: name worktree path .code-factory/$task/spec.md and plan.md in discuss/plan prompts, add render test, resolve debt item | 2026-11-14 | d97cd7e | passed | [261113-x7l-t-0030-name-worktree-path-code-factory-t](./quick/261113-x7l-t-0030-name-worktree-path-code-factory-t/) |
| 261114-197 | T-0033 name T3 mutating operations once and log their context | 2026-11-14 | 445c868 | Verified | [261114-197-t-0033-name-t3-mutating-operations-once-](./quick/261114-197-t-0033-name-t3-mutating-operations-once-/) |
| 261114-8x8 | Park Codex verifier: refresh debt card 2026-11-06-codex-verifier-deferred with T-0038 findings | 2026-11-14 | aec09bd | Verified | [261114-8x8-park-codex-verifier-refresh-debt-card-20](./quick/261114-8x8-park-codex-verifier-refresh-debt-card-20/) |
| 261116-87p | T-0047: skip malformed transcript usage lines in ClaudeUsageReader instead of refusing the tick | 2026-11-16 | 840c890 | Verified | [261116-87p-t-0047-implement-spec-code-factory-t-004](./quick/261116-87p-t-0047-implement-spec-code-factory-t-004/) |

## Deferred Items

Items acknowledged and carried forward from previous milestone close:

| Category | Item | Status | Deferred At |
|----------|------|--------|-------------|
| *(none)* | | | |

## Session Continuity

Last session: 2026-11-11T05:00:12.940Z
Stopped at: Completed 05-05-PLAN.md
Resume file: None

## Performance Metrics

| Plan | Duration | Tasks | Files |
|------|----------|-------|-------|
| Phase 01 P01 | 25min | 3 tasks | 19 files |
| Phase 01 P02 | 40min | 1 tasks | 13 files |
| Phase 01 P03 | 35min | 3 tasks | 9 files |
| Phase 01 P04 | 45min | 3 tasks | 7 files |
| Phase 01 P05 | 25min | 2 tasks | 8 files |
| Phase 02 P02 | 30min | 3 tasks | 18 files |
| Phase 02-clients P03 | 35min | 3 tasks | 20 files |
| Phase 02-clients P04 | 30min | 3 tasks | 16 files |
| Phase 02 P05 | 40min | 3 tasks | 2 files |
| Phase 02 P06 | n/a | 2 tasks | 3 files |
| Phase 02-clients P07 | 24min | 3 tasks | 11 files |
| Phase 02 P08 | 25min | 3 tasks | 24 files |
| Phase 03-full-tick P01 | 35min | 2 tasks | 25 files |
| Phase 03 P02 | 40min | 3 tasks | 15 files |
| Phase 03 P03 | 30min | 3 tasks | 12 files |
| Phase 03 P04 | 14min | 2 tasks | 5 files |
| Phase 03 P05 | 20min | 2 tasks | 8 files |
| Phase 03 P06 | 30min | 3 tasks | 14 files |
| Phase 03 P07 | 25min | 2 tasks | 7 files |
| Phase 03 P08 | 40min | 3 tasks | 19 files |
| Phase 03 P09 | 65min | 3 tasks | 14 files |
| Phase 03 P10 | 25min | 3 tasks | 5 files |
| Phase 03 P11 | 50min | 3 tasks | 16 files |
| Phase 03 P12 | 40min | 3 tasks | 14 files |
| Phase 03 P13 | 45min | 2 tasks | 8 files |
| Phase 03 P14 | 40min | 2 tasks | 7 files |
| Phase 03 P15 | 20min | 2 tasks | 4 files |
| Phase 03 P16 | 45min | 3 tasks | 9 files |
| Phase 03 P17 | 25min | 2 tasks | 8 files |
| Phase 03 P18 | 40min | 2 tasks | 13 files |
| Phase 03 P19 | 35min | 3 tasks | 10 files |
| Phase 03 P20 | 25min | 3 tasks | 25 files |
| Phase 04 P01 | n/a | 3 tasks | 21 files |
| Phase 04 P02 | 3 task commits | 3 tasks | 24 files |
| Phase 04 P03 | 3 task commits | 3 tasks | 25 files |
| Phase 04 P04 | 2 task commits | 2 tasks | 19 files |
| Phase 04 P05 | 2 task commits after checkpoint | 2 tasks | 8 files |
| Phase 05 P01 | n/a | 3 tasks | 25 files |
| Phase 05 P02 | 75min | 3 tasks | 28 files |
| Phase 05 P03 | ~1h | 3 tasks | 41 files |
| Phase 05 P04 | n/a | 3 tasks | 19 files |
| Phase 05 P05-05 | 60min | 3 tasks | 19 files |
