# Claude transcript fixture is derived, not recorded

Severity: must
Effort: high
Status: resolved
Resolved in: T-0050 commit "test(claude-usage): record real transcript fixture and pin to cost-state totals"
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

## Resolution
Recorded on 2026-11-16 from a real container transcript via `tests/fixtures/claude/sanitize.py`.
Both shape assumptions hold on real data: every assistant line has `cwd` and `timestamp`, and
11 of 17 message ids repeat with identical usage. The deduplicated per-model token sums equal
Claude Code's own `cost-state` totals (`test_fixture_usage_matches_cost_state_totals`). The
dollar check (`cost_usd` vs `totalCostUSD`) stays with SC7: Claude Code prices 1h cache writes
differently from the single `cache_write` price in `factory.yaml`.
