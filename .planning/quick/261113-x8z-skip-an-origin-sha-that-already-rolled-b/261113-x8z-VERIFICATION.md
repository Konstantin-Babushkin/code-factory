---
phase: quick-261113-x8z
verified: 2026-11-14T00:06:50Z
status: passed
score: 5/5 must-haves verified
covered_files:
  - ".planning/quick/261113-x8z-skip-an-origin-sha-that-already-rolled-b/261113-x8z-PLAN.md"
  - "docs/architecture/decision_log.md"
  - "docs/guides/factory-container.md"
  - "docs/tech_debt/resolved/2026-11-13-update-retries-a-failing-sha-every-run.md"
  - "infra/factory/update.sh"
  - "tests/test_infra_update.py"
covered_digest: "v4:sha256:7ac470a3a9d0f79947913aa02f2d146d2430e1efd1862232cfa695e3827381f2"
behavior_unverified: 0
overrides_applied: 0
---

# Quick 261113-x8z (T-0031): skip an origin sha that already rolled back — Verification Report

**Goal:** `infra/factory/update.sh` records an origin/main sha that rolled back in `<git common dir>/factory-update.failed`; later runs with the same sha log `skip: <sha> failed before` and exit 0 before `code-factory drain`; another sha updates normally; a healthy update removes the file; a failed marker write still rolls back.
**Verified:** 2026-11-14T00:06:50Z
**Status:** passed
**Re-verification:** No — initial verification
**Implementation:** commit 30a7ab6

## Goal Achievement

### Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Rollback writes origin/main sha to `<git common dir>/factory-update.failed`, logs `rollback: recorded <sha> as failed` | VERIFIED | `update.sh:48-52` first action in `rollback()` after the cause line, before retag; `failed_marker` = `$state_dir/factory-update.failed` (`:68-69`). Tests `test_update_records_failed_sha_on_rollback[build|health]` pass; ad-hoc `up failed` path also records (scratch test). Exit stays 1 (`:65`). |
| 2 | Same sha as marker's first line -> `skip: <sha> failed before`, exit 0 before drain/tag/make | VERIFIED | `update.sh:95-98` after `image is current` (`:91-94`), before `git diff` (`:99`). `test_update_skips_sha_that_failed_before` passes (asserts full `delete <marker> to retry` text, `assert_untouched`, log format). Ad-hoc check: no `git diff` call on skip. |
| 3 | Marker holding another sha does not block; healthy update removes marker | VERIFIED | Comparison is `= "$new"` on `head -n 1`. `rm -f "$failed_marker"` at `:160` immediately before `log done`. `test_update_retries_once_origin_moves` passes (build ran, done line, marker gone). |
| 4 | Quiet timeout, drained-by-hand, lock held, fetch/pin errors never write marker | VERIFIED | Single write site (`:48`, inside `rollback()`); `rollback` callers are only build fail (`:142`), up fail (`:147`), health timeout (`:165`). INT/TERM trap is `exit 1` -> `on_exit` undrains only. Ad-hoc scratch tests for quiet timeout, drained by hand, fetch error, lock held all pass with no marker. |
| 5 | Guide no longer says next run retries same sha; L31 amendment; debt item resolved | VERIFIED | `grep -c 'next run retries the same sha'` guide = 0; `factory-update.failed` in guide = 2 incl. the `rm "$(git rev-parse --git-common-dir)/factory-update.failed"` command; skip bullet lists "a sha that failed before". L31 section contains dated 2026-11-13 amendment with `failed before` (count 1). Debt item git-mv'd to `resolved/`, `Status: resolved`, active path absent. |
| + | Failed marker write still rolls back (goal clause / plan test) | VERIFIED | `if printf ... > "$failed_marker"` — redirect failure in `if` condition does not trip `set -e` under dash (`/bin/sh` -> dash). `test_update_still_rolls_back_when_the_marker_cannot_be_written` passes: `rollback: error: cannot record failed sha`, retag/up/undrain ran, rc 1. |

**Score:** 5/5 truths verified (0 present, behavior-unverified)

### Required Artifacts

| Artifact | Status | Details |
|----------|--------|---------|
| `infra/factory/update.sh` | VERIFIED | +14 lines, record/skip/clear wired; `sh -n` rc 0 |
| `tests/test_infra_update.py` | VERIFIED | 5 new tests, existing 14 unchanged; 19 passed |
| `docs/guides/factory-container.md` | VERIFIED | rollback + skip bullets updated |
| `docs/architecture/decision_log.md` | VERIFIED | L31 amendment paragraph |
| `docs/tech_debt/resolved/2026-11-13-update-retries-a-failing-sha-every-run.md` | VERIFIED | moved, resolved |

### Key Link Verification

| From | To | Via | Status | Details |
|------|----|-----|--------|---------|
| `failed_marker` | lock dir | same `--git-common-dir` | WIRED | `state_dir` computed once (`:68`), used for both `.failed` (`:69`) and `.lock` (`:70`) |
| tests marker path | fake git common dir | `host.root/gitdir/factory-update.failed` | WIRED | `FAKE_GIT` answers `rev-parse --path-format=absolute` with `$FAKE_DIR/gitdir`; `failed_marker(host)` uses same path |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Full infra test file | `uv run pytest -q tests/test_infra_update.py` | `19 passed` | PASS |
| Spec acceptance filter | `uv run pytest -q tests/test_infra_update.py -k "records_failed_sha or skips_sha_that_failed_before or retries_once_origin_moves"` | `4 passed, 15 deselected` | PASS |
| Marker unwritable | `-k still_rolls_back_when_the_marker` | `1 passed` | PASS |
| Syntax | `sh -n infra/factory/update.sh` | rc 0 | PASS |
| Negative paths + up-failed + skip-before-diff | scratchpad `test_neg.py` reusing the `host` fixture (not committed) | `6 passed` | PASS |
| Spec acceptance checks 3-6 | grep/sed/test commands from spec | `1 1`, `0 2`, `1`, `1` | PASS |
| `make verify` | not re-run (orchestrator reported 2603 passed, rc=0) | — | SKIP (per instruction) |

### Probe Execution

Not applicable — no probes declared.

### Requirements Coverage

Spec `.code-factory/T-0031/spec.md` Behavior, Tests, Docs sections: all satisfied (see truths). Non-goals respected: no timer/quiet/health/lock change, no Python runner change, no Telegram.

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|------|------|---------|----------|--------|
| — | — | No TBD/FIXME/XXX/TODO/HACK in added lines | — | — |
| debt item | `Resolved in:` | names commit subject, not sha (spec said "add the fix commit sha") | Info | Plan-approved deviation (plan gate 2026-11-13: a commit cannot contain its own sha) |
| `update.sh` | 160 | `rm -f` on a marker path that is a directory would fail under `set -e` and exit before `log done` | Info | Only reachable if someone makes the marker a directory by hand; outside spec |

### Human Verification Required

None.

### Gaps Summary

No gaps. All must-haves and the spec's behavior contract are present in code, wired, and exercised by passing tests (plus ad-hoc negative-path checks).

---

_Verified: 2026-11-14T00:06:50Z_
_Verifier: Claude (gsd-verifier)_
