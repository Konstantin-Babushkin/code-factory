# The gh fixture for a CHANGES_REQUESTED review is a cli/cli recording

Severity: must
Effort: low
Status: active
Date: 2026-11-27
Source: T-0154 (cf-ports task 6, L59), acceptance check; narrowed by T-0157 (task 10)
Related files:
- t3/tests/fixtures/gh/2.106.0/README.md
- t3/tests/fixtures/gh/recordings.tsv
- t3/tests/contract/github.contract.ts

## Context
T-0154 found no PR in this repo or code-factory-smoke with a review, an inline comment, a check run, or an open PR in CONFLICTING or UNKNOWN state, so those fixtures were cli/cli recordings or hand-written. T-0157 staged what one account can stage on code-factory-smoke (PRs 22, 24, 25 and 26, kept open as `[FIXTURE]` drafts) and re-recorded: CONFLICTING (#24), a failing check (#22, from a workflow that exists only on its branch), an inline review comment (#25) and a real open-UNKNOWN read (#26, the first read after a push to the PR's base) now come from our own repo. What is left is the `CHANGES_REQUESTED` review: `view-closed-changes-requested.json` and `inline-comments-changes-requested.json` record cli/cli#13094, and the `changesRequestedInline` scene of `github.contract.ts` depends on them. GitHub does not let an account request changes on its own PR, so it needs a second account.

## Why it matters
The reviews parser meets a real CHANGES_REQUESTED shape, but not one of our own repos (the shape is GitHub's, so the risk is low).

## Next step
Operator action: with a second GitHub account, open a PR on code-factory-smoke, request changes on it as that account, add its `gh pr view` and inline-comments rows to `recordings.tsv`, run `make contract.record RECORD=gh`, point the `changesRequestedInline` scene at the new files, delete the cli/cli files and this item (`Status: resolved`, commit sha, `git mv` to `docs/tech_debt/resolved/`).
