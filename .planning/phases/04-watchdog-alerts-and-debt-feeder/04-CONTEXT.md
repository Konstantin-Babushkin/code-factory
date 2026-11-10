# Phase 4: Watchdog, Alerts and Debt Feeder - Context

**Gathered:** 2026-11-10
**Status:** Ready for planning

<domain>
## Phase Boundary

The conveyor runs 24/7 without silent failure. Three deliverables:

1. `code-factory watchdog`: code-only (no LLM, L19/L07) health checks with evidence, closed runbook (`alert`, `run_tick`), never writes task files (L03).
2. Telegram alerts for every event that needs a human, delivered once per event (L11).
3. Debt feeder: when the conveyor is idle, `tick` creates one `debt` task from the target's tech-debt backlog.

Plus the wiring that makes them run: `code-factory daemon` (schedules `tick` and `watchdog`) and the Telegram secret in the container.

Out of scope: dogfood and pinned install (Phase 5); Telegram two-way bot (TG-01); external heartbeat (HB-01); removing cost tracking (idea, see deferred); usage-limit global pause (D-14 of Phase 3); red-base check (idea).
</domain>

<decisions>
## Implementation Decisions

Locked and not re-decided here: L03, L07, L11, L12, L18 (health/watchdog import rules), L19 (amended below), L20, L21, L22, L23, L24, L25. Operator priority throughout: simplest, explicit, maintainable. The operator asked for plain-Russian explanations repeatedly when a question was unclear.

### Alerts: owner, dedupe, delivery
- **D-01:** **The watchdog is the only alert sender in Phase 4.** It derives alerts from the current store state each run (state-based, not event-based). `tick` never touches `Notifier`. Alerts keep working when `tick` is dead. This amends the v0 §7 line "alert emission ... Phase 4" (tick) and follows L19 step 3.
- **D-02:** **Shared `alerts.py`, not a watchdog-internal sender.** A typed `Alert` (carries its dedupe key and evidence) and one `deliver(alerts, notifier, ledger)`. The watchdog is the first caller; a later caller (tick or any command) is one more call site and gets dedupe for free. A new channel is a new `Notifier` implementation. No emitter registry and no channel list in yaml (operator: "don't hardcode one emitter", chosen shape = shared `deliver()`).
- **D-03:** **Dedupe ledger is a global append-only `<tasks_dir>/alerts.jsonl`, owned only by `alerts.py`** (not inside task dirs, so L03 holds). Key = task id + stage + status + the time the task entered that state (from the journal): each entry into a state alerts once; failed -> retry -> failed alerts again; repeated watchdog runs do not. Tick-silence key = the `last_tick_at` value (one alert per outage). The watchdog-sent keys are the only ones needing a ledger; the ledger is rebuildable evidence, not task state.
- **D-04:** **Send, then record; retry on the next run, bounded.** At-least-once: a crash between send and record may duplicate one message, never lose one. A failed send is not recorded and is retried on the next watchdog run. The ledger keeps attempt count and last error per alert; after N failures (default 5) stop retrying and log an error (CLAUDE.md non-critical tier: bounded, no zombie loop).
- **D-05:** **Fixed one-screen message, detail truncated in `alerts.py`.** Lines: task id + title, stage, status, one evidence line (PR URL at the final gate / question / `last_error` / check evidence), then `code-factory show <id>`. Detail truncated to about 1000 chars with an ellipsis before send (closes debt `2026-11-09-telegram-no-length-cap`). No recovery ("tick is back") messages. No overridable template.
- **D-06:** **Alert events** (ROADMAP SC3): waiting at a human gate (PR link at the final gate), `blocked` (with question), `failed` (with `last_error`), budget breach, tick silence. "Global pause" (ALERT-01) is dropped: it does not exist after Phase 3 D-14.

### Config presence
- **D-07:** **`alerts:` stays optional; `watchdog:` has built-in defaults.** No `watchdog:` block -> the L19 default table (tick_silent 15 min, stuck_in_state 240 min, ...). No `alerts:` block -> delivery is disabled and the watchdog logs an error ("alerts not configured") for every finding that would have been sent; it does not exit nonzero on that alone. Operator risk accepted: with no `alerts:` findings reach only the log. `alerts.destination` is the Telegram chat id; the bot token comes from `TELEGRAM_BOT_TOKEN` (never in yaml).

