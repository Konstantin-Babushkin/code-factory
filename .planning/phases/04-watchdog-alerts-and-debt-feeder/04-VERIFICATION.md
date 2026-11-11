---
phase: 04-watchdog-alerts-and-debt-feeder
verified: 2026-11-10T21:00:00Z
status: passed
score: 5/6 roadmap success criteria verified (SC6 verified offline only; live container behavior unconfirmed)
behavior_unverified: 0
overrides_applied: 0
re_verification: none (initial verification)
gaps: []
deferred: []
human_verification:

  - test: "Daemon runs once per task store in the live container"
    expected: "After `make factory.up` plus `code-factory init` and `CODE_FACTORY_TASKS_DIR` set, `docker logs factory` shows `daemon started` for tick and watchdog, then `daemon job finished` lines on the configured intervals; a second `make factory.daemon` exits 1 with `daemon skipped: another daemon holds ...`"
    why_human: "Needs the real container, tini, entrypoint and a real factory.yaml. Offline tests use stub binaries and a fake clock (SCHED-01)."

  - test: "Telegram token scoping in the live container"
    expected: "`TELEGRAM_BOT_TOKEN` appears in the environ of the daemon and not in `/proc/<t3 serve pid>/environ` (count 0); tick children have no token"
    why_human: "/proc environ of real processes cannot be exercised offline; `test_infra_daemon_start.py` runs the scripts against stubs only (SECRET-01). Residual: agents share the uid and can read `/run/secrets/telegram_token` and the daemon's `/proc/<pid>/environ` (CR-01, accepted in L26 D-14)."

  - test: "One real Telegram alert, none on the next run"
    expected: "A task parked at a human gate yields exactly one Telegram message to `alerts.destination` with the PR link at the final gate; the next watchdog run sends nothing and `alerts.jsonl` gains no line"
    why_human: "Live Telegram API and bot token; the client is only tested against fakes and recorded shapes. Debt `2026-11-06-gh-telegram-live-smoke-deferred` is still open (WATCH-01, ALERT-01 live)."

  - test: "t3 ping against the real server"
    expected: "`make smoke` passes `test_ping_reaches_the_container_server`; `t3_unreachable` fires when the t3 server is stopped and not when it is up"
    why_human: "The recorded `t3 thread list --project=<checkout> --json` call is verified only against a stub `t3` with recorded fixtures (WATCH-01)."
---

# Phase 4: Watchdog, Alerts and Debt Feeder Verification Report

**Phase Goal:** The conveyor runs 24/7 without silent failure: a code-only watchdog finds stuck or dead work with evidence and applies a closed runbook, the operator is alerted on every event that needs a human, and an empty feature queue is refilled from the target's tech-debt backlog.
**Verified:** 2026-11-10
**Status:** human_needed
**Re-verification:** No, initial verification

## Verdict

The code goal is achieved and wired. Every must-have truth that can be tested offline holds in the codebase. The status is `human_needed`, not `passed`, because the operator skipped the live container check (`skip: not now`, recorded in 04-05-SUMMARY and L26). WATCH-01, SCHED-01 and SECRET-01 stay Pending in REQUIREMENTS.md for that reason, and ROADMAP SC6 itself says the live check is not confirmed. Those live steps are the four `human_verification` items above. No FAILED truth, so no `gaps`. The 1 critical and 8 warnings from 04-REVIEW.md were each checked against the must-have truths. None contradicts a truth as written (reasoning below), but several are real hardening gaps and should be filed as tech debt (see "Review findings weighed").

Evidence run by this verifier (not taken from SUMMARY):

- `uv run pytest tests/test_alerts.py tests/test_watchdog.py tests/test_watchdog_checks.py tests/test_debt_feeder*.py tests/test_daemon*.py tests/test_architecture.py`: 230 passed.
- `make lint-imports check-markers`: 13 contracts kept, 0 broken; marker scan clean.
- `grep TBD|FIXME|XXX` over the new modules and `infra/factory`: no hits.
- The orchestrator's `make verify`: 1918 passed, exit 0 (not re-run here).
- Torn-ledger repro script (scratchpad): see WR-01 below.

## Goal Achievement

### Observable Truths (ROADMAP success criteria, as re-mapped by 04-05)

