---
phase: 05-dogfood
plan: 05
subsystem: measurement
tags: [stats, scoring, export, replay-fixture, journal-facts, import-linter]
requires:
  - phase: 05-dogfood
    provides: 05-04 journal facts (failure, diff, models, runner_sha), 05-03 stage names, L28 open
provides:
  - code-factory stats [--json]: read-only per-stage and per-task report, unreadable tasks, recurring-failure flag
  - code-factory export <id>: replay fixture under <tasks_dir>/fixtures/<id>/
  - scoring (RunScore, TaskOutcome, ReplayFixture, pipeline and prompt hashes) and stats (StageStats, RecurringFailure, StatsReport), both pure
  - lifecycle journal predicates starts_run, ends_run, is_final_entry, enters_pr_gate
  - StatsConfig / FactoryConfig.stats.flag_after (default 3)
  - TaskStore.read_all_artifacts, write_fixture, FIXTURES_DIR, FIXTURE_NAME_PATTERN
  - L28 groups "Stats (D-16, D-18)" and "Export (D-17)"
affects: [05-06]
tech-stack:
  added: []
  patterns: [frozen pydantic records so --json and fixture.json are model_dump_json, run boundaries from lifecycle predicates over journal lines, name-checked fixture writer with the completeness marker written last]
key-files:
  created:
    - src/code_factory/scoring.py
    - src/code_factory/stats.py
    - tests/journals.py
    - tests/test_scoring.py
    - tests/test_stats.py
    - tests/test_stats_command.py
    - tests/test_export_command.py
  modified:
    - src/code_factory/lifecycle.py
    - src/code_factory/models.py
    - src/code_factory/operations.py
    - src/code_factory/task_store.py
    - src/code_factory/cli.py
    - pyproject.toml
    - tests/test_lifecycle.py
    - tests/test_models.py
    - tests/test_task_store.py
    - docs/design/v0.md
    - docs/architecture/overview.md
    - docs/architecture/decision_log.md
key-decisions:
  - "D-16: stats is read-only and pure (scoring derives per task, stats aggregates), text plus --json, no tick lock; recurring flag = same (stage, failure kind) in >= stats.flag_after distinct tasks, printed only"
  - "D-12/D-18: pipeline hash and prompt hash are computed on read from the pinned pipeline, never stored"
  - "D-17: fixture in the task store, finished tasks only (lifecycle.is_finished = done or cancelled), fixture.json written last, byte-identical on rewrite"
requirements-completed: [DOG-06, DOG-07]
status: complete
completed: 2026-11-11
actuals:
  tokens: 24000
  tasks: 3
  commits: 3
---

# Phase 5 Plan 5: Stats and export Summary

`code-factory stats` reports runs, fail rate, failure kinds, cycle time, time to PR and cost per stage and per task from the journal facts (text or `--json`), flags a (stage, failure kind) pair seen in at least `stats.flag_after` distinct tasks, and `code-factory export <id>` saves a finished task as a replay fixture under `<tasks_dir>/fixtures/<id>/`; both are read-only over task state.

## Tasks

1. Tracer, read-only stats: `d71bb82`. Four `lifecycle` predicates, `scoring` and `stats` modules, `Operations.stats`, the `stats` command, import contract "scoring and stats are pure", ARCH-02 and core lists, v0 sections 10 and 13, overview, L28 "Stats" group.
2. Recurring-failure flag: `e62b6fd`. `StatsConfig`, `FactoryConfig.stats`, `recurring_failures`, `StatsReport.flag_after` and `recurring`, text section, v0 section 9 sample, L28 flag rule.
3. Export: `b316efa`. `ReplayFixture`, `replay_fixture`, `TaskStore.read_all_artifacts` and `write_fixture`, `TaskNotFinishedError`, `Operations.export`, the `export` command, v0 sections 5 and 10, overview, L28 "Export" group.

## Planner choices (as built)

