---
phase: 01-lifecycle-rewrite
reviewed: 2026-11-09T00:00:00Z
depth: standard
files_reviewed: 26
files_reviewed_list:
  - pyproject.toml
  - src/code_factory/cli.py
  - src/code_factory/default_pipeline.yaml
  - src/code_factory/lifecycle.py
  - src/code_factory/models.py
  - src/code_factory/operations.py
  - src/code_factory/pipeline.py
  - src/code_factory/prompts/discuss.md
  - src/code_factory/prompts/implement.md
  - src/code_factory/prompts/plan.md
  - src/code_factory/prompts/verify_review.md
  - src/code_factory/reports.py
  - src/code_factory/status.py
  - src/code_factory/task_store.py
  - tests/factories.py
  - tests/test_architecture.py
  - tests/test_cli.py
  - tests/test_dispatch.py
  - tests/test_lifecycle.py
  - tests/test_lifecycle_command.py
  - tests/test_models.py
  - tests/test_operator_commands.py
  - tests/test_pipeline.py
  - tests/test_reports.py
  - tests/test_show_and_tick.py
  - tests/test_task_store.py
findings:
  critical: 0
  warning: 11
  info: 7
  total: 18
status: issues_found
---

# Phase 01: Code Review Report

**Depth:** standard. **Status:** issues_found.
**Provenance:** produced by the gsd-code-reviewer subagent from reading code; `make verify` passes (625 tests). The reviewer could not run an invalid-UTF-8 probe, so WR-01 is from reading code. Findings are unverified claims until reproduced.

## Summary

- Boundaries hold. `lifecycle.py` stays pure and imports only `models` and `status`. Only `status.py` and `lifecycle.py` name statuses. The pipeline YAML is the only place that names stages. Path traversal is blocked by the `PromptName`, `TASK_ID_PATTERN` and slug regexes. YAML is read with `safe_load`.
- Failure isolation is the main weakness. One bad `task.yaml` can crash the whole store.
- Gaps against two project invariants. Stage-run events carry no lease id, so replay-safety depends on the runner. The shipped prompts hardcode stage names and point agents at a CLI command that does not exist.
- No structural findings were provided.

## Warnings

### WR-01: invalid-UTF-8 `task.yaml` or `factory.yaml` crashes the store instead of becoming a per-task load error

**File:** `src/code_factory/task_store.py:131` (also `:259`, `src/code_factory/pipeline.py:81`)
**Issue:**
- `read_task` catches `OSError`, `YAMLError` and `ValidationError`, but not `UnicodeDecodeError`. That is a `ValueError`, so it escapes.
- `load_tasks`, and therefore `status` and `tick`, die with a traceback because of one corrupt task. L22 promises per-task load errors.
- `read_pinned_pipeline` already handles `UnicodeDecodeError`, and `tests/test_task_store.py:512` tests it for `pipeline.yaml` only.
- `load_config` has the same hole. `read_prompt` does too, for a bad file in `templates/`.

**Fix:** In `read_task`, add `except UnicodeDecodeError as error: raise TaskUnreadableError(task_dir, f"{TASK_FILE} is not valid UTF-8") from error`. Do the same in `load_config` (as `ConfigError`) and in the template read. Add a `task.yaml` test with `b"\xff\xfe\x00"`.

### WR-02: events carry no run id, so stale or duplicate run results are accepted

**File:** `src/code_factory/lifecycle.py:226-262`
**Issue:**
- `RunFailed` and `StageDone` are legal whenever status is `RUNNING`, without checking which run they belong to.
- `RunFailed` leaves the task `RUNNING` with `run=None`, so a replayed or late `RunFailed` is legal again and double-counts a failure. The task can reach `FAILED` early.
- A late `StageDone` from the old run can also be applied to the relaunched run.
- This breaks the invariant that re-running `tick` after a crash must not lose or double-apply a result.

**Fix:** Add `run_id: str` to `StageDone` and `RunFailed`. In `_stage_done` and `_run_failed`, call `_illegal` unless `task.run is not None and task.run.id == event.run_id`. After a relaunch, the new `Dispatch` sets the lease and so becomes the only accepted run. If the "running with no lease, relaunch in place" design is meant to accept a result without a lease, make it explicit and test the replay case.

