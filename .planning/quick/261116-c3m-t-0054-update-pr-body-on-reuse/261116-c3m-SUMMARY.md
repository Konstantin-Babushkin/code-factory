---
phase: quick-261116-c3m
plan: 01
subsystem: publish
tags: [code-host, github, publish_pr, pr-body]
requires: []
provides:
  - CodeHost.update_pr_body (port, GitHubClient via gh pr edit --body-file=-, FakeCodeHost)
  - publish_pr refreshes the PR body on both reuse paths
affects: [publish_pr stage, CodeHost port]
key-files:
  modified:
    - src/code_factory/ports.py
    - src/code_factory/clients/github.py
    - src/code_factory/stages/publish_pr.py
    - tests/fakes.py
    - tests/test_stage_publish.py
    - tests/test_github_client.py
    - tests/test_ports_contract.py
  moved:
    - docs/tech_debt/resolved/2026-11-09-pr-body-not-updated-on-republish.md
decisions: []
status: complete
commits: 1
plan_head_before: cea3c961af915841177e5df71ba22fa0a998d60d
plan_head_after: 96d97a095385127e726cb520755af105e45c8ad8
actuals:
  tokens: 7000
  tasks: 3
  commits: 1
---

# Phase quick-261116-c3m Plan 01: update the PR body when a PR is reused Summary

A reused OPEN or CHANGES_REQUESTED PR now gets its body replaced with `ctx.message` (via `gh pr edit <url> --body-file=-`, body on stdin) on both the `find_pr` reuse path and the `PrAlreadyExists` race path. A new PR is not edited, and an update failure propagates as a run error.

Commit: `96d97a0` `fix(publish): update the pr body when a pr is reused` (one commit, includes the debt `git mv` to `docs/tech_debt/resolved/`).

## Deviations from Plan

None in behavior. Two small notes:
- Task 1 wired the race branch too (not only the find_pr branch), because `_refresh_body` was a two-line change. The race RED was shown by temporarily reverting the race return, running the test, then restoring it.
- `ruff` (TRY003) required the `error = CodeHostError(...); raise error` form in `FailingUpdateHost`, and `ruff format` reflowed one comprehension in `test_ports_contract.py`. Both were fixed before the commit.

## TDD Gate Compliance

No RED/GREEN commits, by design (locked one-commit plan, STATE 03-05).
- RED, reuse test: `2 failed, 29 deselected`, `AttributeError` on `FakeCodeHost.updated_bodies` (tests/test_stage_publish.py:152).
- GREEN, reuse test: `2 passed, 29 deselected`.
- RED, race test (race wiring temporarily reverted): `1 failed, 6 passed` on the `updated_bodies` assertion (tests/test_stage_publish.py:187).
- GREEN, race test: `7 passed, 29 deselected`.

## Gate

`make verify`: `2729 passed, 7 deselected in 403.58s`, `EXIT=0` (the pre-commit hook re-ran it for the commit).

## Spec acceptance checks

1. `5 passed, 63 deselected`
2. `2 passed, 66 deselected`
3. `6 passed, 43 deselected`
4. `7 passed, 29 deselected`
5. `src/code_factory/clients/github.py:1`, `tests/fakes.py:1`, `src/code_factory/ports.py:1`
6. `1`
7. `1`
8. `EXIT=0`

## Known Stubs

None.

## Threat Flags

None.

## Self-Check: PASSED

Commit 96d97a0 exists on HEAD, all 7 code/test files and the resolved debt file are in it, and the active debt file is gone.
