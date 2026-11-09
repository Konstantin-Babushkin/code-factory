---
phase: 03-full-tick
plan: 06
subsystem: stages
tags: [rebase, publish-pr, source-control-port, git, draft-pr, python-3.14]
requires:
  - phase: 03-full-tick
    provides: "StageContext/Started/Running/Finished/RunError, agent_run primitives (03-01, 03-03), RunFacts.pr_state (03-02)"
provides:
  - "ports.SourceControl.fetch_base(worktree, base_ref) -> sha; GitClient raises SourceControlError / PushRejected from the port"
  - "stages/worktree: LEFTOVERS_MESSAGE, commit_leftovers_safely"
  - "stages/rebase: RebaseExecutor(ide, source_control), conflict_message"
  - "stages/publish_pr: PublishExecutor(source_control, code_host_for), REUSABLE_PR_STATES"
  - "tests/gitrepos.py: shared real-git repo fixtures"
affects: [03-08, 03-09, 03-14]
actuals:
  tokens: 60000
  tasks: 3
  commits: 3
tech-stack:
  added: []
  patterns:
    - "executors return lease and facts values; only tick writes task state"
    - "conflict turn reuses send_turn and turn_state; runner evidence (continue_rebase) decides, not an agent report"
    - "publish order: leftovers, push, find before create, PrAlreadyExists treated as found"
key-files:
  created:
    - src/code_factory/stages/worktree.py
    - src/code_factory/stages/rebase.py
    - src/code_factory/stages/publish_pr.py
    - tests/gitrepos.py
    - tests/test_stage_rebase.py
    - tests/test_stage_publish.py
    - docs/tech_debt/active/2026-11-09-pr-body-not-updated-on-republish.md
  modified:
    - src/code_factory/ports.py
    - src/code_factory/clients/git.py
    - tests/fakes.py
    - tests/test_git_client.py
    - tests/test_ports_contract.py
    - tests/test_architecture.py
    - docs/tech_debt/INDEX.md
key-decisions:
  - "Each task is one commit (tests + implementation): the pre-commit hook runs make verify and --no-verify was forbidden for this run, so failing RED commits were impossible"
  - "Rebase and publish validate worktree/thread/branch/checkout in prepare as well as start, because tick catches StageSetupError only from prepare"
  - "Poll of a clean rebase reads the base sha from ctx.task.base_sha (saved by tick from Started.facts); a missing sha is RunError, not a guess"
  - "A turn that ends waiting_for_answer is settled like an idle turn: continue_rebase decides, bounded by the same rounds cap"
  - "If the rebase is no longer in progress when a conflict turn ends (crash after continue or abort), poll returns RunError so the stage re-runs; a fresh rebase onto the same sha is a no-op"
requirements-completed: [STAGE-04, STAGE-02, TICK-05]
coverage:
  - id: D1
    description: "fetch_base returns the fetched sha; git errors are port errors; contract holds on fake and real repos"
    requirement: STAGE-04
    verification:
      - kind: unit
        ref: "tests/test_git_client.py::test_fetch_base_returns_the_sha_the_remote_base_moved_to"
        status: pass
      - kind: unit
        ref: "tests/test_ports_contract.py::test_source_control_push_of_a_stale_lease_is_rejected"
        status: pass
    human_judgment: false
  - id: D2
    description: "rebase: clean without a turn; conflict resolved through the task thread and continued by the runner; bounded rounds then abort to needs_human with the files"
    requirement: STAGE-04
    verification:
      - kind: unit
        ref: "tests/test_stage_rebase.py::test_the_last_round_aborts_the_rebase_and_hands_the_files_to_a_human"
        status: pass
      - kind: integration
        ref: "tests/test_stage_rebase.py::test_real_git_conflict_is_resolved_by_the_agent_and_continued_by_the_runner"
        status: pass
      - kind: integration
        ref: "tests/test_stage_rebase.py::test_real_git_unresolved_conflict_aborts_after_the_rounds_and_keeps_the_branch"
        status: pass
    human_judgment: false
  - id: D3
    description: "publish: push then find-before-create, replay-safe, draft only, facts carry pr_url and pr_state"
    requirement: STAGE-04
    verification:
      - kind: unit
        ref: "tests/test_stage_publish.py::test_starting_twice_pushes_twice_and_opens_one_pr"
        status: pass
      - kind: unit
        ref: "tests/test_stage_publish.py::test_a_pr_created_by_a_racing_run_is_used_by_its_url"
        status: pass
    human_judgment: false
