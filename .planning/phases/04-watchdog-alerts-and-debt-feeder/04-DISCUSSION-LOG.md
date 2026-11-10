# Phase 4: Watchdog, Alerts and Debt Feeder - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md - this log preserves the alternatives considered.

**Date:** 2026-11-10
**Phase:** 4-Watchdog, Alerts and Debt Feeder
**Areas discussed:** Alert owner and dedupe; Checks, thresholds, actions; Scheduler registration; Debt feeder rules

---

## Alert owner and dedupe

| Option | Description | Selected |
|--------|-------------|----------|
| Watchdog only | Watchdog derives alerts from store state; tick never uses Notifier | ✓ (after extensibility ask) |
| Tick for task events, watchdog for health | Two senders, two ledgers | |
| Tick only | Cannot alert on its own silence | |

**User's choice:** Asked "will we be able to add more emitters in future? I don't wanna hardcode 1". Resolved to shared `alerts.py` with `deliver()`, watchdog first caller; no registry, no channel list.
**Notes:** Ledger = global `alerts.jsonl`, key per entry into state; send-then-record, bounded retries (default 5); fixed one-screen text truncated ~1000 chars; no recovery messages.

## Checks, thresholds, actions

| Option | Description | Selected |
|--------|-------------|----------|
| One threshold via `health.run_health` | No own `run_stalled` threshold | ✓ |
| Own watchdog threshold as grace | Second copy of the number | |

**User's choice:** First asked "explain in ru. More context but concise", then chose one threshold.
**Notes:** `retry_task` dropped (retry resets attempts = unbounded loop). Check set: asked "why we need these checks?"; after an explanation that four checks are backstops for what tick already does, operator kept all 7 + `t3_unreachable` + `disk_low`. `budget_breach`: asked "maybe we drop cost tracking? T3 does it anyway?"; told T3 usage is unverified and budgets are the only spend cap; chose keep cost, tick persists `day_spend.json`; idea filed. Config presence: asked "what configs defines?"; answer "alerts optional. Watchdog should have default".

## Scheduler registration

| Option | Description | Selected |
|--------|-------------|----------|
| In-container shell loops from entrypoint | 8 lines, no timeout, untested | |
| Host systemd/cron via docker exec | Zero repo code; host must stay awake | |
| T3 scheduled task | Unverified, may wake an LLM | |
| cron in the image | Extra package and daemon | |
| `code-factory daemon` (Python) | Schedule in factory.yaml, subprocess timeouts, testable | ✓ |

**User's choice:** "too complex, simpler explanation in ru", then "looks hacky, is there a simpler and more explicit way?", then "should be able to work in both [laptop and server]. Preferably 24/7 server".
**Notes:** Telegram secret is not wired in the container (only claude_token, gh_token); wire in this phase.

## Debt feeder rules

| Option | Description | Selected |
|--------|-------------|----------|
| Feed when nothing queued or running | WIP cap bounds the pile-up | ✓ |
| Strictly one debt task unfinished | Forgotten PR stops feeding | |
| No feature task queued | Debt competes for slots | |

**User's choice:** Asked "explain in plain ru", chose option 1.
**Notes:** Key = file path forever (new `Task.source`). Priority: asked for configurable Effort (low/high) and Severity, default low effort + high severity; resolved to `prefer: severity|effort`. Read backlog from `origin/<base_ref>` via git (asked "explain 1 in steps"). Mask configurable; field labels configurable; a missing field must not fail or discard a file, which reverses the earlier "no Effort = not fed" answer; risk of trigger-gated items noted.

## Claude's Discretion

Debt task brief/title/priority; `tick_silent` before the first tick; `disk_low` path and threshold; `t3_unreachable` probe; exact definitions of the four backstop checks; tick interval key; module layout; requirement re-map and L26.

## Deferred Ideas

Drop cost tracking (filed `docs/ideas/2026-11-10-drop-cost-tracking.md`); bounded `retry_task`; recovery alerts; content-hash key; host timers; HB-01; TG-01.
