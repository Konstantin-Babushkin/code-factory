# gh fixtures

Outputs of the `gh` CLI (2.103.3). All are public read-only outputs on
`cli/cli`, no tokens. A `derived` file was edited by hand or built from the gh
source, never produced by a real run: replace it with a recorded one when the
command can be run (see docs/tech_debt/active).

| File | Status | Producing command |
|------|--------|-------------------|
| pr_view_open_draft.json | recorded 2026-11-09 (02-RESEARCH) | `gh pr view https://github.com/cli/cli/pull/14927 --json=state,reviewDecision` |
| pr_view_changes_requested.json | recorded 2026-11-09 (02-RESEARCH) | `gh pr view https://github.com/cli/cli/pull/13982 --json=state,reviewDecision` |
| pr_view_closed.json | recorded 2026-11-09 (02-RESEARCH) | `gh pr view https://github.com/cli/cli/pull/14974 --json=state,reviewDecision` |
| pr_view_merged.json | recorded 2026-11-09 (02-RESEARCH) | `gh pr view https://github.com/cli/cli/pull/1 --json=state,reviewDecision` |
| err_pr_not_found.txt | recorded 2026-11-09 (02-RESEARCH) | `gh pr view https://github.com/cli/cli/pull/99999999 --json=state` (stderr, exit 1) |
| pr_list_hit.json | recorded 2026-11-09 (02-RESEARCH) | `gh pr list --repo cli/cli --head trunk --state=all --json=url --limit 2` |
| pr_list_empty.json | recorded 2026-11-09 (02-RESEARCH) | `gh pr list --repo cli/cli --head=no-such-branch-xyz --state=all --json=url` |
| err_pr_exists.txt | recorded 2026-11-14 (T-0039 smoke) | `gh pr create --draft --base=main --head=cf-smoke-gh-117579dd --title=... --body-file=-` on Konstantin-Babushkin/code-factory-smoke, run a second time (stderr, exit 1) |
| pr_create_ok.txt | recorded 2026-11-14 (T-0039 smoke) | `gh pr create --draft --base=main --head=cf-smoke-gh-117579dd --title=... --body-file=-` on Konstantin-Babushkin/code-factory-smoke (stdout) |