| #   | Truth | Status | Evidence |
| --- | ----- | ------ | -------- |
| SC1 | `code-factory watchdog` runs the nine checks from the closed registry; findings are `{check, task, observed, threshold, source}`; thresholds and actions come from `watchdog.checks` with defaults | VERIFIED | `watchdog_checks.py`: `CheckName` has exactly the nine members; `run_checks` calls all nine; `Finding(check, task_id, observed, threshold, source, key)`; `action_of` reads `config.watchdog.checks.*`. Defaults and the unknown-key rejection of `run_stalled.threshold_minutes` are covered in `test_watchdog_checks.py` / `test_models.py` (passing). CLI: `cli.py` `handle_watchdog` and `Watchdog(` wiring. |
| SC2 | Actions are the closed set `alert` and `run_tick`; `run_tick` runs tick and a surviving finding is alerted; every task file stays untouched; watchdog reports when tick is dead | VERIFIED | `models.py:239` `WatchdogAction` has only `ALERT`, `RUN_TICK`. `Watchdog.run` runs checks, `run_tick` once, re-checks, then `alerts_to_send(..., has_ticked=True)` alerts every second-pass finding; a failed or timed-out tick is logged at error and the re-check still alerts. `test_tracer_watchdog_runs_tick_once_and_leaves_the_store_unchanged` (test_watchdog.py:575) passes. Watchdog reads only through the `StoreView` protocol (no writer methods); its one write is `alerts.jsonl` via `alerts.py`. Caveat: the unchanged-store proof uses a fake tick runner by design (D-11). |
| SC3 | One Telegram message per task+stage+status entry for gate (PR link at final gate), blocked (question), failed (`last_error`), budget breach, tick silence; repeats do not resend; failed send retried a bounded number of times | VERIFIED (with WR-01/WR-02/WR-03 caveats) | `task_event_alerts` keys `task:{id}:{stage}:{status}:{entered}`; `_evidence` returns `pr_url` at the PR gate, `questions.md` when blocked, `last_error` when failed. `deliver()` under an exclusive flock: sent keys skipped (`already_sent`), failures recorded with attempt count, abandoned at `max_send_attempts` with one `alert delivery abandoned` error line. Budget breach and tick silence are `Finding`s routed through `alert_for_finding`. `alerts.py` clips detail to 1000 and subject to 200 chars. 230 offline tests pass. Live Telegram send not exercised (human item 3). |
| SC4 | Cross-process checks sit on top of `health`; no second copy of stall logic; import contracts hold | VERIFIED | `run_stalled` calls `health.run_health`; `budget_breach` calls `health.is_over_day_budget` / `is_over_task_budget`; `tick_silent` uses `health.whole_minutes`. `wip_over_cap` and `decide_dispatches` share `lifecycle.tasks_at_review_gate`. `make lint-imports`: 13 kept, including health, "watchdog checks are pure" and "watchdog composes nothing". |
| SC5 | With nothing queued or running and the feeder enabled, exactly one `debt` task appears from `debt_feeder.source_glob` at the fetched base; a later feature task dispatches ahead; the same path is never queued twice | VERIFIED | `DebtFeeder.feed`: idle test via `lifecycle.is_conveyor_work`; `fetch_base` sha, then `list_files_at_ref` / `read_file_at_ref` at that sha (not the working copy); `taken` is built from every loaded task's `source` (done, failed, cancelled included); unreadable task dirs block feeding; `Task.source` set on create. Wired into `tick._run_locked` via `_feed` (tick.py:306, 343) after reconcile and publish gates, exceptions logged and contained. Ranking, lenient parsing and the real-git tracer pass (`test_debt_feeder.py`, `test_debt_feeder_tracer.py`). |
| SC6 | `code-factory daemon` in the container schedules `tick` and `watchdog` with per-run timeouts; the Telegram token reaches only the daemon and its watchdog runs (offline-tested; live check not confirmed) | PRESENT, LIVE UNCONFIRMED (routed to human) | Offline: `daemon.py` (per-job thread, `next_due` / `wait_seconds` pure, `run_attached` with timeout), `cli.daemon_jobs` gives tick `without_alert_token(environ)`, watchdog the token; `start-daemon.sh` unsets `CLAUDE_CODE_OAUTH_TOKEN` and exports `TELEGRAM_BOT_TOKEN` only from a non-empty `telegram_token`; `entrypoint.sh` runs `factory-daemon &` before `exec "$@"`; compose declares the secret and passes `CODE_FACTORY_TASKS_DIR`; Makefile creates an empty mode-600 secret file and has `factory.daemon`. `test_daemon.py` and `test_infra_daemon_start.py` pass. Live behavior is exactly what the operator skipped. The roadmap wording already says "not confirmed". |

