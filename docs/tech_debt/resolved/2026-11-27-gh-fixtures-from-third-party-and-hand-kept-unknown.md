# gh fixtures for conflicts, reviews, failing checks and inline comments come from cli/cli, and open-UNKNOWN is not a recording

Severity: must
Effort: high
Status: resolved
Resolved in: 67f26e2 (T-0157, cf-ports task 10): conflict, failing check, inline comment and UNKNOWN fixtures re-recorded from code-factory-smoke PRs. The CHANGES_REQUESTED remainder moved to 2026-11-27-gh-fixture-changes-requested-is-third-party.md (needs a second GitHub account).
Date: 2026-11-27
Source: T-0154 (cf-ports task 6, L59), acceptance check
Related files:
- t3/tests/fixtures/gh/2.106.0/README.md
- t3/tests/contract/github.contract.ts

## Context
The task asks for `gh` fixtures recorded from this repo's or code-factory-smoke's PRs. Scanning both repos (every PR, 2026-11-27) found none with a review, an inline comment, a check run, or an open PR in CONFLICTING or UNKNOWN state: neither repo has CI, and the owner account cannot request changes on its own PR. So the CONFLICTING, CHANGES_REQUESTED, failing-check and inline-comment fixtures are read-only recordings of public cli/cli PRs (#13982, #13094, #14927). `view-open-unknown.json` is the exact `gh` output seen on code-factory-smoke#8 while GitHub had not computed mergeability, written back by hand after the scratch copy was lost; GitHub has since computed it, so it cannot be recorded again.

## Why it matters
The parsers meet real `gh` shapes, but not shapes of our own repos, and one fixture rests on a transcript. A staging step the task rules forbid an implementer agent (opening or commenting on PRs) is needed to close it.

## Next step
Operator action: in code-factory-smoke add a minimal CI workflow, stage PRs (a draft, a conflicting one, one with a failing check, an inline review comment and a CHANGES_REQUESTED review from a second account), record them with the commands in the fixtures README into `t3/tests/fixtures/gh/<version>/`, catch an open-UNKNOWN read right after a push, swap the scenes in `github.contract.ts`, delete the cli/cli files and this item.
