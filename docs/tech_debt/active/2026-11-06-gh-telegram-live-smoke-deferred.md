# Live gh and Telegram smoke runs deferred

Severity: must
Status: active
Date: 2026-11-06
Source: Phase 2 planning, operator answer (no throwaway repo, no Telegram bot yet)
Related files:
- src/code_factory/clients/github.py
- src/code_factory/clients/telegram.py
- tests/fixtures/gh/README.md (lists the derived fixtures)

## Context
Phase 2 ships the GitHub and Telegram clients tested against stub `gh`
executables with recorded JSON and a local HTTP server. Nobody has run
`gh pr create --draft` against a real repo through the client, or sent a real
Telegram message with the container's bot token.

## Why it matters
Recorded shapes can drift from the live services (gh output format, Telegram
error bodies, token scope). The first real publish or alert would be the
first real test.

## Next step
Revisit before Phase 3 wires publish and alerts: operator provides a throwaway
repo and a bot token + chat id; extend `make smoke` with one draft-PR
create/read/close and one alert.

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
7. Telegram 4xx body shape and the chat id format for `alerts.destination`.

Run them before Phase 3 wires publish and alerts, then replace the derived gh
fixtures with recorded ones.
