# Recorded `gh` 2.106.0 output

Real answers of `gh` (`gh --version`: 2.106.0), recorded 2026-11-27 with read-only commands (`make contract.record` re-records every file but `view-open-unknown.json` from the commands of `../recordings.tsv`, byte for byte today); no token appears in any
file. The GitHub port (`t3/workflows/lib/ports/github.ts`) parses them in `t3/tests/github-contract.test.ts` through
`t3/tests/fakes/gh-fixtures.ts`. Pull-request texts of `cli/cli` (public) are kept only because no PR of ours has
failing checks, a changes-requested review or an inline comment.

| File | Command | PR |
|---|---|---|
| `view-merged.json` | `gh pr view 108 --json state,isDraft,mergeable,mergeStateStatus,mergeCommit,reviews,comments,url` | code-factory#108, merged |
| `view-closed-with-comment.json` | same | code-factory#87, closed, one comment |
| `view-draft-clean.json` | same | code-factory-smoke#3, open draft |
| `view-open-unknown.json` | same | code-factory-smoke#8, open draft, mergeability **UNKNOWN** (GitHub had not computed it yet). The one open-UNKNOWN answer; the PR has settled since (MERGEABLE, CLEAN). Its content is the exact `gh` output of that first read (`gh pr view 8 --json ...`), written back by hand because the scratch copy of the recording was lost |
| `view-conflicting-changes-requested.json` | same | cli/cli#13982, open, CONFLICTING, four reviews |
| `view-closed-changes-requested.json` | same | cli/cli#13094, closed, a CHANGES_REQUESTED review |
| `view-open-failing-checks.json` | same | cli/cli#14927, open draft |
| `checks-failing.json` | `gh pr checks 14927 -R cli/cli --json name,state,link,bucket` | one failing, 11 passing, 8 skipped |
| `checks-none.{stdout,stderr,exit}` | same, code-factory#108 | no checks: empty stdout, `no checks reported on the '...' branch` on stderr, exit 1 |
| `inline-comments.json` | `gh api repos/cli/cli/pulls/13094/comments` | one inline comment |
| `inline-comments-none.json` | `gh api repos/Konstantin-Babushkin/code-factory/pulls/87/comments` | `[]` |
| `view-branch-not-found.*` | `gh pr view nonexistent-branch --json url` | exit 1, `no pull requests found for branch` |
| `view-number-not-found.*` | `gh pr view 99999 --json url` | exit 1, `Could not resolve to a PullRequest` |
| `list-reverts.json` | `gh pr list --state all --search "Revert in:title" --limit 30 --json url,title,body` | code-factory: two revert PRs (#80, #87) among the matches (the adapter asks for `--state open`; the recording uses `all` because no revert PR is open now) |
| `list-reverts-none.json` | same with `--state open` | `[]` |

Not recorded: `gh pr create` writes to GitHub. Its answers are written by hand in the tests that use them.
Re-record when `gh` is bumped (it is not pinned in `infra/factory/Dockerfile`, see the tech-debt item): `make contract.record RECORD=gh`
writes `t3/tests/fixtures/gh/<installed version>/`; then set `GH_FIXTURE_VERSION` in `t3/tests/fakes/gh-fixtures.ts`, move this README and delete the old directory.

## Known gaps against the task (see docs/tech_debt/active/2026-11-27-gh-fixtures-from-third-party-and-hand-kept-unknown.md)

Neither code-factory nor code-factory-smoke has a PR with a review, an inline comment, a check run, or an open PR in
CONFLICTING state, so those fixtures are `cli/cli` recordings. `view-open-unknown.json` is not a recording of a file
`gh` wrote: it is the verbatim output seen once, written back by hand.