### WR-03: WIP cap blocks in-progress rework of the capped stage

**File:** `src/code_factory/lifecycle.py:442`
**Issue:**
- `_slot_reason` returns `WIP_CAP` for every queued task at the capped stage, including a task bounced back by `on_fail` (`verify_cmd` or `verify_review` fail to `implement`) or `on_reject`.
- Those tasks are already past the cap. They stall behind human reviews until a review slot frees.
- L22 says "stages already past it continue".

**Fix:** Apply the cap only to tasks entering the stage for the first time. Examples: only when the task has no `stage_attempts` entry, or add an explicit "entering" flag. Alternatively document that the stall is intended, and add a test either way.

### WR-04: `on_fail` and `on_reject` may name a later stage

**File:** `src/code_factory/pipeline.py:200-202`
**Issue:**
- The check only verifies that the target exists.
- A forward `on_fail` or `on_reject` jumps to a stage whose `consumes` artifacts were never produced. The runner would then render a prompt or pick up artifacts that do not exist.
- `on_reject` on a stage with no gate is accepted and silently ignored.

**Fix:** Require the target's index to be less than or equal to the current stage's. Flag `on_reject` when `gate is GateMode.NONE`.

### WR-05: shipped prompts hardcode stage names and call a command that does not exist

**File:** `src/code_factory/prompts/discuss.md:39`, `plan.md:43`, `implement.md:43`, `verify_review.md:48`
**Issue:**
- Each prompt ends with `code-factory report $task <stage> --file ...`, with a literal stage id.
- `cli.py` has no `report` subcommand, so agents are told to run something that will fail.
- A user who renames a stage in a `lifecycle:` override and keeps the shipped prompt gets the wrong stage id. That defeats "only the pipeline names stages". The AST guard scans only `.py` files, so it cannot catch this.

**Fix:** Add a `$stage` builtin to `BUILTIN_PLACEHOLDERS` and use `report $task $stage`. Either add the `report` command in the phase that owns it, or note in the prompts that it is not yet implemented.

### WR-06: reject notes may never reach the stage they send the task back to

**File:** `src/code_factory/operations.py:201-204`, `src/code_factory/default_pipeline.yaml:31-34,58-62`
**Issue:**
- `reject` appends its notes to `brief.md`.
- The default `review` stage routes `on_reject` to `implement`, and `implement` consumes only `[spec, plan]`, not `brief`.
- Unless the runner builds `$feedback` from the brief (unverified), reviewer notes reach no one.

**Fix:** Pick one of two. Make `implement` consume `brief`, or store reject notes as a named feedback artifact and wire it to `$feedback`. Add a test that a reject at `review` is visible in the rendered `implement` prompt context.

### WR-07: pinned-pipeline re-validation depends on the installed pydantic version

**File:** `src/code_factory/pipeline.py:132`, `:324-332`
**Issue:**
- `field_name_message` uses `hasattr(BaseModel, name)`, and `parse_pinned` re-runs the full `check_pipeline` on every load.
- A pydantic upgrade that adds a `BaseModel` attribute named like a user field (for example `schema_json`, or a future name) makes in-flight tasks unreadable.
- That contradicts the L22 rule that a package upgrade does not change tasks in flight.

**Fix:** Pin the forbidden names in a constant frozenset checked at creation time. On load of a pinned pipeline, only validate the schema (`Pipeline.model_validate`) and the cross-stage consistency that does not depend on library versions.

### WR-08: non-ASCII titles are rejected with a misleading error

**File:** `src/code_factory/operations.py:83-88`, `:41`
**Issue:**
- `NON_SLUG_RUN` strips everything outside `[a-z0-9]`.
- A title such as "Исправить баг" has letters but yields an empty slug, so it raises "needs at least one letter or digit".

**Fix:** Say "needs at least one ASCII letter or digit". Better, fall back to a slug derived from the task id, such as `task`, instead of failing.

### WR-09: reject notes are written before the transition is saved

**File:** `src/code_factory/operations.py:201-204`
**Issue:**
- `append_brief_notes` runs before `save_transition`.
- If the save fails (disk full, I/O error), the notes stay in `brief.md` and the state is unchanged. The operator's retry appends the notes again.
- AGENTS.md requires a rollback path on anything touching task state.

