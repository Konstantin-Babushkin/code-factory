# Live gh and Telegram smoke runs deferred

Severity: must
Status: active
Date: 2026-11-06
Source: Phase 2 planning, operator answer (no throwaway repo, no Telegram bot yet)
Related files:
- src/code_factory/clients/github.py (Phase 2)
- src/code_factory/clients/telegram.py (Phase 2)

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