### Checks, thresholds, actions
- **D-08:** **Nine checks:** the seven in SC1 (`tick_silent`, `run_stalled`, `stuck_in_state`, `retry_loop`, `thread_missing`, `wip_over_cap`, `budget_breach`) plus `t3_unreachable` and `disk_low`. No stale-tick-lock check (the lock is an `flock`; the kernel releases it when tick dies) and no red-base check (Phase 3 D-15). Each finding is `{check, task, observed, threshold, source}`. Thresholds and actions come from `factory.yaml` `watchdog.checks`; the check set itself is closed code. Operator chose to keep the four backstop checks (`run_stalled`, `retry_loop`, `thread_missing`, `wip_over_cap`) even though tick already enforces the same facts; they are cheap pure functions.
- **D-09:** **`run_stalled` has no threshold key of its own.** It calls `health.run_health` with the existing `stall_timeout_minutes` / `stage_timeout_minutes` (no second copy of the stall logic, SC4). A stalled lease seen by the watchdog means tick did not reconcile it: action `run_tick`; if the same finding persists after the tick, send an alert. This amends the L19 sample yaml (`run_stalled: threshold_minutes: 15`).
- **D-10:** **`retry_task` is dropped from Phase 4.** The closed action set is `alert`, `run_tick`. The operator `retry` command resets `attempt` and `stage_attempts` (`lifecycle._retry`), so an automatic retry would be an unbounded fail-retry loop that spends budget. No default check mapped to it. Amends L19 and ROADMAP SC2. Add it back only when a real check needs it, with a hard per-task bound. **Reversibility:** reversible: re-adding is one action function plus a bound.
- **D-11:** **Actions never write task files themselves.** `run_tick` invokes the tick command; `alert` calls `deliver()`. The "store unchanged" test (SC2) compares the store before and after with `tick` replaced by a fake runner command; it proves the watchdog's own writes, not the invoked tick's.
- **D-12:** **Cost tracking from Phase 3 is kept; `budget_breach` reads persisted figures.** Tick writes a small `<tasks_dir>/day_spend.json` `{day, usd}` next to `last_tick_at` on each tick (the runner stays the only writer of runner state). The watchdog reads it plus `Task.cost_usd` per task, so it needs no usage client, no price table and has no unpriced-model refusal path. `budget_breach` covers the per-day halt (every dispatch skipped as `daily_budget`) and per-task overruns.

