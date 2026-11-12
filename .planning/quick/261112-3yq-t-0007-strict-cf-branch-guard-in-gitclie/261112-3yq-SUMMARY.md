---
phase: quick-261112-3yq
plan: 01
subsystem: git-client
tags: [git, branch-guard, push, clean_up, T-0007]
status: complete
requirements: [T-0007]
key-files:
  modified:
    - src/code_factory/clients/git.py
    - tests/test_git_client.py
    - docs/tech_debt/INDEX.md
  moved:
    - docs/tech_debt/resolved/2026-11-09-git-ref-guard-allows-refspecs.md
commits: 1
plan_head_before: f9cb4e6572ed30458c03b3431edb53afeaea04cc
plan_head_after: bb6bc75
actuals:
  tokens: 9000
  tasks: 2
  commits: 1
---

# Phase quick-261112-3yq Plan 01: Strict cf/ branch guard Summary

GitClient.push and GitClient.clean_up now refuse any branch that is not a plain cf/ factory branch ("invalid branch") before a git process starts, and push sends an explicit refs/heads/B:refs/heads/B refspec.

## What changed

- git.py: `import re`, `BRANCH_PATTERN`, pure module-level `_branch(value, operation)`. It is the first statement of push and clean_up. Push argv uses the full refspec. `_ref` and its five callers are unchanged. The `push --delete <branch>` step in clean_up is unchanged.
- test_git_client.py: two option-like tests now expect "invalid branch". Added `heads_snapshot`, `INVALID_BRANCHES` (9 values), a push table test, a clean_up table test, an unregistered-path main test, and a refspec argv test.
- Debt item 2026-11-09-git-ref-guard-allows-refspecs moved to resolved/ (Status: resolved, Resolved in line), and its INDEX row moved under Resolved.

## Evidence

- RED (before git.py edit): `uv run pytest -q tests/test_git_client.py -k "option_like_branch or non_factory_branch or unregistered_path or explicit_refs_heads_refspec"` printed `22 failed, 75 deselected`.
- GREEN: same selection printed `22 passed, 75 deselected`.
- Whole file: `97 passed`.
- c1 ALL REJECTED, c2 ALL ACCEPTED, c3 REFSPEC OK, c4 MAIN KEPT.
- c6: `1` then `MOVED`.
- `make verify`: `2229 passed, 6 deselected`, EXIT=0.
- Commit shape: one commit since f9cb4e6, subject as approved, name-status M INDEX.md, R debt item, M git.py, M test_git_client.py. Count of .code-factory/.planning paths is 0.

## Deviations from Plan

**1. [Rule 1 - Bug] Test file failed ruff format check**
- Found during: Task 2 gate (`make verify` first run, EXIT=2: one file would be reformatted).
- Issue: the quoting in the logging-wrapper script literal in tests/test_git_client.py was not in ruff's preferred form. No pre-commit hook ran at commit time in this worktree, so the commit itself did not catch it.
- Fix: ran `ruff format` on the file and amended the single commit (branch has no upstream). Whole gate re-run from the start afterwards.
- Commit: bb6bc75 (amended from 806ee7c).

## Known Stubs

None.

## Debt and ideas

None filed. One resolved: docs/tech_debt/resolved/2026-11-09-git-ref-guard-allows-refspecs.md.

## Self-Check: PASSED

- Commit bb6bc75 is HEAD on the branch.
- Files exist: git.py, test_git_client.py, resolved debt item. Active debt item is gone.
