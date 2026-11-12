---
phase: quick-261112-79y
verified: 2026-11-12T13:05:00Z
status: human_needed
score: 16/16 must-haves verified
covered_files:
  - ".planning/quick/261112-79y-t-0009-task-threads-carry-live-status-in/261112-79y-PLAN.md"
  - ".planning/quick/261112-79y-t-0009-task-threads-carry-live-status-in/261112-79y-SUMMARY.md"
  - "src/code_factory/cli.py"
  - "src/code_factory/clients/t3.py"
  - "src/code_factory/models.py"
  - "src/code_factory/operations.py"
  - "src/code_factory/ports.py"
  - "src/code_factory/stages/agent.py"
  - "src/code_factory/task_store.py"
  - "src/code_factory/thread_status.py"
  - "src/code_factory/tick.py"
  - "src/code_factory/watchdog.py"
  - "src/code_factory/watchdog_checks.py"
  - "tests/test_t3_mcp.py"
  - "tests/test_thread_status.py"
  - "tests/test_tick_thread_status.py"
covered_digest: "v4:sha256:fc91037b516a4b99cb3a31ddc9c7b604406ebd272afd5594b825373cbfed8908"
behavior_unverified: 0
overrides_applied: 0
human_verification:
  - test: "In the factory container with a live `t3 serve` (0.1.9), delete nothing, queue a small task and let `code-factory tick` carry it through one agentless stage (run_checks) and into the next stage; then cancel or merge it."
    expected: "First tick that needs MCP creates {tasks_dir}/t3_mcp_token.json with mode 0600 and a non-null session_id; the main thread title in the T3 sidebar changes to `NNNN run_checks · <title>`, then `NNNN <next stage> · <title>`; the thread is settled after run_checks passes; on cancel/merge it is renamed `NNNN cancelled|done · <title>` and archived; thread_outbox/ is empty afterwards; verifier/acceptance session threads keep their start titles."
    why_human: "All MCP/OAuth behaviour is tested against an HTTP stub replaying recorded payloads; no smoke test (tests/test_smoke_t3.py) drives rename/organize or the mint against the live server, and the visible T3 sidebar state cannot be checked by grep."
---

# Quick Task 261112-79y: T-0009 task threads carry live status in T3 — Verification Report

**Goal:** On every transition the runner renames the task thread (`NNNN <stage> · <title>`, `✗` on a failed stage), settles / marks unread / archives it via T3's MCP endpoint with a self-minted OAuth token, through a per-task outbox drained by the tick; watchdog alerts once per failed token mint (L29).
**Verified:** 2026-11-12T13:05:00Z
**Status:** human_needed (all automated must-haves verified; one live-server check remains)
**Re-verification:** No — initial verification

## Goal Achievement

### Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | AC1 test_thread_status passes | VERIFIED | Ran: `20 passed in 0.29s` -> grep count 1 |
| 2 | AC2 MCP client + contract tests pass | VERIFIED | Ran: `59 passed in 16.29s` |
| 3 | AC3 `-k mcp_failure` tests pass, failure doesn't fail tick / write task.yaml | VERIFIED | Ran: `5 passed, 15 deselected`; `failing_flush` asserts `report.errors == []` and task-file bytes (task.yaml + journal) equal a healthy run's |
| 4 | AC4 `test_find_thread_matches_task_number_title` | VERIFIED | Ran: `1 passed, 2396 deselected`; test asserts only the numbered thread is shown |
| 5 | AC5 title one-liner | VERIFIED | Printed `0003 run_checks · client error branch tests` / `0003 run_checks ✗ · client error branch tests` / `99` |
| 6 | AC6 no "thread not archived" | VERIFIED | `exit=1`, no matches; removed from `_clean_up` in tick.py |
| 7 | AC7 no new dependency | VERIFIED | `['pydantic>=2.14.3', 'pyyaml>=6.0.3']` |
| 8 | AC8 >= 6 recorded fixture rows | VERIFIED | `24` |
| 9 | AC9 `make verify` green | VERIFIED | Ran once on HEAD da55170: ruff `All checks passed!`, format `381 files already formatted`, mypy `no issues found in 120 source files`, all import contracts KEPT, `2391 passed, 6 deselected in 303.13s`, `exit=0` |
| 10 | Every transition (tick + operator) queues one entry for the main thread; next tick renames then settles/mark_unread/archives/leaves per spec §2; session threads untouched | VERIFIED | `Tick._commit` -> `_queue_thread_update` right after `save_transition`; `Operations._steer` same; `thread_outbox_entry` uses `after.thread_id or before.thread_id` (main thread; session ids live in `run.session`); `_organize` matches spec table rows 1-4 (`is_conveyor_work` == status in queued/running); tests: passed->settle, gate->mark_unread, failed->`✗` no organize, merged->done+archive, operator cancel->archive next tick, no-thread->nothing |
| 11 | Failed rename/settle/mark_unread/archive/mint never fails tick, no task.yaml/journal write, logs `thread status update failed` with task_id, thread_id, action, reason | VERIFIED | `_thread_call` catches `AgentIDEError, OSError`; `_flush_thread_update` catches all but `AssertionError`; `failure_record` asserts the four fields; 5 `test_mcp_failure_*` pass |
| 12 | Failed archive stays in outbox, retried every tick; success/ThreadNotFound drops; dropped after 10 with `thread archive abandoned`; crash replay | VERIFIED | `_keep_or_abandon_archive` (`THREAD_ARCHIVE_MAX_ATTEMPTS = 10`); tests `..._retried_on_the_next_tick...`, `..._dropped_after_ten_attempts` (asserts 10 calls + log), `..._already_gone_drops...`, `..._left_in_the_outbox_by_a_crash...`, `..._flushed_when_stop_appears...` all pass |
| 13 | Token file 0600, reuse until `expires_at - 3d`, re-mint in window or on 401 (one retry), old session revoked, mint retried at most hourly, token never in errors/logs | VERIFIED | `_save_stored` opens with `0o600` + chmod; `REMINT_BEFORE = 3d`, `MINT_RETRY_EVERY = 1h`; `_call_tool` one retry after `_TokenRejected`; tests for mode, window remint + revoke, hourly backoff, 401 retry, second 401, secret absence pass. Note: on 401 the old session is not revoked (token file dropped) — matches approved plan.md step 4 ("drop the stored token, mint once, retry once"); a 401'd token is already refused by T3 |
| 14 | Watchdog `t3_token` (default on) yields one Finding per episode keyed `t3_token:<iso>`, none without failure | VERIFIED | `watchdog_checks.t3_token`, `WatchdogChecks.t3_token: AlertCheck = Field(default_factory=AlertCheck)`, wired into `run_checks` and `action_of`; `Watchdog._metadata_failure()` fills the snapshot; check + watchdog tests (once per episode, new episode re-alerts, none without failure, unreadable file) pass |
| 15 | Titles start with task number; 3-pass `find_thread` keeping `ThreadLookupUncertain` | VERIFIED | `ThreadSpec.task_id`, `thread_spec`/`session_title` in stages/agent.py; `_thread_on_branch`: numbered + `show().branch`, legacy branch-first, remaining via show, raises `ThreadLookupUncertain`; tests incl. same-number session thread skipped |
| 16 | Conventional commits, one per step, `Quick task: 261112-79y`, nothing under .code-factory/ or .planning/ | VERIFIED | 9 commits in `3f6bdfe..HEAD` (8 steps + orchestrator fix da55170), all Conventional, 9/9 carry the trailer line, 0 paths under .code-factory/ or .planning/ |

**Score:** 16/16 plan must-have truths verified (rows 1-9 are the acceptance checks, row 16 the commit shape), 0 present-but-behavior-unverified.

### Post-executor fix da55170 (pending SETTLE replaced in the same tick)

- Code: `Tick._queue_thread_update` calls `_send_replaced_organize(entry)` before `queue_thread_update`; when the new entry has no organize and the pending one is SETTLE/MARK_UNREAD, the pending one is sent synchronously (guarded by `_flush_thread_update`, so it cannot fail the tick). The Dispatch commit happens in `_dispatch` before `_start`, so the settle reaches T3 before the next stage's message. A pending ARCHIVE is not sent early (sticky in `queue_thread_update`; test `test_an_archive_is_not_sent_early_when_a_plain_rename_follows`).
- RED proof (run by verifier): with `src/code_factory/tick.py` from 3e77326 on `PYTHONPATH` (scratch copy, repo untouched), `test_a_settle_is_sent_before_the_next_stage_dispatched_in_the_same_tick_replaces_it` FAILED (`organized == []`). On HEAD it passes (`tests/test_tick_thread_status.py`: `20 passed`).
- Debt file moved to `docs/tech_debt/resolved/` with INDEX row moved.