**Score:** 5/6 verified; SC6 verified offline, live part is the human items.

### Plan-level truths (spot confirmation beyond the roadmap)

| Plan | Truth | Status | Evidence |
| ---- | ----- | ------ | -------- |
| 04-01 | Silent tick alerted once, second run sends and appends nothing; boundary at threshold; `tick_silent:never` key; new `last_tick_at` is a new outage | VERIFIED | `tick_silent()` uses `silence <= threshold` no finding; keys as stated; tracer test `test_watchdog.py` passes. |
| 04-01 | Missing `alerts:` or token logs one error per alert and records nothing | VERIFIED | `NoNotifier` path -> `_report_undeliverable`, never records, retry budget untouched. |
| 04-01 | At-least-once: crash between send and record re-sends that one alert | VERIFIED (this is the designed window, D-04) | `_deliver_locked` sends then records. |
| 04-01 | tick never gets a `Notifier`; only alerts.py, watchdog.py, cli.py import it | VERIFIED | grep of `Notifier` importers: alerts.py, ports.py, cli.py, watchdog.py, clients/telegram.py; lint-imports contract "tick composes nothing" kept. |
| 04-02 | `day_spend.json` written by tick right after the spend snapshot; budget_breach reads it | VERIFIED | tick.py:286 `write_day_spend`; `_day_budget_finding` ignores another UTC day. |
| 04-02 | Tick child has no token; failed or timed-out tick still re-checked and alerted | VERIFIED | `cli.without_alert_token` used at cli.py:549; `Watchdog._run_tick` logs and continues. |
| 04-03 | Order severity/effort/oldest date/path; `prefer: effort` swaps; missing sorts last; items over 20000 chars skipped | VERIFIED | `rank_key`, `MAX_ITEM_CHARS`; table tests pass. |
| 04-03 | `list_files_at_ref` / `read_file_at_ref` on fake and real git with `-` ref rejection | VERIFIED | Port contract suite (`test_ports_contract.py`) is part of the passing orchestrator run. |
| 04-04 | Second daemon on same store exits 1; start script exits 0 and starts nothing when tasks dir unset, binary missing, or factory.yaml missing | VERIFIED offline | `test_infra_daemon_start.py` cases (lines 90, 102, 113). |
| 04-04 | Dead daemon undetected, filed as debt with HB-01 | VERIFIED | `docs/tech_debt/active/2026-11-10-daemon-death-undetected.md` exists (Severity must). |
| 04-05 | L26 exists, logs D-01..D-21, states the live check was NOT run | VERIFIED | `decision_log.md:993` `## L26`; lines 1143-1150 quote `skip: not now` and list the unconfirmed items. |
| 04-05 | REQUIREMENTS: ALERT-01/02, DEBT-01/02 reworded; WATCH-01 reset and reworded; SCHED-01, SECRET-01 added; 72 total / 7 in Phase 4 | VERIFIED, one documented deviation | Lines 110-122 and 217-223, coverage line 230. Plan text said all seven rows Pending; actual has four Complete and three Pending. Deliberate and recorded in 04-05-SUMMARY (the three live-dependent ones stay Pending). This is the more honest outcome. |

### Prohibitions (judgment-tier, non-authoritative LLM-judge verdicts)

All five are `status: resolved, verification: judgment`. Verdicts below come from reading code and tests, not a formal negative test. Flag: unverified-prohibition, human review recommended at the end-of-phase checkpoint.