- Two pure modules; records are frozen pydantic models so `--json` and `fixture.json` are `model_dump_json`. `scoring` imports `lifecycle` only for the predicates; no status or stage literal in any new `src` module (AST guard passes).
- Run boundaries: `starts_run` is a queued-to-running line; `ends_run` is a line with a `run_id` whose target is neither running nor held, so a hold and resume inside a run stays one run. Scoring pairs an end line with the open start by `run_id` and treats each start line as a new run, because `retry` resets the attempt counter and a run id such as `implement:1` can repeat.
- Lines with no `run_id` (a `setup_failed` or `budget_exceeded` from queued, an operator reject at a gate) are not runs. They do not enter stage fail rates or the recurring flag; an operator reject still counts in `human_rejects` through `failure: human_rejected`.
- Stage rows follow first appearance across tasks sorted by id. A stage with only in-flight runs gets a zero row (0 runs, 0% rate), not a hidden one. `failures` is ordered by count then kind.
- Text layout: padded columns, headers `stages`, `tasks`, `unreadable tasks`, `recurring failures (same stage and kind in >= N tasks)`, each printed even when empty. The failed-runs column is headed `fails` because the AST guard forbids the bare string for a status name outside `lifecycle`.
- Unreadable entries are `<dir name>: <message>` for a task that did not load and `<task id>: <detail>` for an unreadable journal; the other tasks still aggregate.
- Logging: `stats computed` and `fixture written` at INFO, `task skipped by stats` at WARNING. The structured log goes to stderr, so tests no longer assert an empty stderr.
- Export: `write_fixture` resolves the task id through `_task_dir` first, checks every name against `FIXTURE_NAME_PATTERN` before any write, writes atomically per file and the caller puts `fixture.json` last. A crash mid-export leaves a fixture without `fixture.json`; a rerun rewrites everything.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Column header vs AST status guard**
- **Found during:** Task 1 (`make verify`)
- **Issue:** the header string for failed runs equalled a status name, which `tests/test_architecture.py` forbids outside `lifecycle`.
- **Fix:** header renamed `fails`.
- **Commit:** `d71bb82`

**2. [Rule 3 - Blocking] Test helper file outside the plan list**
- `tests/journals.py` (journal line builders shared by five test files) was added; the plan did not list it. Test-only.
- **Commit:** `d71bb82`

### Plan inconsistency resolved (not a code bug)

**3. Export of a `failed` task.** The Task 3 behavior says "a failed and a cancelled task export too", while the same task's action says refuse unless `lifecycle.is_finished` (done or cancelled), and the objective, DOG-07 and the must-have say "finished". These cannot both hold, because `failed` is not in `FINISHED_STATUSES` and `retry` reopens it. I took the stricter finished-only reading: a failed task exits 1 naming `<stage>:failed`; a cancelled or done task exports. Recorded in L28 "Export" as a planner choice with the reversal (widen the check). If the operator wants failure fixtures, it is a one-line change plus the test `test_a_failed_task_can_still_be_retried_so_it_is_not_finished_and_names_its_position`.

Otherwise the plan ran as written. No new dependency (`hashlib`, `json` are stdlib).

## Verification

- `make verify`: `2144 passed, 6 deselected in 237.57s (0:03:57)`, exit 0 (ruff, format, mypy strict, import-linter 14 contracts kept, marker scan clean). The pre-commit hook re-ran `make verify` on all three task commits.
- Acceptance greps: scoring 4 `def` lines (run_scores, task_outcome, pipeline_hash, prompt_hash); stats 2 (`stats_report`, `stage_stats`); lifecycle 4 predicates; `scoring and stats are pure` 1 line in pyproject; `flag_after: PositiveInt = 3` 1 line; `ReplayFixture` and `replay_fixture` 2 lines; `uv run code-factory stats --help` lists `--json`.
- Threat T-05-05-01: `scoring` and `stats` are barred from the store by import-linter; snapshot tests show `stats` leaves the whole store byte-identical and `export` changes nothing outside `fixtures/`. T-05-05-02: bad-name and unknown-id tests show nothing is created under `fixtures/`. T-05-05-03: corrupt journal and corrupt `task.yaml` tests show the rest still aggregates. T-05-05-05: a test shows a flag adds no file to the store.

## Tracer feedback gate

Self-approved per the orchestrator instruction: the tracer's own verify (stats command, scoring, stats, lifecycle and architecture tests, `lint-imports`, `make verify`) passed before Tasks 2 and 3.

## Unverified

- Nothing here needs live T3, Docker or network. `stats` and `export` run on real dogfood tasks only in plan 05-06; until then they are proven on seeded journals and the fake rig.
- Time to PR assumes the first waiting line at a `publish_pr` stage is the PR gate; a real run that publishes, is rejected and republishes keeps the first one (by design), not yet seen live.

## Debt and ideas filed

None.

## Known Stubs

None.

## Threat Flags

None beyond the plan's register. `export` is the first command that writes under the task store root outside a task dir; it is limited to `fixtures/<task-id>/` and the name check.

## Self-Check: PASSED

Commits `d71bb82`, `e62b6fd`, `b316efa` exist; `src/code_factory/scoring.py`, `src/code_factory/stats.py`, `tests/test_stats_command.py`, `tests/test_export_command.py` present.