### Required Artifacts

`gsd-tools verify.artifacts`: 14/14 passed (exit 0). All are substantive and wired (see key links).

### Key Link Verification

`verify.key-links` could not evaluate (exit 1: `from` fields are symbols, not paths). Checked manually:

| From | To | Status | Evidence |
|------|----|--------|----------|
| Tick._commit | TaskStore.queue_thread_update | WIRED | tick.py `_commit` -> `_queue_thread_update` -> `store.queue_thread_update(entry)` after `save_transition` |
| Operations._steer | TaskStore.queue_thread_update | WIRED | operations.py `_queue_thread_update(old, new, event, stage)` after `save_transition` |
| Tick._run_locked | ide.rename_thread / organize_thread | WIRED | `_run_locked` = `_reconcile_and_dispatch` then `_flush_thread_updates()`; STOP mid-tick returns inside `_reconcile_and_dispatch`, so flush still runs |
| T3Client.rename/organize | POST /mcp | WIRED | `_call_tool` -> `_send_tool_call` -> `_post_mcp(MCP_PATH, Bearer _token())` |
| Watchdog._snapshot | watchdog_checks.t3_token | WIRED | `metadata_failure=self._metadata_failure()` |
| cli collaborators | token file | WIRED | `T3Client.from_environ(environ, token_file=tasks_dir / T3_TOKEN_FILE)` in both tick and watchdog collaborators |
| stages/agent.py | models title helpers | WIRED | imports `session_title, thread_title` from `code_factory.models`; import-linter contracts KEPT |

### Data-Flow Trace

Outbox entry built from real transition (`thread_outbox_entry(before, after, event, stage)`) -> JSON file -> `thread_updates()` -> MCP call. Token state -> `metadata_failure()` -> `WatchdogSnapshot` -> Finding. FLOWING.

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| AC1-AC8 | see truths table | as quoted | PASS |
| Settle fix regression | pre-fix tick.py on PYTHONPATH, `-k settle_is_sent_before` | 1 failed (RED) | PASS (proves test) |
| Full gate | `make verify` | `2391 passed, 6 deselected`, `exit=0` | PASS |

### Probe Execution

None declared. Step 7c: not applicable.

### Requirements Coverage

| Requirement | Status | Evidence |
|-------------|--------|----------|
| T-0009 (spec §1-§7) | SATISFIED (automated) | Truths 1-16; spec t3_archive_pending.json replaced by the per-task outbox per approved Planner choice |

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|------|------|---------|----------|--------|
| src/code_factory/clients/t3.py, ports.py | - | `pass` bodies | Info | Exception class bodies (`_TokenRejected`, `ThreadMetadataUnavailable`), not stubs |
| docs/architecture/decision_log.md | ~1594 | L29 "Implementation (T-0009)" says the outbox is drained "at the end of `_run_locked`" | Info | da55170 also sends a pending settle/mark_unread synchronously from `_commit`; the paragraph doesn't mention it (doc drift, not behaviour) |

No TBD/FIXME/XXX/TODO in changed src/tests lines.

### Human Verification Required

### 1. Live T3 end-to-end

**Test:** In the factory container with live `t3 serve` 0.1.9, run a small task through one agentless stage (run_checks) into the next stage, then cancel or merge it.
**Expected:** `t3_mcp_token.json` created mode 0600 with a non-null `session_id`; main thread renamed `NNNN run_checks · <title>`, settled after pass, renamed for the next stage, finally `NNNN done|cancelled · <title>` and archived; `thread_outbox/` empty; session threads keep start titles.
**Why human:** MCP/OAuth is only tested against a stub replaying recorded payloads; no smoke test drives it against the live server; the sidebar state is visual.

### Gaps Summary

No gaps. All plan must-haves and the roadmap-equivalent task goal are met in code with passing behavioural tests; the post-executor settle fix is real and its regression test fails without it. Debt filed by the executor (session threads never archived, old token session possibly unrevoked when session id unknown, flaky kill-group test) is labelled and indexed. Status is human_needed only for the live T3 check.

---

_Verified: 2026-11-12T13:05:00Z_
_Verifier: Claude (gsd-verifier)_
