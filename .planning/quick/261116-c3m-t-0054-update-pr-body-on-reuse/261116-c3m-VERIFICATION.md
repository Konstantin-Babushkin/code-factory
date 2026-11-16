---
phase: quick-261116-c3m
verified: 2026-11-16T09:30:00Z
status: passed
score: 8/8 must-haves verified
covered_files:
  - ".planning/quick/261116-c3m-t-0054-update-pr-body-on-reuse/261116-c3m-PLAN.md"
  - ".planning/quick/261116-c3m-t-0054-update-pr-body-on-reuse/261116-c3m-SUMMARY.md"
  - "src/code_factory/clients/github.py"
  - "src/code_factory/ports.py"
  - "src/code_factory/stages/publish_pr.py"
  - "tests/fakes.py"
  - "tests/test_github_client.py"
  - "tests/test_ports_contract.py"
  - "tests/test_stage_publish.py"
covered_digest: "v4:sha256:c9140c9e9cab75af945d02bb035d51e6fd7da802cd261e842e079400eceab550"
behavior_unverified: 0
re_verification: none
---

# Quick T-0054 Verification Report

**Goal:** when publish_pr reuses an open or changes-requested PR (find_pr path and PrAlreadyExists race path), replace its body with the current rendered body via new CodeHost.update_pr_body backed by `gh pr edit <url> --body-file=-`. Tests named with update_pr_body, debt item resolved and moved, one commit (HEAD 96d97a0).
**Status:** passed
**Re-verification:** No, initial verification

## Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | find_pr reuse path calls `host.update_pr_body(pr.url, ctx.message)` and logs `pr body updated` | VERIFIED | `publish_pr.py` `_reuse_or_create` returns `self._refresh_body(...)` on the reuse branch. `_refresh_body` calls `host.update_pr_body(pr.url, ctx.message)` and logs with `_log_extra`. Test `test_a_reused_pr_gets_update_pr_body_with_the_rendered_body` runs for OPEN and CHANGES_REQUESTED and asserts `updated_bodies == [(EXISTING_URL, BODY)]` plus the log record. It passes. |
| 2 | Race path (PrAlreadyExists) also refreshes the body | VERIFIED | The `except PrAlreadyExists` branch returns `self._refresh_body(ctx, host, branch, raced)`. `test_a_racing_pr_gets_update_pr_body_too` passes. |
| 3 | A new PR (none, CLOSED, MERGED) is not edited | VERIFIED | The create branch is untouched. `test_a_new_pr_skips_update_pr_body` has 3 params and passes. |
| 4 | A `CodeHostError` from the update propagates uncaught | VERIFIED | No try/except around `_refresh_body`. `test_a_failed_update_pr_body_fails_the_start` passes. |
| 5 | `GitHubClient.update_pr_body` uses argv `["pr","edit",pr_url,"--body-file=-"]` with the body on stdin, a `PR_URL.fullmatch` guard, `self._failure` on non-zero exit, and a log with pr_url only | VERIFIED | Read `clients/github.py` (diff of HEAD). Tests in `test_github_client.py` (6 passed under `-k update_pr_body`) cover argv, stdin, cwd, bad URLs, missing PR and token/body redaction. |
| 6 | Fake and gh-stub agree on known and unknown PRs | VERIFIED | `test_ports_contract.py` has `pr edit <known url> *` routes plus an `pr edit *` catch-all. 5 passed, 2 on gh-stub. |
| 7 | The signature exists once in each of ports.py, github.py and fakes.py, and publish_pr.py calls it | VERIFIED | Spec checks 5 and 6. |
| 8 | Debt item resolved and moved, one commit | VERIFIED | The file is renamed active to resolved in HEAD. It has `Status: resolved` and a `Resolved in:` line. `git rev-list --count cea3c96..HEAD` is 1. |

**Score:** 8/8 truths verified (0 present but behavior-unverified)

## Spec Acceptance Checks

| # | Command | Result | Status |
|---|---------|--------|--------|
| 1 | `pytest tests/test_ports_contract.py -k update_pr_body` | `5 passed, 63 deselected` | PASS (>=2) |
| 2 | same with `and gh-stub` | `2 passed, 66 deselected` | PASS (>=1) |
| 3 | `pytest tests/test_github_client.py -k update_pr_body` | `6 passed, 43 deselected` | PASS (>=1) |
| 4 | `pytest tests/test_stage_publish.py -k update_pr_body` | `7 passed, 29 deselected` | PASS (>=3) |
| 5 | grep -c signature in ports.py, github.py, fakes.py | `:1` for each | PASS |
| 6 | grep -n update_pr_body publish_pr.py \| wc -l | `1` | PASS (>=1) |
| 7 | debt file moved and `^Status: resolved` count | `1` | PASS |
| 8 | `make verify` | Not re-run, per instructions. The executor reported `2729 passed` with EXIT=0 and the pre-commit hook ran it. Spot checks below are clean. | Accepted on spot check |

## Spot Checks

- `uv run pytest tests/test_stage_publish.py tests/test_github_client.py tests/test_ports_contract.py -q` gave `153 passed`.
- `uv run mypy` gave `Success: no issues found in 133 source files`.

## Key Links

| From | To | Status |
|------|----|--------|
| `publish_pr._refresh_body` | `CodeHost.update_pr_body` | WIRED (both reuse branches) |
| `GitHubClient.update_pr_body` | gh CLI `pr edit ... --body-file=-` | WIRED, stdin body |
| `cli.py` `code_host_for` | `GitHubClient` as `CodeHost` | WIRED (mypy strict clean) |
| contract tests | fake vs gh-stub | WIRED (both params run) |

## Anti-Patterns

No TBD/FIXME/XXX/TODO markers were added in the diff. There are no stubs. The implementation is substantive, and the data flows from `ctx.message` through the port to gh stdin.

## Notes (non-blocking)

- The commit trailer is `Co-Authored-By: Claude Opus 5.5`, as the plan specified. The session attribution reminder names a different model. This is cosmetic and does not affect the goal.
- `gh pr edit --body-file -` reading stdin is the spec's documented ASSUMPTION, never run live. The argv and stdin behavior is pinned by stub tests only. This is a known, spec-accepted risk, not a gap.

## Human Verification Required

None.

## Gaps Summary

No gaps. The phase goal is achieved in the codebase.

_Verified: 2026-11-16_
_Verifier: Claude (gsd-verifier)_