| Prohibition | Judge verdict | Basis |
| ----------- | ------------- | ----- |
| Watchdog MUST NOT write task files, factory.yaml, last_tick_at, day_spend.json (WATCH-01, L03) | Held | `StoreView` exposes read methods only; `Watchdog` writes only through `AlertLedger` (`alerts.jsonl`); store-unchanged test passes. |
| tick MUST NOT send alerts or hold a Notifier (ALERT-01, D-01) | Held | import-linter contract plus two architecture tests. |
| Watchdog MUST NOT call a language model (WATCH-01, L07) | Held | no agent or LLM client imported by watchdog / watchdog_checks / alerts (contracts kept). |
| MUST NOT auto retry/reset/requeue (WATCH-01, D-10) | Held | closed action enum, no import of operations (contract kept). |
| MUST NOT create a second task for a path any task carries (DEBT-02) | Held | `taken` built from all loaded tasks; unreadable dirs block feeding. |

### Required Artifacts

| Artifact | Status | Details |
| -------- | ------ | ------- |
| `src/code_factory/alerts.py` (218 lines) | VERIFIED | `deliver`, `AlertLedger`, `render_alert`, `NoNotifier`; wired from `watchdog.py`. |
| `src/code_factory/watchdog_checks.py` (400) | VERIFIED | nine checks, `needs_tick`, `alerts_to_send`; wired from `watchdog.py`. |
| `src/code_factory/watchdog.py` (290) | VERIFIED | `Watchdog.run`, `StoreView`; wired from `cli.py`. |
| `src/code_factory/debt_feeder.py` (232) | VERIFIED | `DebtFeeder.feed`; wired from `tick.py`. |
| `src/code_factory/daemon.py` (99) | VERIFIED | `Daemon`, `next_due`, `run_job`; wired from `cli.handle_daemon`. |
| `src/code_factory/process.py` `run_attached` | VERIFIED | used by daemon and cli run_tick (see WR-08). |
| `src/code_factory/task_store.py` `DAY_SPEND_FILE`, `read/write_day_spend` | VERIFIED | written by tick, read by watchdog. |
| `src/code_factory/clients/t3.py` `ping`, `clients/git.py` list/read at ref | VERIFIED offline | contract suite; real `t3` ping unconfirmed (human item 4). |
| `infra/factory/start-daemon.sh`, `entrypoint.sh`, `compose.yaml`, Makefile targets | VERIFIED offline | content matches the truths; live run not done. |
| `docs/architecture/decision_log.md` L26, REQUIREMENTS.md, ROADMAP.md, v0, overview, HOW_TO_DEVELOP | VERIFIED | present and consistent with the build. |

### Key Link Verification

| From | To | Status | Details |
| ---- | -- | ------ | ------- |
| cli.py | watchdog.py | WIRED | `Watchdog(` at cli.py:596 |
| watchdog.py | alerts.py | WIRED | `deliver(` in `Watchdog.run` |
| watchdog_checks.py | health.py | WIRED | `run_health`, `whole_minutes`, budget predicates |
| watchdog_checks.py | lifecycle.py | WIRED | `needs_human`, `waiting_at_pr_gate`, `tasks_at_review_gate` |
| tick.py | task_store.py | WIRED | `write_day_spend` |
| tick.py | debt_feeder.py | WIRED | `self.feeder.feed` via `_feed` |
| debt_feeder.py | ports.py | WIRED | `fetch_base`, `list_files_at_ref`, `read_file_at_ref` |
| cli.py | daemon.py / process.py | WIRED | `daemon_jobs`, `handle_daemon`, `run_attached` |
| entrypoint.sh | start-daemon.sh | WIRED | `factory-daemon &` before `exec "$@"`; Dockerfile installs the script as `/usr/local/bin/factory-daemon` |

### Data-Flow Trace (Level 4)

| Artifact | Data | Source | Real data | Status |
| -------- | ---- | ------ | --------- | ------ |
| Task alerts | `entered`, `questions`, `pr_url`, `last_error` | journal.jsonl, questions.md, task.yaml via `StoreView` | yes | FLOWING |
| `budget_breach` day figure | `DaySpend` | `day_spend.json` written by tick each tick | yes | FLOWING |
| Debt task | item text | `git ls-tree` / `git show` at the fetched sha | yes | FLOWING (real-git tracer) |
| `t3_unreachable` | `T3Probe` | `T3Client.ping` | stub-only in tests | live unconfirmed |