### Scheduling and container wiring
- **D-13:** **`code-factory daemon` schedules `tick` and `watchdog`, inside the container.** Must work on a laptop and on a 24/7 server, so no dependence on host cron/systemd. The daemon reads the intervals from `factory.yaml` (a `tick` interval and `watchdog.check_every_minutes`, which finally gets a consumer), runs each command as its own subprocess (watchdog independent of tick, L19) with a timeout that kills a hung run, and logs. Started from `infra/factory/entrypoint.sh` as one background line; `t3 serve` stays the main process. The "when to run next / timeout" decision is a pure function with fake-clock table tests. Rejected: shell loops in the entrypoint (operator: hacky; no timeout, so a hung tick would block the loop and the flock would defeat `run_tick`), host cron/systemd timers (host may sleep), T3 scheduled task (unverified; may wake an LLM turn), cron in the image.
- **D-14:** **Telegram secret is wired in this phase.** `infra/factory/secrets` has only `claude_token` and `gh_token`; without a `telegram_token` secret and an entrypoint export of `TELEGRAM_BOT_TOKEN`, every alert in the container fails with `TELEGRAM_BOT_TOKEN is not set`. The token must reach the watchdog process only (not the agents' env).

### Debt feeder
- **D-15:** **The feeder runs inside `tick`** (it creates tasks, so only the runner may do it; the watchdog never writes the store, L03; v0 §7 already places it there), after reconcile and before dispatch.
- **D-16:** **Feed when the conveyor is idle:** no task in `queued` or `running`. Tasks waiting at a gate or at review do not block feeding. A fed task is `queued`, so the next tick does not feed again; the WIP cap (`wip_review_cap`) stops the pile-up. "Feature task queued later is dispatched ahead" is already true: `decide_dispatches` sorts `kind is not FEATURE` first.
- **D-17:** **Idempotency key = repo-relative file path, forever.** New `Task.source` (path) field; one path yields at most one task for all time, including failed or cancelled ones. Only the operator re-queues an item by hand (DEBT-02). Content hash rejected (any typo fix would re-feed).
- **D-18:** **Priority is one config key `debt_feeder.prefer: severity | effort`** (default `severity`). Order: primary key, then the other key, then oldest `Date`. Fixed directions: severity blocker > must > nice; effort low before high. Default order is therefore blocker+low, blocker+high, must+low, and so on (operator: "start with lower effort and higher severity").
- **D-19:** **Backlog is read from the base ref through git, not the working copy.** After `fetch_base`, list and read files at `origin/<base_ref>`. Two new `SourceControl` methods (list files by glob at a ref, read a file at a ref) with fakes and contract tests; the L23 port guardrail allows it because a caller now needs them. Reason: `target.checkout` can be stale, dirty or on another branch, and the merge that moves an item from `active/` to `resolved/` must be visible.
- **D-20:** **Mask and field names are configurable; parsing is lenient.** `debt_feeder.source_glob` default `docs/tech_debt/active/**/*.md`. The field labels default to `Severity:`, `Effort:`, `Date:` and are configurable. A missing field never fails the feed and never discards a file: a file without a field sorts after files that have it for that key. An unreadable or unparsable file is skipped with a log line; the rest continue. `debt_feeder.gate` is gone (L21); `enabled` stays.
- **D-21:** **`Effort:` is a new field** (`low | high`) added to `docs/tech_debt/TEMPLATE.md`; the ~55 existing items have none and sort last for the effort key. Operator accepted that trigger-gated items ("revisit when X") without a field can eventually be fed; the control is narrowing `source_glob` so such files are outside it.

### Claude's Discretion (not discussed; researcher/planner decide within these bounds)
- Task brief and title of a debt task (title from the item heading, brief from the item text); debt task `priority` default.
- `tick_silent` when `last_tick_at` does not exist yet; `disk_low` path and threshold; `t3_unreachable` probe (the `AgentIDE` port has no ping; adding one is allowed by the L23 guardrail because a caller now needs it; the exact t3 call is unverified); `stuck_in_state`, `retry_loop`, `thread_missing`, `wip_over_cap` exact definitions and defaults; the `tick` interval key name and defaults.
- `watchdog` and daemon module layout and the typed `WatchdogConfig`; import-linter contracts (watchdog imports `health`, not `lifecycle`'s writer half; `alerts.py` imports ports only); log lines on decision branches.
- Requirement re-map (below) and the new decision-log entry `L26`.
</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Project rules
- `AGENTS.md` (symlink `CLAUDE.md`) - gate `make verify`, invariants (runner is the only writer of `task.yaml`), finishing-work and debt-filing rules.
- `docs/CODING_VALUES.md` - coding standard.

### Decisions
- `docs/architecture/decision_log.md` - L03 (single writer), L07 (code-first watchdog), L11 (monitoring baseline), L12, L18 (health/watchdog import rules), L19 (watchdog; D-08/D-09/D-10 amend it), L20 (build order), L21 (`debt_feeder.gate` removed), L22-L25 (task model, ports guardrail, tick, usage). New entry `L26` needed to log D-01..D-21 amendments.
- `docs/architecture/ideal_decisions.md` - I01-I05 must not be blocked (I04: LLM watchdog enrichment, later).

### Design
- `docs/design/v0.md` §7 (tick algorithm; "alert emission" line moves to the watchdog), §9 (config: `debt_feeder`, `alerts`, add `watchdog`, tick interval), §10 (CLI: add `watchdog`, `daemon`), §11 (failure handling and alerts), §13 (modules: `health.py`, `debt_feeder.py`, `alerts.py`).
- `docs/architecture/overview.md`, `docs/HOW_TO_DEVELOP.md`.

### Phase inputs
- `.planning/ROADMAP.md` Phase 4 goal and success criteria (SC1 check list, SC2 actions, SC3 alerts, SC4 health reuse, SC5 feeder) - SC1/SC2/SC3 need rewording per D-08..D-10, D-06.
- `.planning/REQUIREMENTS.md` Alerts and Watchdog, Debt Feeder sections.
- `.planning/phases/03-full-tick/03-CONTEXT.md` - D-03 backoff, D-13 cost, D-14/D-15 deferrals.

### Infra and templates
- `infra/factory/entrypoint.sh`, `infra/factory/compose.yaml`, `infra/factory/Dockerfile`, `infra/factory/secrets/` - daemon start, Telegram secret.
- `docs/tech_debt/TEMPLATE.md`, `docs/tech_debt/INDEX.md` - add `Effort:`.

### Debt touched by this phase
- `docs/tech_debt/active/2026-11-09-telegram-no-length-cap.md` - closed by D-05.
- `docs/tech_debt/active/2026-11-09-budget-limit-compare-lives-twice.md` - check before `budget_breach` reuses the predicates.
- `docs/tech_debt/active/2026-11-09-usage-limit-pause-deferred.md` - context for why there is no global-pause alert.

### Code
- `src/code_factory/{health,tick,lifecycle,models,ports,task_store,operations,cli,status}.py`, `src/code_factory/clients/{telegram,git}.py`, `tests/fakes.py`, `tests/test_ports_contract.py`, `tests/test_architecture.py`.
</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `health.py`: pure `run_health`, `backoff_seconds`, `day_start`, `run_cost_usd`, `is_over_task_budget`, `is_over_day_budget` - the watchdog reuses these, no second copy.
- `ports.py`: `Notifier.send(text)` already exists; `clients/telegram.py` reads `TELEGRAM_BOT_TOKEN`, takes the destination in its constructor. `SourceControl.fetch_base` exists; list/read-at-ref do not.
- `task_store.py`: `read_last_tick_at`, `write_last_tick_at`, `read_journal`, `load_tasks`, `tick_lock` (flock), atomic write helpers - add `day_spend.json` beside `last_tick_at`.
- `lifecycle.py`: `has_run_in_flight`, `waiting_gate_kind`, `waiting_at_pr_gate`, `decide_dispatches` (feature before debt), `DecisionReason`.
- `models.py`: `DebtFeederConfig(enabled, source_glob)`, `AlertsConfig(destination)`, `TaskKind.DEBT`, `Task` (no `source` yet), `JournalEntry.cost_usd`, `ThreadState`.
- `operations.py`: `add`, `retry` (resets attempts, which is why D-10 drops `retry_task`).

### Established Patterns
- Pure decision modules with named table tests; I/O behind intent-named boundaries; collaborators built in `cli.py` `default_collaborators`.
- Typed frozen pydantic models; typed results over exceptions for expected outcomes.
- Fakes are recording dataclasses with a shared contract suite; real client is the reference when they disagree.
- AST guard: no stage id or status name outside `status.py` / `lifecycle.py`.

### Integration Points
- New: `watchdog.py` (checks + runbook), `alerts.py`, `debt_feeder.py`, `daemon.py`, `WatchdogConfig` in `models.py`, `Task.source`, `SourceControl` list/read at ref, optional `AgentIDE` ping, `day_spend.json` write in tick, `watchdog` and `daemon` CLI commands, entrypoint and compose changes.
- Import-linter contracts: `watchdog` -> `health`, `ports`, `models`, read-only store view, never `lifecycle`'s writers; `alerts` -> `ports`, `models`; `daemon` -> `process` only.
</code_context>

<specifics>
## Specific Ideas

- "Will we be able to add more emitters in future? I don't wanna hardcode 1" (D-02).
- Scheduler must "work in both" laptop and 24/7 server, preferably server; shell loops looked hacky (D-13).
- Priority "should be configurable: Effort (low / high), severity (blocker / must / nice). Default = start with lower effort and higher severity" (D-18).
- Mask, field names configurable; a missing field must not fail the process or discard a file (D-20).
- "Alerts optional. Watchdog should have default" (D-07).
</specifics>

<deferred>
## Deferred Ideas

- Drop cost tracking and budgets, relying on T3's own usage display. Operator floated it; unverified that T3 exposes usage (`ThreadState` has none) and it would remove the `per_task`/`per_day` caps (paid-API drain is severity blocker). Needs its own decision amending L24/L25. Filed in `docs/ideas/`.
- `retry_task` runbook action with a hard per-task bound (D-10).
- Recovery ("tick is back") alerts; overridable alert text template; channel list in yaml (D-02, D-05).
- Content-hash idempotency key and re-feeding failed items (D-17); strictly one unfinished debt task (D-16 alternative).
- Host systemd/cron timers as an alternative scheduler; external heartbeat for a downed container (HB-01).
- Two-way Telegram bot (TG-01).

### Reviewed Todos (not folded)
None - no todos matched this phase.
</deferred>

<requirement_remap>
## Requirement re-map (for the planner)

- ALERT-01: reword to the SC3 event list; drop "global pause"; delivery per D-01..D-06.
- ALERT-02: reword to `tick_silent.threshold_minutes` (L19), not "3x the schedule interval".
- WATCH-01: currently `[x]` and describes an LLM "watchdog agent woken by a T3 scheduled task"; this contradicts L19/L07 and the roadmap. Reset to pending and reword: code-only `code-factory watchdog` with the D-08..D-11 checks and actions.
- DEBT-01: remove "gated per `debt_feeder.gate`" (L21); add D-15..D-21.
- DEBT-02: key = file path forever (D-17).
- New: SCHED-01 `code-factory daemon` (D-13), SECRET-01 Telegram secret wiring (D-14).
- ROADMAP SC1 (nine checks), SC2 (`alert`, `run_tick` only), SC3 (no global pause) reworded; decision-log `L26`; v0 §7, §9, §10, §11, §13 updated in the same change as the code.
</requirement_remap>

---

*Phase: 4-Watchdog, Alerts and Debt Feeder*
*Context gathered: 2026-11-10*
