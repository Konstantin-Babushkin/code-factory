---
phase: 04-watchdog-alerts-and-debt-feeder
plan: 05
subsystem: docs-decisions
tags: [decision-log, requirements, roadmap, design, operator-guide, live-check-skipped]
status: complete

requires:
  - phase: 04-watchdog-alerts-and-debt-feeder
    provides: alerts, watchdog, debt feeder, daemon and token-scoped start script (plans 04-01..04-04)
provides:
  - "L26: D-01..D-21, amendments to L11/L19/L23/v0 s7, planner choices, consequences, live check outcome"
  - "REQUIREMENTS and ROADMAP re-mapped per 04-CONTEXT requirement_remap, SC6 added"
  - "design v0 s13, overview and the Russian operator guide match the build"
affects: [phase 5 dogfood (DOG-01 pinned install, live container check)]

actuals:
  tokens: 14000
  tasks: 2
  commits: 2

key-files:
  created:
    - docs/tech_debt/active/2026-11-10-workflow-diagrams-show-tick-sending-alerts.md
  modified:
    - docs/architecture/decision_log.md
    - .planning/REQUIREMENTS.md
    - .planning/ROADMAP.md
    - docs/design/v0.md
    - docs/architecture/overview.md
    - docs/HOW_TO_DEVELOP.md
    - docs/tech_debt/INDEX.md

key-decisions:
  - "WATCH-01, SCHED-01, SECRET-01 stay Pending: each depends on live behavior (t3 ping, daemon, token scoping) that the operator skipped"
  - "L26 and the operator guide state that the live check did not run; nothing claims live behavior"

requirements-completed: [ALERT-01, ALERT-02, DEBT-01, DEBT-02]

duration: 2 task commits plus the Task 1 checkpoint, one executor after resume
completed: 2026-11-10
---

# Phase 4 Plan 05: L26, Requirements Re-map and Docs Summary

L26 logs every Phase 4 decision and amendment, the requirements and roadmap are re-mapped to what was built (SCHED-01, SECRET-01 added, SC6 added), and design v0 s13, the overview and the Russian operator guide describe the system as built; the live container check was skipped by the operator.

## Task 1 checkpoint: live container check

Operator reply, verbatim:

> `skip: not now`

The live check did NOT run. These are verified only by offline tests and are not confirmed live:

- the daemon running once per task store in the container, and tick and watchdog runs in `docker logs factory`
- the token scoping (`TELEGRAM_BOT_TOKEN` count in the `t3 serve` `/proc/<pid>/environ`)
- one live Telegram alert for a task at a gate and none on the next run
- the recorded t3 `thread list` call against the real server (`make smoke`, `test_ping_reaches_the_container_server`)

Debt `2026-11-06-gh-telegram-live-smoke-deferred` stays open (not resolved, not moved). L26 "Live check" states the skip.

## Tasks

| Task | Commit | What |
|------|--------|------|
| 1 | n/a | operator checkpoint, answered `skip: not now` |
| 2 | 51bf727 | L26 in decision_log.md; REQUIREMENTS (ALERT-01/02, WATCH-01, DEBT-01/02 reworded, SCHED-01 and SECRET-01 added, traceability, coverage 72/7); ROADMAP Phase 4 Decisions, Requirements, SC1-SC5 reworded, SC6, spike row answered |
| 3 | 8665dcb | v0 s4 and s13 (new modules, import rules), overview (daemon, alerts, watchdog, watchdog_checks, debt_feeder, ports), HOW_TO_DEVELOP section in Russian |

## Verification

- `make verify` (run after both commits): `1918 passed, 6 deselected in 184.27s`; the pre-commit hook ran `make verify` on both commits and passed.
- Plan greps: `## L26` heading present, the D-01..D-21 loop printed no `missing` line, `SCHED-01|SECRET-01` count in REQUIREMENTS is 4, `72 total` present, `telegram_token` present in HOW_TO_DEVELOP.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] v0 s4 Watchdog bullet named an external scheduler and `retry_task`**
- **Found during:** Task 3 contradiction pass
- **Fix:** the bullet now says `code-factory daemon` runs the watchdog and the actions are `alert` and `run_tick` (L26).
- **Commit:** 8665dcb

**2. [Judgment] Requirement status after a skipped live check**
- The plan's Task 2 text sets WATCH-01, SCHED-01 and SECRET-01 Pending, but the plan frontmatter lists all seven ids for `requirements mark-complete`. Because the live check was skipped, WATCH-01, SCHED-01 and SECRET-01 stay `[ ]` / Pending and only ALERT-01, ALERT-02, DEBT-01, DEBT-02 are passed to `mark-complete`. The operator can flip the three after a live run.

### Non-code event

None. No commit rollback occurred; no foreign file was staged (`.planning/config.json`, `docs/ideas/INDEX.md`, `.gsd/` and the untracked `docs/ideas/*.md` were left alone).

## Tech debt

- Filed: `docs/tech_debt/active/2026-11-10-workflow-diagrams-show-tick-sending-alerts.md` (nice, effort low; INDEX row added). `docs/architecture/workflow.md` still draws tick sending alerts and an external scheduler; it was outside this plan's files.
- Resolved: none. `docs/tech_debt/active/2026-11-06-gh-telegram-live-smoke-deferred.md` stays open.

## Known Stubs

None.

## Threat Flags

None. Docs name the secret file and env var only, never a token or chat id value (T-04-05-02).

## Self-Check: PASSED

Verified present: L26 in decision_log.md, SCHED-01/SECRET-01 in REQUIREMENTS.md and ROADMAP.md, the new debt file and its INDEX row; commits 51bf727 and 8665dcb in `git log`.
