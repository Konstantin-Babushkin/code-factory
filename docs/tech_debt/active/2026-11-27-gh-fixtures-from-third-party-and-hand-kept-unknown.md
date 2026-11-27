# gh fixtures for conflicts, reviews, failing checks and inline comments come from cli/cli, and open-UNKNOWN is not a recording

Severity: must
Effort: high
Status: active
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
T-0157 (cf-ports task 10) added `make contract.record`: the recordings are now the rows of `t3/tests/fixtures/gh/recordings.tsv`, and it reproduces every committed file (except `view-open-unknown.json`) byte for byte. What is still missing is the staging, which an implementer agent may not do (it opens and comments on PRs, and CHANGES_REQUESTED needs a second account). Operator action: in code-factory-smoke add a minimal CI workflow, stage PRs (a draft, a conflicting one, one with a failing check, an inline review comment and a CHANGES_REQUESTED review from a second account), point the `view-*`, `checks-failing` and `inline-comments` rows of `recordings.tsv` at them, run `make contract.record RECORD=gh`, catch an open-UNKNOWN read right after a push (a `fail`-free `json` row run once in that window), swap the scenes in `github.contract.ts`, delete the cli/cli files and this item (`Status: resolved`, commit sha, `git mv` to `docs/tech_debt/resolved/`).
