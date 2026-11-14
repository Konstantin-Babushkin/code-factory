---
phase: 261113-3g7-host-auto-update-of-the-pinned-runner
verified: 2026-11-13T02:45:00Z
status: passed
score: 3/3 must-haves verified
behavior_unverified: 0
gaps: []
---

# T-0019 (quick 261113-3g7) Verification Report

**Goal:** host timer runs `make factory.update` every 5 minutes; rebuild and restart the
pinned runner only when `origin/main` has runner changes and the conveyor is quiet; roll
back on failed build or unhealthy start; watchdog `runner_stale` alerts once per episode
over 120 min. Decision L31.

**Status:** passed (no blockers; 3 non-blocking observations below)

## Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | `make factory.update` runs `infra/factory/update.sh`; skips, swaps, rolls back per spec | VERIFIED | `make -n factory.update` prints `infra/factory/update.sh`; script is mode 755, `sh -n` clean; step order, skip table and rollback match spec (read in full, update.sh:58-151). `tests/test_infra_update.py` all pass (12 tests incl. all 9 required names). |
| 2 | `status --json` carries `runner_sha` and `last_tick_at` | VERIFIED | `cli.py:282-285`, `operations.py:454-481`; rendered real `status_as_json` output and ran the script's `json_value` sed over it: sha, ISO tick and `null` all parse; top-level only. `test_status_json_*` pass. |
| 3 | `runner_stale` alerts once per stale episode over 120 min | VERIFIED | `watchdog_checks.py:322-338`: `<= limit` gives no finding (exactly 120 min none), key `runner_stale:<running>:<oldest>`, source `git log origin/<base_ref>`; threshold 120 and `alert` in `models.py:280-296`; `action_of` and `run_checks` updated. Ledger-dedupe and no-network tests pass. |

Score: 3/3.

## Spec acceptance checks run

| Check | Result |
|-------|--------|
| `pytest` test_infra_update, test_watchdog_checks, test_watchdog, test_git_client, test_cli, test_models | 469 passed |
| `make -n factory.update` | prints `infra/factory/update.sh` |
| `sh -n infra/factory/update.sh`, mode | OK, `-rwxr-xr-x` |
| grep `git (checkout\|reset\|pull\|merge\|stash\|clean)` in update.sh | no match |
| grep `30min`, `*/30`, `every 30` in factory-container.md | no match |
| decision_log.md has `every 5 minutes` and `30 -> 5 min`, each unbroken on one line | lines 1648, 1678 |
| flock lock check from repo root (lock held, docker not on PATH) | `lock: skip: another update is running`, exit 0, no other command ran |
| Real `status --json` shape parsed by script's `json_value` | runner_sha / last_tick_at correct for sha+tick and for null+null |

`make verify` and the full suite were not run (orchestrator owns them).

## Script review against the spec (focus areas)

- **Step order / skip table:** lock, fetch, pin, decide (image-current, infra wins over runner, no-runner), stop (`already stopped` skip), quiet loop, tag, build, up, baseline, start, health. All required substrings present (update.sh:60, 80, 88, 92, 100, 112, 144, 42-54, 65/74/84). Decide happens before `stop`, so no skip touches the conveyor.
- **Conveyor never left stopped:** `stopped_by_us=1` plus `trap on_exit EXIT` and `trap 'exit 1' INT TERM` are set right after `stop`; every later exit path (set -e failures, signals, quiet timeout, rollback) goes through `start_conveyor`, which clears the flag, so start runs exactly once. The "stopped by hand" path exits before the flag is set, so operator intent wins.
- **Health parsing:** `json_value` regex (update.sh:23) handles quoted, unquoted `null`, trailing comma and no-comma values at exactly two-space indent; verified against real output. `null` and baseline-equal ticks are rejected (update.sh:143).
- **runner_stale key/threshold:** correct (see truth 3). `--reverse` makes `commits[0]` the oldest, matching the key and age.

## Observations (non-blocking, no gap raised)

1. **WARNING-low, quiet loop fails open.** `update.sh:110` `cf status --json | grep -q '"status": "running"'`: if `docker exec ... status` itself fails, grep sees nothing and the loop treats the conveyor as quiet, so the swap could proceed with a task running. Spec step 6 words it as "until the output has no running", so this is spec-literal; stop just succeeded via the same `docker exec`, so the window is small. Reconcile (L24) covers the cost.
2. **WARNING-low, start failure is not retried.** `start_conveyor` (update.sh:26-33) clears `stopped_by_us` even when `cf start` fails (for example the container is down after a failed `up` rollback). The conveyor then stays stopped, with an `error: code-factory start failed` log line only. Matches the spec ("start once", "failing rollback step is logged, exit 1"); the operator sees it in the log.
3. **INFO, duplicated constant.** `clients/git.py:35` redefines `SHA_PATTERN` instead of reusing `build_info.SHA_PATTERN` (plan step 2 said reuse). Harmless; same regex.
4. **INFO, retry cadence.** With no backoff (spec non-goal), a persistently failing sha causes a stop/build/rollback cycle on each later timer run.

## Requirements / anti-patterns

No debt markers (TBD/FIXME/XXX) in changed files; no stubs; docs (guide, decision log L31 amendment and implementation notes, L28 D-02 "Superseded by L31", design v0 watchdog line, dogfood guide) present and consistent with the code. No tech-debt item was needed for the observations above.

## Human verification

None required. A real docker/timer run is an explicit non-goal (no test against a real daemon).

_Verified: 2026-11-13_
_Verifier: Claude (gsd-verifier)_
