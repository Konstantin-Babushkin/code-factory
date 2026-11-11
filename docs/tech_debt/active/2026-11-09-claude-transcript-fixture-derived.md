# Claude transcript fixture is derived, not recorded

Severity: must
Effort: high
Status: active
Date: 2026-11-09
Source: plan 03-05 (Claude usage reader)
Related files:
- tests/fixtures/claude/session_sample.jsonl
- src/code_factory/clients/claude_usage.py

## Context
The `factory` container was down when plan 03-05 ran, so the fixture was built by hand from the transcript shape probed during planning (one sample). Two things rest on that shape: the per-line `cwd` and `timestamp` keys, and the assumption that a message id can repeat on several lines (the reader deduplicates by id, last wins).

## Why it matters
The reader drives the TICK-08 budget. If the real shape differs, usage could be under-counted or the reader could raise on valid files.

## Next step
Revisit when the container is up: record real lines (README table lists the command), replace the fixture, and in the SC7 run (03-14) confirm `cost_usd` equals the hand-summed transcript.