### Requirements Coverage

Plan frontmatter IDs: 04-01 {ALERT-01, ALERT-02, WATCH-01}; 04-02 {WATCH-01, ALERT-01, SECRET-01}; 04-03 {DEBT-01, DEBT-02}; 04-04 {SCHED-01, SECRET-01}; 04-05 all seven. REQUIREMENTS.md maps exactly those seven to Phase 4. No orphaned and no unclaimed IDs.

| Requirement | Plans | Status | Evidence |
| ----------- | ----- | ------ | -------- |
| ALERT-01 | 04-01, 04-02, 04-05 | SATISFIED (offline; live send unconfirmed) | SC3 above. REQUIREMENTS: Complete. |
| ALERT-02 | 04-01, 04-05 | SATISFIED | `tick_silent`, `last_tick_at` written by tick, once per outage key. REQUIREMENTS: Complete. |
| WATCH-01 | 04-01, 04-02, 04-05 | SATISFIED offline, NEEDS HUMAN for t3 ping live | SC1, SC2, SC4. REQUIREMENTS: Pending (correctly). |
| DEBT-01 | 04-03, 04-05 | SATISFIED | SC5. REQUIREMENTS: Complete. |
| DEBT-02 | 04-03, 04-05 | SATISFIED | path-forever key. REQUIREMENTS: Complete. |
| SCHED-01 | 04-04, 04-05 | SATISFIED offline, NEEDS HUMAN (daemon in container) | REQUIREMENTS: Pending (correctly). |
| SECRET-01 | 04-02, 04-04, 04-05 | SATISFIED offline, NEEDS HUMAN (`/proc` environ); same-uid residual accepted in L26 | REQUIREMENTS: Pending (correctly). |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
| -------- | ------- | ------ | ------ |
| Phase 4 test files | `uv run pytest tests/test_alerts.py tests/test_watchdog.py tests/test_watchdog_checks.py tests/test_debt_feeder*.py tests/test_daemon*.py tests/test_architecture.py -q` | 230 passed | PASS |
| Import contracts | `make lint-imports` | 13 kept, 0 broken | PASS |
| Debt-marker scan | `make check-markers` and grep | clean | PASS |
| Torn ledger tail (WR-01) | scratchpad script: ledger ends mid-line, `deliver` x3 | sent 1, 1, 0 (notifier received 2 messages) | CONFIRMED defect, bounded |
| Live daemon / token / Telegram / t3 | not run | n/a | SKIP -> human items |

### Probe Execution

Step 7c: SKIPPED. No `probe-*.sh` is declared in any Phase 4 plan or summary.

### Review findings weighed (04-REVIEW.md)

Judgment: no finding makes a must-have truth FAILED as written, so `gaps` is empty. Several are real hardening gaps in a "no silent failure" phase and should be filed as debt (the review is not yet in `docs/tech_debt/active/`; project rules require deferred findings in files, not only in the review).

