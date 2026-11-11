---
phase: 04-watchdog-alerts-and-debt-feeder
plan: 03
subsystem: debt-feeder
tags: [debt-feeder, tick, source-control, git-ls-tree, import-linter, backlog]
status: complete

requires:
  - phase: 04-watchdog-alerts-and-debt-feeder
    provides: lifecycle.is_conveyor_work, tick config, watchdog (plan 04-02)
  - phase: 03-tick-lifecycle
    provides: Tick._run_locked order, tick lock, decide_dispatches feature-first sort
provides:
  - debt feeder inside tick: one debt task from the target backlog on an idle conveyor
  - SourceControl.list_files_at_ref and read_file_at_ref (git ls-tree, git show) with fake and contract tests
  - Task.source (one task per backlog path forever) and DebtFeederConfig keys
  - Effort line in the debt template, v0 sections 5, 7, 9 and 13
affects: [04-05 L26 decision log entry and docs, 04-04 daemon (runs tick, so the feeder)]

actuals:
  tokens: 40000
  tasks: 3
  commits: 3

tech-stack:
  added: []
  patterns:
    - "feeder reads the backlog at the sha fetch_base returns, never the working copy or a ref name"
    - "a feeder failure is logged by tick and never blocks dispatch (same catch rule as _isolated)"
    - "pure parse_item / rank_key / pick_item, I/O only in DebtFeeder behind the SourceControl port"

key-files:
  created:
    - src/code_factory/debt_feeder.py
    - tests/test_debt_feeder.py
    - tests/test_debt_feeder_tracer.py
    - docs/tech_debt/active/2026-11-10-feeder-reads-every-item-each-idle-tick.md
  modified:
    - src/code_factory/models.py
    - src/code_factory/ports.py
    - src/code_factory/clients/git.py
    - src/code_factory/tick.py
    - pyproject.toml
    - tests/fakes.py
    - tests/factories.py
    - tests/test_models.py
    - tests/test_architecture.py
    - tests/test_ports_contract.py
    - tests/test_git_client.py
    - docs/tech_debt/TEMPLATE.md
    - docs/tech_debt/INDEX.md
    - docs/design/v0.md

key-decisions:
  - "Backlog is listed and read at the sha fetch_base returns (FETCH_HEAD), not at origin/<base_ref>"
  - "Feeder runs under the tick lock already held and writes through store.create_task; it never imports operations"
  - "Task.source is a persisted task.yaml field, backward compatible (old files load with None)"
  - "No feed while any task directory is unreadable, and no feed when anything is queued or running"
  - "Pipeline is resolved before git is touched, so an invalid pipeline costs no fetch"

requirements-completed: [DEBT-01, DEBT-02]

duration: 3 task commits, one executor
completed: 2026-11-10
---

# Phase 4 Plan 03: Debt Feeder Summary

An idle conveyor now pulls its next task from the target's tech-debt backlog: `tick` fetches the base, ranks the items under `source_glob` at the fetched sha, creates one `debt` task keyed by the item path forever, and dispatches it in the same tick.

## Tasks

| Task | Commit | What |
|------|--------|------|
| 1 tracer | 058a2c4 | `list_files_at_ref` / `read_file_at_ref` on port, git client and fake; `Task.source`; `DebtFeederConfig` defaults; `DebtFeeder` and the tick hook; import-linter contract; tracer against real git repos |
| 2 | c20b3fa | `parse_item`, `rank_key`, `pick_item`; one task per path forever; skips for unreadable tasks, fetch/list/pipeline failures, unreadable or oversized items; debt filed |
| 3 | 5fdef6c | contract cases in both worlds, real-git cases (unpushed commit, option-like ref, absolute path), `Effort:` in the template, v0 sections 5, 7, 9, 13 |

## Verification

- `make verify` after task 3: 1895 passed, 6 deselected (the pre-commit hook re-ran `make verify` on all three commits and passed). lint-imports: 13 kept, 0 broken.
- Tracer / ROADMAP SC5: `tests/test_debt_feeder_tracer.py::test_tracer_idle_tick_feeds_one_backlog_item_and_dispatches_it` commits an item in a real temp checkout, pushes it to a bare origin, runs `Tick.run` with a real `GitClient`, and asserts T-0001 (kind debt, `source`, title, brief with path and text) is created and in the tick's decisions; the second tick creates no T-0002; a disabled feeder creates nothing.
- Feature-first: `test_a_feature_task_added_after_a_debt_task_is_dispatched_ahead_of_it` (max_running 1).
- Idempotency (D-17): done, failed and cancelled tasks each keep their path out of the feed; an unreadable task directory stops the feed.
- Contract: list by glob (`**` = zero or more directories), read, and missing path pass on `FakeSourceControl` and on real git; the real client needed no change to agree with the fake.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] `missing_path_error()` helper in tests/fakes.py**
- **Issue:** ruff TRY003 rejects `raise SourceControlError("git show", "path not found")` inline in the fake.
- **Fix:** the fake builds the error in a small helper, reused by one test double. **Commit:** 058a2c4

**2. [Rule 3 - Blocking] Invalid-pipeline test uses a stage key matching the config pattern**
- **Issue:** `stage_caps: {no-such-stage: 1}` is refused by config validation before the feeder runs.
- **Fix:** key `no_such_stage` reaches `unknown_config_stage_keys`, which is the PipelineError path. **Commit:** c20b3fa

**3. [Design] Pipeline is resolved before fetch/list (plan listed it after reading items)**
- **Reason:** local and cheap, so an invalid pipeline costs no git calls; behavior is the same (nothing fed, warning).

No other deviations.

## Assumptions Surfaced (operator may overrule)

All taken from the plan:

- Backlog is read at the sha `fetch_base` returns, not at the ref name `origin/<base_ref>` (FETCH_HEAD only, so the ref name is not proven fresh).
- Feeder runs under the tick lock and uses `store.next_task_id()` / `store.create_task` directly; slug comes from its own `debt_slug`.
- Title is the first `# ` heading, else the file stem; brief is `# <title>`, a line naming path, base ref and sha, then the item text; priority 2; journal reason `fed from backlog`.
- No feed while any task directory is unreadable; items over 20000 characters are skipped.
- `Task.source` is persisted: adding it is backward compatible, removing it later would be costly (the model forbids extra keys).

Choices made here: the `debt task created` log reason carries the ranks (`severity must, effort none`); the `debt feed skipped` warning for a failed fetch or list carries git's redacted error text, never item text; a label line matches only at line start (after strip), so `see Severity: must here` does not count.

## Tech debt

Filed: `docs/tech_debt/active/2026-11-10-feeder-reads-every-item-each-idle-tick.md` (nice; INDEX row added). Resolved: none.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-04-03-01: refs go through `_ref`, paths come from `ls-tree` and travel in one `<sha>:<path>` argument, absolute paths are rejected (git client tests). T-04-03-02: reads come from the fetched base only, size cap tested at 20000 and 20001. T-04-03-03: `Task.source` blocks re-feeding for every status, tested for done, failed and cancelled. T-04-03-04: tick `_feed` catch-all tested, AssertionError propagates. T-04-03-05: feeder logs carry `source`, `task_id`, counts and ranks.

## Self-Check: PASSED

Verified present: src/code_factory/debt_feeder.py, tests/test_debt_feeder.py, tests/test_debt_feeder_tracer.py, the tech-debt item and its INDEX row, `Effort:` in the template; commits 058a2c4, c20b3fa, 5fdef6c in `git log`.