---

# Phase 3 Plan 06: Rebase and publish executors Summary

Rebase executor that hands conflicts to the task's agent (bounded, then abort to a human) and a replay-safe publish executor, both on a completed `SourceControl` port with `fetch_base`.

## Tasks

1. **Source-control port** (a4899e8): `fetch_base`, `GitError` and the client-local `PushRejected` removed in favour of port errors, `FakeSourceControl` records fetches, contract scenarios run on fake and real repos. Shared real-git fixtures moved to `tests/gitrepos.py`.
2. **Rebase executor** (1581c6d): leftovers (skipped while a rebase is in progress), fetch, rebase onto the fetched sha. Conflict: one message to the task thread; when the turn ends the runner calls `continue_rebase`. Conflict again: resend with `rounds + 1`; at the cap `abort_rebase` and `needs_human` with files in `conflicted_files` and `questions`.
3. **Publish executor** (0f23c23): leftovers, `push`, `find_pr` reused when open or changes requested, else `create_draft_pr`; `PrAlreadyExists` treated as found. Stale-body debt item filed.

## Deviations from Plan

**1. [Process] RED commits merged into the GREEN commit.** The plan asks for `--no-verify` RED commits; this run forbids `--no-verify` and the pre-commit hook runs `make verify`. One commit per task holds tests and implementation (same as 03-05).

**2. [Rule 3 - Blocking] Port error message.** The plan wants `str(error)` byte-identical to the old `git <op> failed: <detail>`. `ports.PushRejected` always renders `push failed: ...`, so the client passes `git push: <detail>` as the detail, as the plan's code snippet says. Other operations keep `git <op> failed: <detail>`. No test depends on the push text.

**3. [Rule 3 - Blocking] `tests/test_architecture.py`.** The port-method guard lists the exact `SourceControl` methods; `fetch_base` added to it.

**4. [Rule 3 - Blocking] Shared fixtures.** The rebase and contract tests need the same real-git repos as `test_git_client.py`; moved to `tests/gitrepos.py` (plus `publish_base` to push the moved base to origin, needed because the executor fetches).

## Notes for later plans

- `docs/architecture/decision_log.md` L23 (line ~440) still says `GitError` and `PushRejected` live in `clients/git.py`; 03-14 (L24) should correct it, and log the D-09 refinement (the turn ending, then `continue_rebase`, decides).
- Debt `2026-11-09-git-unmerged-paths-quoted.md` names "when the Phase 3 rebase executor lands" as its trigger. That has now happened; not fixed here (out of plan scope). It matters now: a non-ASCII conflicted file name is passed to the agent quoted.
- Tick (03-08) must save `Started.facts.base_sha` into `task.base_sha`; the rebase poll reads it from there. Clean rebase has no agent turn, so its first poll finishes it.

## Known Stubs

None.

## Debt filed

`docs/tech_debt/active/2026-11-09-pr-body-not-updated-on-republish.md` (must; indexed).

## Threat Flags

None. Publish pushes only the task branch with `--force-with-lease`; no merge or base push exists in any port (T-03-06-01).

## Verification

`make verify`: 1260 passed, 4 deselected. Rebase tests: 22 (3 real git); publish tests: 17.

## Self-Check: PASSED

Files and commits a4899e8, 1581c6d, 0f23c23 verified present.
