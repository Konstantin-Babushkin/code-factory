# SC7 live conveyor smoke not yet run

Severity: must
Status: resolved
Resolved in: operator `make smoke` run 2026-11-10 against HEAD 2db633b, 5 passed in 708 s (no code change); results in 03-UAT.md
Date: 2026-11-10
Source: plan 03-15 Task 2, operator answered "skip" (paid run left for later)
Related files:
- tests/test_smoke_tick.py
- .planning/phases/03-full-tick/03-UAT.md

## Context
The opt-in smoke `tests/test_smoke_tick.py` is written and collects, but the
paid run in the `factory` container was never executed. No real draft PR has
been produced and merged by hand. ROADMAP SC7 and E2E-02 are open. The D-16 gsd
probes and D-13/PATH/run-id probes in 03-UAT.md (tests 2-7) are unanswered.

## Why it matters
Everything in Phase 3 is tested against stubs and fakes. Real gsd behavior,
cost accounting, agent PATH for `code-factory report` and the verifier thread
model are unverified until one real run happens.

## Next step
Trigger: operator runs `make smoke` with `CF_SMOKE_TARGET_REPO`,
`CF_SMOKE_VERIFIER`, `CF_SMOKE_PRICES` set, merges the draft PR by hand, then
fills 03-UAT.md tests 1-7 from the `probe:` lines, files any surprise as tech
debt, and marks E2E-02 complete.

2026-11-10: review CR-02 (plan 03-17) and WR-05 (plan 03-19) are fixed, so `make smoke`
with `CF_SMOKE_TARGET_REPO`, `CF_SMOKE_VERIFIER` and `CF_SMOKE_PRICES` can run; the paid
run stays the operator's. Check the smoke PR for stray `spec.md` / `plan.md` files
(`2026-11-10-publish-commits-unverified-leftovers`).

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
