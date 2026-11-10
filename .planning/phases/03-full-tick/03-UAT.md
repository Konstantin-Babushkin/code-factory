---
status: complete
phase: 03-full-tick
source: [03-15-PLAN.md]
started: 2026-11-10T00:00:00Z
updated: 2026-11-10T00:00:00Z
---

## Current Test

[none: `make smoke` ran twice on 2026-11-10 against HEAD 2db633b; run 1 (bare target): 5 passed in 708 s, run 2 (target seeded with .planning/): 5 passed in 1918 s; results below]

## Tests

### 1. SC7 real run to a hand-merged draft PR (ROADMAP SC7, E2E-02)
expected: `make smoke` (tests/test_smoke_tick.py) takes a trivial task to a draft PR in the factory container; the operator merges it by hand; the task reaches `done` and the worktree is gone
result: pass — T-0001 "Add HELLO.md" ran discuss, plan, implement, rebase, verify_cmd, verify_review (failed once, implement re-ran with backoff, then passed), review, then PR https://github.com/Konstantin-Babushkin/code-factory-smoke/pull/1. Operator merged it by hand; `final_status=done`, `worktree_gone=True`, `local_branch_left=False`. Run 2 (after seeding gsd into the target) repeated it: PR #2 merged by hand, `final_status=done`, `worktree_gone=True`, `local_branch_left=False`.

### 2. Does gsd discuss/plan need a phase in the target's ROADMAP.md (D-16)
expected: `probe:` line from the smoke says whether discuss and plan worked without a phase entry
result: pass — discuss and plan produced a spec and a plan with no ROADMAP.md in the target (`roadmap_head_after_discuss=none`, `roadmap_head_after_plan=none`); both wrote `.planning/T-0001/` into the worktree. See test 4 for what the same missing ROADMAP.md does to `/gsd-quick`. Run 2 had a seeded ROADMAP.md and discuss/plan worked the same (specs went to `.code-factory/` instead).

### 3. Did the task touch the target's ROADMAP.md or STATE.md (D-16)
expected: `probe:` line from the smoke reports whether the task branch changed `.planning/ROADMAP.md` or `.planning/STATE.md`
result: pass — `roadmap_or_state_touched=none`, `files_changed=['HELLO.md']`.

### 4. What did /gsd-quick commit (D-16)
expected: `probe:` lines with `git log --oneline main..<branch>` and `git diff --stat main...<branch>`
result: pass after seeding — run 1: `/gsd-quick` did not run (target had no ROADMAP.md, `roadmap_exists=false`, agent-reported); filed docs/tech_debt/active/2026-11-10-gsd-quick-needs-target-roadmap.md. Run 2 (target seeded with `.planning/` and `commit_docs: false`): `/gsd-quick` ran and left its `.planning/quick/261110-5vq-*/{PLAN,SUMMARY,VERIFICATION}.md` untracked; the only task commit was `61dbf56 docs: add HELLO.md`, `files_changed=['HELLO.md']`. The leftovers step then committed the untracked files; see Gaps.

### 5. cost_usd against hand-summed transcript usage (D-13)
expected: task `cost_usd` matches the hand-summed transcript usage priced with `CF_SMOKE_PRICES`
result: issue (minor) — run 1: `cost_usd=0.899542` vs `hand_summed_usd=0.8995`, match. Run 2: `cost_usd=2.898487` vs `hand_summed_usd=2.9357` (claude-opus-5-5 2.3507 + claude-sonnet-5-5 0.5849), the tick figure is 1.3% lower. The smoke only prints the pair, so it passed. Cause not determined (the hand sum covers every transcript since the test started, so a non-task call could be in it). Notional USD from subscription tokens, 10 runs each.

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

- Test 5: run 2 cost differs from the hand sum by 1.3%. Needs a look at which transcript records the hand sum counts that the tick does not.
- Seen in both runs, not a UAT item: the leftovers commit (`git add -A`) swept untracked agent files onto the task branch, the first verify_review failed on it, and the pipeline converged only because the implementer reset the branch and deleted the worktree files itself. Run 1: `.planning/T-0001/{SPEC,PLAN}.md`; run 2: `.code-factory/T-0001/{spec,plan}.md` and `.planning/quick/...`. Each task pays one extra implement and verify_review cycle. docs/tech_debt/active/2026-11-10-publish-commits-unverified-leftovers.md
- Test 4 decision still open for real targets without a ROADMAP.md (debt file above); the smoke repo is now seeded.
