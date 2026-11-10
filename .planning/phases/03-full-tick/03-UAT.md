---
status: partial
phase: 03-full-tick
source: [03-15-PLAN.md]
started: 2026-11-10T00:00:00Z
updated: 2026-11-10T00:00:00Z
---

## Current Test

[awaiting operator: paid SC7 run skipped, run `make smoke` later]

## Tests

### 1. SC7 real run to a hand-merged draft PR (ROADMAP SC7, E2E-02)
expected: `make smoke` (tests/test_smoke_tick.py) takes a trivial task to a draft PR in the factory container; the operator merges it by hand; the task reaches `done` and the worktree is gone
result: pending — skipped by operator at the 03-15 checkpoint, paid run left for later. SC7 / E2E-02 stay open; phase verification must treat them as open. Tracked in docs/tech_debt/active/2026-11-10-sc7-live-conveyor-smoke-deferred.md

### 2. Does gsd discuss/plan need a phase in the target's ROADMAP.md (D-16)
expected: `probe:` line from the smoke says whether discuss and plan worked without a phase entry
result: pending — needs the real run (test 1)

### 3. Did the task touch the target's ROADMAP.md or STATE.md (D-16)
expected: `probe:` line from the smoke reports whether the task branch changed `.planning/ROADMAP.md` or `.planning/STATE.md`
result: pending — needs the real run (test 1)

### 4. What did /gsd-quick commit (D-16)
expected: `probe:` lines with `git log --oneline main..<branch>` and `git diff --stat main...<branch>`
result: pending — needs the real run (test 1)

### 5. cost_usd against hand-summed transcript usage (D-13)
expected: task `cost_usd` matches the hand-summed transcript usage priced with `CF_SMOKE_PRICES`
result: pending — needs the real run (test 1)

### 6. `code-factory report` reachable from the agent thread (PATH)
expected: the agent can run `code-factory report` from its thread without PATH help
result: pending — needs the real run (test 1)

### 7. Verifier thread model and send run-id shape
expected: the verifier thread runs the `CF_SMOKE_VERIFIER` model (03-12 option-a, fresh thread per verify run); the `send` run-id shape matches what `show` reports
result: pending — needs the real run (test 1)

## Summary

total: 7
passed: 0
issues: 0
pending: 7
skipped: 0
blocked: 0

## Gaps

- SC7 / E2E-02 open: no real draft PR has been produced and merged by hand. Run `make smoke` with `CF_SMOKE_TARGET_REPO`, `CF_SMOKE_VERIFIER`, `CF_SMOKE_PRICES` set, then fill tests 1-7 from the `probe:` lines.
