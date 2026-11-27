# Recorded `gh` 2.106.0 output

Real answers of `gh` (`gh --version`: 2.106.0), recorded 2026-11-27 with read-only commands (`make contract.record` re-records every file but `view-open-unknown.json` from the commands of `../recordings.tsv`); no token appears in any
file. The GitHub port (`t3/workflows/lib/ports/github.ts`) parses them in `t3/tests/github-contract.test.ts` through
`t3/tests/fakes/gh-fixtures.ts`. Pull-request texts of `cli/cli` (public) are kept only for the changes-requested review.

| File | Command | PR |
|---|---|---|
| `view-merged.json` | `gh pr view 108 --json state,isDraft,mergeable,mergeStateStatus,mergeCommit,reviews,comments,url` | code-factory#108, merged |
| `view-closed-with-comment.json` | same | code-factory#87, closed, one comment |
| `view-draft-clean.json` | same | code-factory-smoke#3, open draft |
| `view-conflicting.json` | same | code-factory-smoke#24, open, ready, **CONFLICTING/DIRTY** (its base `fixture/conflict-base` adds the same file) |
| `view-failing-check.json`, `checks-failing.json` | `gh pr view 22 ...`, `gh pr checks 22 --json name,state,link,bucket` | code-factory-smoke#22, open draft, one failing check from the workflow `fixture-fail.yml` that exists only on its branch (UNSTABLE) |
| `view-inline-comment.json`, `inline-comments.json` | `gh pr view 25 ...`, `gh api repos/.../pulls/25/comments` | code-factory-smoke#25, open draft, one inline review comment (and the COMMENTED review GitHub makes of it) |
| `view-open-unknown.json` | `gh pr view 26 --json ...`, the first read after a push to the PR's base branch | code-factory-smoke#26, open draft, mergeability **UNKNOWN**. GitHub answers UNKNOWN for a few seconds after the base moves; a race, so this one is captured by hand (push a commit to `fixture/unknown-base`, read at once), not replayed by `make contract.record` |
| `view-closed-changes-requested.json`, `inline-comments-changes-requested.json` | `gh pr view 13094 -R cli/cli ...`, `gh api repos/cli/cli/pulls/13094/comments` | cli/cli#13094, closed, a CHANGES_REQUESTED review and one inline comment: **the one third-party recording left**, because GitHub does not let you request changes on your own PR, so it needs a second account |
| `checks-none.{stdout,stderr,exit}` | `gh pr checks 108 -R ... --json name,state,link,bucket` | no checks: empty stdout, `no checks reported on the '...' branch` on stderr, exit 1 |
| `inline-comments-none.json` | `gh api repos/Konstantin-Babushkin/code-factory/pulls/87/comments` | `[]` |
| `view-branch-not-found.*` | `gh pr view nonexistent-branch --json url` | exit 1, `no pull requests found for branch` |
| `view-number-not-found.*` | `gh pr view 99999 --json url` | exit 1, `Could not resolve to a PullRequest` |
| `list-reverts.json` | `gh pr list --state all --search "Revert in:title" --limit 30 --json url,title,body` | code-factory: two revert PRs (#80, #87) among the matches (the adapter asks for `--state open`; the recording uses `all` because no revert PR is open now) |
| `list-reverts-none.json` | same with `--state open` | `[]` |

The smoke PRs 22, 24, 25 and 26 are kept open (drafts, 24 ready), titled `[FIXTURE] ... (do not merge)`: `make contract.record` reads them again. Their
branches are `fixture/*`. Do not merge or close them.

Not recorded: `gh pr create` writes to GitHub. Its answers are written by hand in the tests that use them.
Re-record when `GH_VERSION` in `infra/factory/Dockerfile` is bumped, on a canary that runs the new pin (`make contract.record` refuses any other `gh`): `make contract.record RECORD=gh`
writes `t3/tests/fixtures/gh/<pin>/`; then set `GH_FIXTURE_VERSION` in `t3/tests/fakes/gh-fixtures.ts`, move this README and delete the old directory.

## Known gap (docs/tech_debt/active/2026-11-27-gh-fixture-changes-requested-is-third-party.md)

Only the CHANGES_REQUESTED review is not ours: it needs a second GitHub account (`view-closed-changes-requested.json`, `inline-comments-changes-requested.json`).
