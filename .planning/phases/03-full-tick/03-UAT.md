---
status: complete
phase: 03-full-tick
source: [03-15-PLAN.md]
started: 2026-11-10T00:00:00Z
updated: 2026-11-10T00:00:00Z
---

## Current Test

[none: `make smoke` ran 2026-11-10 against HEAD 2db633b, 5 passed in 708 s; results below]

## Tests

### 1. SC7 real run to a hand-merged draft PR (ROADMAP SC7, E2E-02)
expected: `make smoke` (tests/test_smoke_tick.py) takes a trivial task to a draft PR in the factory container; the operator merges it by hand; the task reaches `done` and the worktree is gone
result: pass — T-0001 "Add HELLO.md" ran discuss, plan, implement, rebase, verify_cmd, verify_review (failed once, implement re-ran with backoff, then passed), review, then PR https://github.com/Konstantin-Babushkin/code-factory-smoke/pull/1. Operator merged it by hand; `final_status=done`, `worktree_gone=True`, `local_branch_left=False`.

### 2. Does gsd discuss/plan need a phase in the target's ROADMAP.md (D-16)
expected: `probe:` line from the smoke says whether discuss and plan worked without a phase entry
result: pass — discuss and plan produced a spec and a plan with no ROADMAP.md in the target (`roadmap_head_after_discuss=none`, `roadmap_head_after_plan=none`); both wrote `.planning/T-0001/` into the worktree. See test 4 for what the same missing ROADMAP.md does to `/gsd-quick`.

### 3. Did the task touch the target's ROADMAP.md or STATE.md (D-16)
expected: `probe:` line from the smoke reports whether the task branch changed `.planning/ROADMAP.md` or `.planning/STATE.md`
result: pass — `roadmap_or_state_touched=none`, `files_changed=['HELLO.md']`.

### 4. What did /gsd-quick commit (D-16)
expected: `probe:` lines with `git log --oneline main..<branch>` and `git diff --stat main...<branch>`
result: issue — probes answered: `task_commits=23fdd88 docs: add HELLO.md`, diffstat `HELLO.md | 1 +`. But /gsd-quick did not run: the implementer's own review summary says it skipped `/gsd-quick --validate` because its init reports `roadmap_exists=false` and the workflow stops without a ROADMAP.md. So STAGE-02's validate step did not run in this smoke (agent-reported, not independently checked). Filed: docs/tech_debt/active/2026-11-10-gsd-quick-needs-target-roadmap.md

### 5. cost_usd against hand-summed transcript usage (D-13)
expected: task `cost_usd` matches the hand-summed transcript usage priced with `CF_SMOKE_PRICES`
result: pass — `cost_usd=0.899542` vs `hand_summed_usd=0.8995` (claude-sonnet-5-5 0.1678 + claude-opus-5-5 0.7317). Notional USD from subscription tokens, 10 runs.

### 6. `code-factory report` reachable from the agent thread (PATH)
expected: the agent can run `code-factory report` from its thread without PATH help
result: pass — `code_factory_on_container_path=/home/factory/.local/bin/code-factory`; agents submitted reports for discuss, plan, implement (x2) and verify_review (x2).

### 7. Verifier thread model and send run-id shape
expected: the verifier thread runs the `CF_SMOKE_VERIFIER` model (03-12 option-a, fresh thread per verify run); the `send` run-id shape matches what `show` reports
result: pass — `verifier_thread_model=['claude-sonnet-5-5'] expected=claude-sonnet-5-5` on both verify runs, each in a fresh thread; `send`, `show_latest` and `show_active` run ids are identical (`run:thread:<thread>:ordinal:<n>`) for every stage.

## Summary

total: 7
passed: 6
issues: 1
pending: 0
skipped: 0
blocked: 0

## Gaps

- Test 4: `/gsd-quick --validate` is skipped when the target has no ROADMAP.md. Needs an operator decision (tech debt file above).
- Seen in test 1, not a UAT item: the first verify_review failed because a leftovers commit (705b14c) put `.planning/T-0001/SPEC.md` and `PLAN.md` on the task branch. The implementer's retry reset the branch and deleted the worktree's `.planning/` itself. Noted in docs/tech_debt/active/2026-11-10-publish-commits-unverified-leftovers.md.
