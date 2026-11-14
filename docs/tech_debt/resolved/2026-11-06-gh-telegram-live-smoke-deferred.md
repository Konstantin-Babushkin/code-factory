# Live gh and Telegram smoke runs deferred

Severity: must
Effort: high
Status: resolved
Resolved in: T-0039 commit "test(gh): record live gh draft-PR smoke and resolve probe debt"
Date: 2026-11-06
Source: Phase 2 planning, operator answer (no throwaway repo, no Telegram bot yet)
Related files:
- src/code_factory/clients/github.py
- src/code_factory/clients/telegram.py
- tests/test_smoke_telegram.py (the Telegram half, operator-run)
- tests/fixtures/gh/README.md (lists the derived fixtures)
- tests/test_smoke_gh.py (the gh half, operator-run)

## Context
Phase 2 ships the GitHub and Telegram clients tested against stub `gh`
executables with recorded JSON and a local HTTP server. Nobody has run
`gh pr create --draft` against a real repo through the client. The Telegram
client now has an operator-run live smoke (see Progress).

## Why it matters
Recorded shapes can drift from the live services (gh output format, Telegram
error bodies, token scope). The first real publish or alert would be the
first real test.

## Progress
The Telegram half is covered by `tests/test_smoke_telegram.py` (operator-run
with a throwaway test bot through `make smoke`): one real message and one
bad-token call whose error text is recorded. Remaining scope: the gh draft-PR
create/read/close and the git push probes.

## Next step
Revisit before Phase 3 wires publish: operator provides a throwaway repo; extend
`make smoke` with one draft-PR create/read/close and one `git push` from the
container.

## Probes for the first live run
Facts the clients assume but nobody has executed (02-RESEARCH, Unverified):
1. `gh pr create --body-file=-` reads the body from stdin.
2. gh's already-exists text and its exit code; record them into
   `tests/fixtures/gh/err_pr_exists.txt`.
3. `gh pr create` prints only the URL on stdout (progress goes to stderr);
   record into `pr_create_ok.txt`.
4. `gh pr list --head` returns the newest pull request first.
5. gh inside the container works with only PATH and HOME:
   `docker exec factory env -i PATH=$PATH HOME=$HOME gh auth status`.
6. `git push` from the container with PATH, HOME and `GIT_TERMINAL_PROMPT=0`
   finds credentials (gh credential helper or ssh key).
7. Telegram 4xx body shape and the chat id format for `alerts.destination`
   (covered by `tests/test_smoke_telegram.py`; record the result here once run).

Run probes 1-6 before Phase 3 wires publish, then replace the derived gh
fixtures with recorded ones.

## Update 2026-11-12
The SC7 smoke runs (2026-11-10, 03-UAT.md) opened a real draft PR from the
container, so probes 1, 3, 5 and 6 have run live through the client. Still open:
probe 2 (`err_pr_exists.txt` is still `derived` in tests/fixtures/gh/README.md,
exit code unverified) and probe 4 (newest-first order of `gh pr list --head`).

Merged in from `2026-11-09-gh-contract-cases-test-the-stub`: the gh-stub
contract cases for open vs closed PR pick the `pr create` route with the same
`is_head_open` predicate the test asserts (tests/test_ports_contract.py), so the
closed-PR-does-not-block case is unproven for real gh. Treat those cases as parse
and classification checks and prove the closed-PR behavior in this live probe.

## Update 2026-11-14 (T-0039)
`tests/test_smoke_gh.py` ran live (`pytest -m smoke`) against the
throwaway repo `Konstantin-Babushkin/code-factory-smoke` (1 passed, PRs #4 and
#5 opened, closed, branch deleted):
- Probe 2: a second `gh pr create` on the same head exits 1 and prints
  `a pull request for branch "<head>" into branch "main" already exists:` then
  the PR URL on the next line. Recorded into `tests/fixtures/gh/err_pr_exists.txt`.
- Probe 3: `gh pr create` stdout is exactly one line, the PR URL. Recorded into
  `tests/fixtures/gh/pr_create_ok.txt`.
- Closed PR: after closing the head's PR, `GitHubClient.create_draft_pr` on the
  same head creates a new PR; real gh does not block on a closed one.
- Probe 4: with a closed old PR and an open new one on the head,
  `GitHubClient.find_pr` returns the newest.
- Probe 7 (Telegram) stays covered by `tests/test_smoke_telegram.py`; not re-run here.