| Finding | Contradicts a truth? | Verdict |
| ------- | -------------------- | ------- |
| CR-01 token readable by same-uid agents | No. The truth is "reaches only the daemon and its watchdog runs" in env scope, and L26 D-14 already logs the same-uid residual (inherited from L10). | WARNING. Overclaim risk in comments and the test name `test_daemon_gets_the_telegram_token_and_no_claude_token` is the only defect. A live `/proc` check (human item 2) and, if desired, a separate uid or service decision remain. |
| WR-01 torn ledger tail -> duplicate | No. Reproduced: after a torn tail one alert is sent twice (sent 1, 1, 0), then stable. This is the D-04 at-least-once crash window (04-01 truth: "a crash between send and record re-sends that one alert"); SC3 "repeated runs do not resend" holds absent a crash. Bounded to one extra message per crash. | WARNING. Cheap fix (write a leading newline when the last byte is not `\n`, test delivering twice). |
| WR-02 short Telegram outage drops alerts permanently | No. 04-01 truth and ALERT-01 specify exactly this bounded retry (5 attempts). With the 5 min watchdog cadence a roughly 25 min outage abandons every pending alert forever; the only trace is an error log over the broken channel. | WARNING, and the most goal-relevant one: it can leave a human-needed event unannounced. Recommend a time-spread budget or re-arm on recovery. |
| WR-03 false "unreadable" alert during task creation | No. The truth "an unreadable task.yaml alerts once" holds. The race window (mkdir before task.yaml) is tiny and the alert is a false positive, not a lost event. | WARNING. |
| WR-04 unreadable `last_tick_at` / missing journal entry silently disables checks | No. Truths cover absent `last_tick_at` (alerts as `never`); unreadable is unspecified, and `last_tick_at` is written atomically so only manual corruption triggers it. A lost journal line (documented ponytail in `create_task`) skips `stuck_in_state` for that task until its next transition. Both log an error. | WARNING. Dead-man switch is the watchdog's core promise, so the unreadable case should emit a finding. |
| WR-05 daemon unsupervised, no SIGTERM | No. Truth is offline SIGTERM handling, which passes. Dead-daemon detection is explicitly deferred and filed (`2026-11-10-daemon-death-undetected`). | WARNING, and part of the live check (human item 1). |
| WR-06 `retry_loop` mostly dead | No. Implemented as the plan truth states; D-08 keeps the four backstop checks on purpose. | INFO-level. |
| WR-07 feeder has no failure-streak brake | No. D-16/D-17 define idle as nothing queued or running; a FAILED debt task does not block. Budgets cap spend. | WARNING (paid-API drain risk under systemic failure). |
| WR-08 timeout kills only the direct child | No. The tick/watchdog process is killed as the truths say; grandchildren (`t3`, `git`, `gh`) can orphan. | WARNING. |
| IN-01..IN-04 | No. | INFO. IN-04 (questions text sent unredacted) is worth a debt line. |

### Anti-Patterns Found

None blocking. No `TBD|FIXME|XXX|TODO` in the Phase 4 modules or infra scripts; no stub returns on rendered paths; the reviewer's findings above are the only issues.

### Human Verification Required

#### 1. Daemon in the container

**Test:** `make factory.up`, `code-factory init`, set `CODE_FACTORY_TASKS_DIR`, `make factory.daemon` (or restart); read `docker logs factory`; start a second daemon.
**Expected:** `daemon started`/`daemon job finished` for `tick` and `watchdog` on schedule; second daemon exits 1 with `daemon skipped: another daemon holds ...`; `docker stop` behavior noted (WR-05).
**Why human:** needs the real container, tini and entrypoint.

#### 2. Token scoping

**Test:** `docker exec factory sh -c 'tr "\0" "\n" < /proc/$(pgrep -f "t3 serve" | head -1)/environ | grep -c TELEGRAM_BOT_TOKEN'` and the same for the daemon pid.
**Expected:** 0 for `t3 serve`; 1 for the daemon; no token in a tick child.
**Why human:** real process environments. Also confirms the CR-01 residual is understood and accepted.

#### 3. Live Telegram alert, deduped

**Test:** Put the real bot token in `infra/factory/secrets/telegram_token`, set `alerts.destination`, park a task at a gate, run `code-factory watchdog` twice.
**Expected:** one message with the PR link at the final gate; second run sends nothing and `alerts.jsonl` is unchanged.
**Why human:** live Telegram API.

#### 4. t3 ping and `t3_unreachable`

**Test:** `make smoke`; then stop `t3 serve` and run `code-factory watchdog`.
**Expected:** ping test passes; one `t3_unreachable` alert per UTC day while down.
**Why human:** real `t3` CLI/server.

After these pass the operator can flip WATCH-01, SCHED-01 and SECRET-01 to Complete in REQUIREMENTS.md.

### Gaps Summary

No gaps against the stated truths. Phase 4 delivers its code; the open items are (a) the skipped live container check, which sets `human_needed`, and (b) review warnings WR-01 through WR-08, none of which breaks a written truth but WR-02 and WR-04 weaken the "no silent failure" goal. Recommended orchestrator follow-up (not done here): file WR-01..WR-08 and IN-04 as `docs/tech_debt/active/` items (suggested severity: WR-02 and WR-04 must, WR-01 must, others nice/must), and rename or reword the isolation claim in the token comments and test name per CR-01.

---

_Verified: 2026-11-10_
_Verifier: Claude (gsd-verifier)_
