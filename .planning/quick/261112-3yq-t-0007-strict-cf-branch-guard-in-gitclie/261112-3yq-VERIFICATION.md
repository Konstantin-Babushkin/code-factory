---
phase: quick-261112-3yq
verified: 2026-11-12T03:30:00Z
status: passed
score: 7/7 must-haves verified
covered_files:
  - .planning/quick/261112-3yq-t-0007-strict-cf-branch-guard-in-gitclie/261112-3yq-PLAN.md
  - .planning/quick/261112-3yq-t-0007-strict-cf-branch-guard-in-gitclie/261112-3yq-SUMMARY.md
  - src/code_factory/clients/git.py
  - tests/test_git_client.py
covered_digest: "v4:sha256:e859af7d9c97a99151667d73e37cd6e1a0118f75f916f112fdaab0d91f3398ec"
behavior_unverified: 0
---

# Quick 261112-3yq (T-0007) Verification Report

**Goal:** GitClient.push and clean_up refuse any non-plain cf/ branch before running git ("invalid branch"); push uses explicit refs/heads/<b>:refs/heads/<b>; `_ref` unchanged for other callers; tests; debt item resolved.
**Status:** passed
**Re-verification:** No

## Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | push and clean_up raise "invalid branch" for non-plain cf/ values before any git process | VERIFIED | `_branch()` is the first statement of both (git.py diff). c1 prints `ALL REJECTED`. It uses a nonexistent git binary, so a rejection proves no process was started. 23 bad values are covered, including `+cf/a`, `-x`, empty and `cf/a.lock`. |
| 2 | Factory branch names pass the guard | VERIFIED | c2 prints `ALL ACCEPTED`. The only error seen is "cannot start git", so the guard did not block. |
| 3 | push sends `refs/heads/<b>:refs/heads/<b>` with `--force-with-lease`, and create, force-update and lost-lease still work | VERIFIED | The diff shows the refspec in the push argv. c3 prints `REFSPEC OK`. All 97 tests in the file pass, including the existing push and lease tests. |
| 4 | `clean_up(checkout, <unregistered>, 'main')` raises "invalid branch" and main survives | VERIFIED | c4 prints `MAIN KEPT`. `test_clean_up_of_main_through_an_unregistered_path_keeps_main` passes. |
| 5 | `_ref` and its five callers are unchanged | VERIFIED | `self._ref(` count is 5, and the `def _ref` body is unchanged (empty or leading `-` check, "invalid ref"). The `"--delete", branch` form is kept (count 1). Tests: `match="invalid ref"` is 5 and `match="invalid branch"` is 5. |
| 6 | Debt item resolved | VERIFIED | `grep -c "^Status: resolved"` prints 1 and the active file is gone (`MOVED`). `Resolved in:` is present. The INDEX row is the first row under `## Resolved`, and no `active/` link remains. |
| 7 | One commit with the approved subject and nothing under .code-factory/ or .planning/ | VERIFIED | bb6bc75 is the only commit touching src, tests or docs since f9cb4e6. It lists M INDEX.md, R (active to resolved), M git.py and M test_git_client.py. The quick-id grep finds it. No upstream is configured. |

**Score:** 7/7. Behavior-dependent truths (1 to 4) are backed by executed tests and the c1-c4 scripts, not by presence alone.

## Artifacts

| Artifact | Status | Details |
|----------|--------|---------|
| `src/code_factory/clients/git.py` | VERIFIED | `BRANCH_PATTERN`, a pure `_branch` that checks the regex, `..` and the `.`/`.lock` suffix, and a wired push and clean_up. |
| `tests/test_git_client.py` | VERIFIED | `INVALID_BRANCHES` has 9 entries and is used by the parametrized push and clean_up tests. The refspec and unregistered-main tests are present. |
| `docs/tech_debt/resolved/2026-11-09-git-ref-guard-allows-refspecs.md` | VERIFIED | `Status: resolved`, with a `Resolved in:` line. |
| `docs/tech_debt/INDEX.md` | VERIFIED | The row is under Resolved. |

## Key Links

| From | To | Status |
|------|----|--------|
| push | `_branch(branch, "push")` as first statement | WIRED |
| clean_up | `_branch(branch, "clean up")` as first statement | WIRED |
| push argv | the `refs/heads/{branch}:refs/heads/{branch}` refspec | WIRED |
| INDEX Resolved | the resolved/ file | WIRED |

## Commands Run

| Command | Result |
|---------|--------|
| `bash .code-factory/T-0007/checks/c1.sh` | ALL REJECTED |
| `bash .code-factory/T-0007/checks/c2.sh` | ALL ACCEPTED |
| `bash .code-factory/T-0007/checks/c3.sh` | REFSPEC OK |
| `bash .code-factory/T-0007/checks/c4.sh` | MAIN KEPT |
| `uv run pytest -q tests/test_git_client.py` | 97 passed in 13.57s |
| `pytest -k "option_like_branch or non_factory_branch or unregistered_path or explicit_refs_heads_refspec"` | 22 passed, 75 deselected |
| Check 6 (grep and `test ! -e`) | 1, then MOVED |
| `make verify` | Not run by this verifier (the orchestrator runs it separately). The commit passed the pre-commit hook, which runs make verify. |

## Anti-Patterns

None found in the diff. It has no TODO, FIXME or XXX markers, no stubs, and no new comments or docstrings.

## Requirements

T-0007 is SATISFIED.

## Human Verification

None.

## Gaps

None.

---

_Verified: 2026-11-12_
_Verifier: Claude (gsd-verifier)_
