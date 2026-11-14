---
phase: quick-261114-002
verified: 2026-11-14T00:30:00Z
status: passed
score: 9/9 must-haves verified
covered_files:
  - ".planning/quick/261114-002-process-run-names-a-missing-working-dire/261114-002-PLAN.md"
  - ".planning/quick/261114-002-process-run-names-a-missing-working-dire/261114-002-SUMMARY.md"
  - "src/code_factory/process.py"
  - "tests/test_github_client.py"
  - "tests/test_process.py"
covered_digest: "v4:sha256:f12e1fc4fbb5aef76f0ddcce7359f7be9031882ea2c9ce773907cae869a3ccfe"
behavior_unverified: 0
---

# Quick 261114-002 (T-0032): process.run names a missing working directory — Verification Report

**Goal:** `process.run` raises `ProcessStartError` naming a missing working directory instead of blaming the program.
**Status:** passed
**Re-verification:** No

## Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Spec check 1: missing cwd prints `cannot start git: working directory not found: /nonexistent-cf-checkout`, grep exit 0 | VERIFIED | Ran spec command; output matches exactly; `PIPESTATUS` of grep = 0 |
| 2 | Spec check 2: existing cwd (/tmp) prints `0` | VERIFIED | Ran spec command; printed `0` |
| 3 | Spec check 3: missing binary message unchanged | VERIFIED | Printed `cannot start nonexistent-cf-binary: No such file or directory` |
| 4 | Spec check 4: debt item in resolved/, absent from active/, `grep -c '^Status: resolved'` prints 1 | VERIFIED | Ran spec command; printed `1`, exit 0 |
| 5 | Spec check 5: `make verify` exit 0 with `passed` and no `failed` | VERIFIED (scoped) | Full `make verify` not rerun per instruction (executor reported 2442 passed, exit 0). Independently run: pytest of test_process.py + test_github_client.py = 83 passed; mypy clean (120 files); ruff check clean; ruff format --check clean (412 files). |
| 6 | Guard raises before `Popen`, logs one WARNING `process failed to start` with `command=<program>`; file-as-cwd gets same error | VERIFIED | `process.py` lines 53-55 sit directly after `program = ...` and before `started`/`Popen`; tests `test_run_missing_cwd_names_the_directory`, `test_run_cwd_that_is_a_file_names_the_directory`, `test_run_missing_cwd_logs_start_failure` assert reason, str, level, command and exactly one record; all pass |
| 7 | GitHubClient with removed checkout raises CodeHostError containing `working directory not found`; no caller change | VERIFIED | `test_pr_state_names_a_missing_checkout` passes; commit diff touches no file under `src/code_factory/clients/` |
| 8 | `run_attached`, `spawn_detached`, existing except-OSError branch unchanged | VERIFIED | Commit diff of `process.py` is +3/-0, a single hunk inside `run` |
| 9 | One commit `fix(process): name a missing working directory in ProcessStartError` with exactly the six paths; nothing under `.code-factory/T-0032` or `.planning` committed | VERIFIED | `git show --name-only HEAD` lists INDEX.md, active/ (rename old side), resolved/ (new side), process.py, test_github_client.py, test_process.py; `.code-factory/T-0032/` and `.planning/quick/...` are untracked (`??`); trailer line present |

**Score:** 9/9 truths verified, 0 behavior-unverified.

## Required Artifacts

| Artifact | Status | Details |
|----------|--------|---------|
| `src/code_factory/process.py` | VERIFIED | Contains `if cwd is not None and not cwd.is_dir():`, then logger.warning, then `raise ProcessStartError(program, f"working directory not found: {cwd}")` |
| `tests/test_process.py` | VERIFIED | Three new tests after the missing-binary test; purely additive (+37/-0) |
| `tests/test_github_client.py` | VERIFIED | `test_pr_state_names_a_missing_checkout` added (+7/-0), uses a non-existent `tmp_path / "removed"` |
| `docs/tech_debt/resolved/2026-11-09-process-start-error-blames-program.md` | VERIFIED | `Status: resolved` plus `Resolved in:` line; only those lines differ from the original |
| `docs/tech_debt/INDEX.md` | VERIFIED | Active row removed; row is first under `## Resolved`; one row total for the item (1 insertion, 1 deletion) |

## Key Links

| From | To | Status | Details |
|------|----|--------|---------|
| `run` guard | `ProcessStartError` before Popen | WIRED | Guard precedes `subprocess.Popen` in `run` |
| `clients/github.py` | `process.run` | WIRED | Unchanged; wraps ProcessError via `str(error)`, proven by caller-level test |
| INDEX.md | resolved debt file | WIRED | Link target exists |

## Data-Flow Trace (Level 4)

Not applicable: no rendered dynamic data. The exception text flows from `cwd` to `ProcessStartError.reason` to `CodeHostError`, which is asserted by tests.

## Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Missing cwd named | spec check 1 | exact expected line | PASS |
| Existing cwd runs | spec check 2 | `0` | PASS |
| Missing binary message | spec check 3 | unchanged | PASS |
| Targeted tests | `uv run pytest tests/test_process.py tests/test_github_client.py -q` | 83 passed | PASS |
| Types | `uv run mypy` | Success: no issues found in 120 source files | PASS |
| Lint | `uv run ruff check` | All checks passed | PASS |
| Format | `uv run ruff format --check` | 412 files already formatted | PASS |

## Probe Execution

No probes declared. SKIPPED.

## Requirements Coverage

| Requirement | Status | Evidence |
|-------------|--------|----------|
| T-0032 | SATISFIED | Spec Goal, tests, and debt bookkeeping all present in commit 196ef17 |

## Anti-Patterns Found

None. No TBD/FIXME/XXX/TODO markers added by the commit; no stubs.

## Notes (non-blocking)

- The `cwd` log extra is dropped by the JSON formatter because `LOG_FIELDS` has no `cwd` key. The plan accepted this explicitly and the directory still reaches the operator through the exception text.
- `.code-factory/` already tracks older tasks' files (T-0006, T-0007, ...), but no T-0032 file is tracked, matching the plan.
- Full `make verify` was not rerun by the verifier, by instruction. Its result (exit 0, 2442 passed) rests on the executor's report. The components that cover the changed code were rerun independently and are green.

## Human Verification Required

None.

## Gaps Summary

No gaps. The phase goal is achieved in the codebase.

---

_Verified: 2026-11-14T00:30:00Z_
_Verifier: Claude (gsd-verifier)_