**Fix:** Save the transition first, then append the notes. Or make the append idempotent, keyed by the journal timestamp and heading. Or roll back on failure.

### WR-10: one blank or partial journal line makes `show` fail permanently

**File:** `src/code_factory/task_store.py:201-208`
**Issue:**
- `parse_journal` validates every line, including empty ones.
- A crash during `append_journal_line` leaves a partial line. The next append then glues onto it.
- `show` raises `TaskUnreadableError` from then on.

**Fix:** Skip empty lines. Treat only a final partial line as recoverable by ignoring it and noting it. Test blank and truncated journals.

### WR-11: the auto-gate comparison hardcodes "lower is better ambiguity"

**File:** `src/code_factory/lifecycle.py:193`, `:45-46`
**Issue:**
- `gate_value <= max_ambiguity` is applied to any `gate_field`, and the threshold is named `max_ambiguity`.
- A pipeline gating on a "score" or "coverage" field gets a silently inverted meaning.
- `pipeline.py` accepts any numeric field.

**Fix:** Restrict `gate_field` validation to fields documented as "lower is better". Or add a `gate_threshold` and a direction to `StageSpec`, and rename the event field to `gate_max`.

## Info

### IN-01: `last_error` is never cleared on success

**File:** `src/code_factory/lifecycle.py:160-165`
**Issue:** After fail, retry, then success, the task keeps its stale `last_error` through to `done`. `status --json` then shows an error on a healthy task.
**Fix:** Pass `last_error=None` in `_advance`. Update the table cases that care.

### IN-02: the status guard can be bypassed by aliasing

**File:** `tests/test_architecture.py:89-93`
**Issue:** `is_status_enum_access` matches only the names `Status` and `.Status`. `from code_factory.status import Status as S` then `S.DONE` passes the scan.
**Fix:** Also flag `ImportFrom` of `Status` with an alias, or ban `asname` on that import.

### IN-03: `Optional.__getitem__` and `Literal.__getitem__` are indirection for no gain

**File:** `src/code_factory/reports.py:49`, `:59`
**Issue:** The `typing` special forms are called through dunder methods.
**Fix:** Use `Literal[*spec.values]` and `annotation | None` behind a cast. Or keep them and add a one-line comment explaining why.

### IN-04: config numbers have no bounds

**File:** `src/code_factory/models.py:195-199`
**Issue:**
- `max_attempts_per_stage`, `stall_timeout_minutes`, `BackoffConfig` and `BudgetConfig` have no `ge` constraints.
- `max_attempts_per_stage: 0` means the first failure always ends the task.
- Negative budgets and timeouts are accepted.

**Fix:** Use `PositiveInt` for the attempt and timeout fields, `Field(ge=0)` or `gt=0` for the money and seconds fields, and require `max_seconds >= base_seconds`.

### IN-05: atomic writes reset the file mode to 0600

**File:** `src/code_factory/task_store.py:108-111`
**Issue:** `tempfile.mkstemp` creates the file with mode 0600, and `replace` gives that mode to `task.yaml`, `pipeline.yaml` and `factory.yaml`. This may surprise a container or user mismatch in the Docker setup.
**Fix:** `os.fchmod(fd, 0o644)`, or copy the mode of the previous target.

### IN-06: bad input raises a bare pydantic `ValidationError`, and a tick with no tasks prints a blank line

**File:** `src/code_factory/operations.py:96-98`, `:127`; `src/code_factory/cli.py:250`
**Issue:**
- `Operations.init("")` and `add(priority=0)` raise a bare `ValidationError`. `main` does not catch it, so the user gets a traceback.
- `tick` with no tasks prints an empty line.

**Fix:** Catch `ValidationError` in `main`, or validate in `Operations` and raise `InvalidInputError`. Print only when there are lines.

### IN-07: runtime error messages carry internal decision ids

**File:** `src/code_factory/models.py:99`, `:104`
**Issue:** `ResumeStatusError` and `StagePresenceError` embed "(L16 D-04)" and "(L22)" in text an operator can see.
**Fix:** Remove the ids from the messages. Keep them in code comments only where a non-obvious "why" needs them.

---

_Reviewed: 2026-11-09_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
