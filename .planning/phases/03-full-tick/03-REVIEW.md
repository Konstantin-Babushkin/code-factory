---
phase: 03-full-tick
reviewed: 2026-11-10T00:36:00Z
depth: standard
files_reviewed: 30
files_reviewed_list:
  - pyproject.toml
  - src/code_factory/clients/claude_usage.py
  - src/code_factory/clients/git.py
  - src/code_factory/clients/gsd.py
  - src/code_factory/clients/t3.py
  - src/code_factory/cli.py
  - src/code_factory/default_pipeline.yaml
  - src/code_factory/health.py
  - src/code_factory/lifecycle.py
  - src/code_factory/models.py
  - src/code_factory/operations.py
  - src/code_factory/pipeline.py
  - src/code_factory/ports.py
  - src/code_factory/process.py
  - src/code_factory/prompts/discuss.md
  - src/code_factory/prompts/implement.md
  - src/code_factory/prompts/plan.md
  - src/code_factory/prompts/pr_body.md
  - src/code_factory/prompts/verify_review.md
  - src/code_factory/render.py
  - src/code_factory/reports.py
  - src/code_factory/stages/agent.py
  - src/code_factory/stages/agent_run.py
  - src/code_factory/stages/command.py
  - src/code_factory/stages/__init__.py
  - src/code_factory/stages/publish_pr.py
  - src/code_factory/stages/rebase.py
  - src/code_factory/stages/registry.py
  - src/code_factory/stages/worktree.py
  - src/code_factory/task_store.py
  - src/code_factory/tick.py
findings:
  critical: 2
  warning: 12
  info: 6
  total: 20
status: issues_found
---

# Phase 3: Code Review Report

**Reviewed:** 2026-11-10T00:36:00Z
**Depth:** standard
**Files Reviewed:** 30 (the CLAUDE.md brief was read as context, not counted)
**Status:** issues_found

## Summary

The lifecycle core (`lifecycle.py`, `health.py`, `reports.py`, `pipeline.py`) is clean and well factored. The main weaknesses are at the edges of `tick.py`. Failure isolation is incomplete: one task's unexpected exception aborts the whole tick, and the same task then re-raises on every later tick. Cost accounting fails closed on data the factory does not own. Several crash windows around poll-time side effects are not replay-safe.

Report path containment is sound. It resolves symlinks and then compares with `is_relative_to` against resolved worktree roots. `copy_into_run` rejects separators. Child environments for git, t3 and the command wrapper are allow-listed, so secrets do not leak into them.

Fallow structural findings: none were provided.

## Critical Issues

### CR-01: A bare `AgentIDEError` (or any exception outside the two tuples) is a poison pill that halts the whole conveyor

**File:** `src/code_factory/tick.py:76-83, 628-639, 511-538` (raisers: `src/code_factory/clients/t3.py:152, 187, 205, 221, 234`)
**Issue:** `_attempt` catches only `TRANSIENT_ERRORS` (`AgentIDEUnavailable`, `AgentIDEOutcomeUnknown`) and `PERMANENT_RUN_ERRORS` (which has `ThreadNotFound` but not the `AgentIDEError` base). `T3Client` raises plain `AgentIDEError` for:
- any non-zero `t3` exit with an unrecognised stderr;
- "unexpected output shape";
- "unknown thread status".

All of these reach `_reconcile`, `_start` and `_prepare` (via `read_baseline` -> `ide.show`) uncaught. Nothing in `_run_locked` isolates tasks, so the exception unwinds `Tick.run()`.

The task is left RUNNING with `sent_at=None` (dispatch) or RUNNING in poll. The next tick hits the same task first (sorted order) and raises the same exception. Result:
- Every other task is starved, including the reconcile of tasks after it in sort order.
- No failure is recorded, no `stage_attempts` increment, and no alert is sent.
- The loop is unbounded. This violates the "bounded retries persisted on the task" invariant.

`_thread_on_branch` makes it worse. It calls `show()` on up to 50 unrelated project threads. One thread with a status t3 adds later (for example "archived") makes `find_thread` raise for every task.

Any other non-listed exception has the same effect: `OSError` from the store, `TaskUnreadableError` from `read_brief`, `IllegalTransitionError` from `_save_progress`, or `StageSetupError` raised from `_gate_value`.

No test covers a generic `AgentIDEError` through `tick`.

**Fix:** Treat an unrecognised `AgentIDEError` as a permanent run error for that task, and isolate each task in the loops:
```python
PERMANENT_RUN_ERRORS = (
    AgentIDEError,  # after TRANSIENT_ERRORS in the except order, so subclasses stay transient
    SourceControlError,
    CodeHostError,
    ProcessStartError,
    StageSetupError,
)
```
In `_run_locked`, wrap the per-task reconcile and dispatch bodies in `try/except Exception`. The handler logs `task_id` with `logger.exception`. It applies `RunFailed` (counted, backed off) when a lease exists, and leaves the other tasks running. In `_prepare`, the same classification applies to `AgentIDEError` coming from `executor.prepare`.

### CR-02: Zero-token `<synthetic>` transcript records make `UnpricedModelError` refuse every tick

**File:** `src/code_factory/clients/claude_usage.py:61-85, 115-126`, `src/code_factory/health.py:85-89`, `src/code_factory/tick.py:313-327`
**Issue:** `usage_since(day_start)` scans every transcript under `~/.claude/projects`, not just the factory's. Claude Code writes assistant records with `"model": "<synthetic>"` and an all-zero `usage` block. I confirmed this in `~/.claude/projects/-tmp-t3code-claude-title-*/…jsonl` on this machine, for example `"model":"<synthetic>"` with `input_tokens: 0, output_tokens: 0`.

`_parse_line` keeps these records. `run_cost_usd` then raises `UnpricedModelError` because `"<synthetic>"` is not in `config.prices`. `_spend_snapshot` converts that into `CostUnknownError`, which refuses the whole tick before any reconcile or dispatch, on any day such a record exists. Nothing in `src` or `tests` mentions `synthetic`.

A related failure: any assistant line anywhere on the host with `usage` but a missing `timestamp`, or with a partial `usage` object, raises `UsageFormatError`. That also refuses every tick until the file ages out of the window. Factory liveness is therefore coupled to transcripts the factory does not own.

**Fix:** Drop records that carry no cost before pricing, and make unpriced-model detection ignore zero-token usages:
```python
# claude_usage._parse_line, after building TokenUsage
if (
    usage.input_tokens
    + usage.output_tokens
    + usage.cache_creation_input_tokens
    + usage.cache_read_input_tokens
    == 0
):
    return None

# health.run_cost_usd
priced_only = [
    u
    for u in usages
    if u.input_tokens or u.output_tokens or u.cache_write_tokens or u.cache_read_tokens
]
```
Also decide explicitly whether a malformed foreign transcript line should refuse the tick. Skipping and counting it, as already done for non-JSON lines, is safer.

## Warnings

### WR-01: A finished or failed run is discarded when the budget check fires before `poll`

**File:** `src/code_factory/tick.py:446-452`
**Issue:** `_reconcile` checks `is_over_task_budget(task.cost_usd + run_cost)` before polling. If the agent has already finished with a valid report and the cost just crossed the limit, the report is thrown away and `executor.cancel` runs. The task goes FAILED with no artifact. For the agent executor, `cancel` is a logged no-op (`agent.py:285`), so the t3 thread keeps running and spending after the task is marked FAILED. Operator `retry` cannot recover: `cost_usd` is never reset, so `_pause_reason` fails the task with TASK_BUDGET on the next tick.
**Fix:** Poll first. If the result is `Finished`, apply it and let the TASK_BUDGET decision stop the next dispatch. Cancel and fail only for `Running`. Log that retry needs a raised `budget_usd.per_task`.

### WR-02: Rebase and poll-time `ide.send` are not replay-safe

**File:** `src/code_factory/stages/rebase.py:117-151`, `src/code_factory/stages/agent.py:270-283`, `src/code_factory/stages/agent_run.py:57-65`
**Issue:** Two problems share one cause.

1. `_settle_turn` calls `continue_rebase` (git side effect) or `abort_rebase` in `poll`, and the lifecycle commit happens afterwards in tick. If the runner dies in between, the next tick sees `rebase_in_progress == False` and returns `RunError(ERROR_REBASE_GONE)`. That counts a failed attempt against `max_attempts_per_stage` for work that actually succeeded.

2. `_retry_or_abort` and `_settle_idle_turn` call `ide.send` and persist the new `agent_run_id` only after poll returns. After a crash, `adopt_latest_run` refuses to adopt because `run.agent_run_id` is not None. `turn_state` then sees `latest_run_id != agent_run_id` and reports NOT_STARTED forever. The run stalls until `stall_timeout_minutes` and fails. The CLAUDE.md invariant says a replayed tick must not lose a result.

**Fix:**
- For the rebase: when `rebase_in_progress` is false, compare `git rev-parse HEAD` against `base_sha` (ancestry check) and report OK if the base is already an ancestor, instead of an error.
- For the sends: let `adopt_latest_run` adopt a newer `latest_run_id` when `run.nudged` is true, or when `rounds` has advanced, using the same baseline mechanism as `send_turn`.

### WR-03: Unbounded silent re-queue when `_prepare` cannot start a stage, and it also consumes dispatch slots

**File:** `src/code_factory/tick.py:503-542`, `src/code_factory/lifecycle.py:557-571`
**Issue:** `StageSetupError` and `ThreadNotFound` (a deleted thread is permanent) from `executor.prepare` or render only log "stage cannot start" and return `None`. Nothing is persisted: no attempt count, no `last_error`, no alert. The task stays QUEUED and retries every tick forever.

`decide_dispatches` has already counted the task in `running_by_stage`. With `max_running` such stuck tasks sorted ahead of healthy ones, the healthy tasks get MAX_RUNNING every tick and never run.

**Fix:** For `ThreadNotFound` and permanent setup errors, apply `RunFailed`-style accounting: persist `last_error`, increment `stage_attempts`, and apply backoff, so `max_attempts` eventually parks the task as FAILED. Keep "wait for the operator" only for explicit config gaps. Even then, persist `last_error` so `status` shows why.

### WR-04: `read_task` does not catch `UnicodeDecodeError`, so one corrupt `task.yaml` aborts every load

**File:** `src/code_factory/task_store.py:166-182`
**Issue:** `read_text(encoding="utf-8")` can raise `UnicodeDecodeError`. It is a `ValueError`, not an `OSError`, so it escapes `read_task`. `read_pinned_pipeline` and `read_task_file` handle it, but `read_task` does not. `load_tasks` only catches `TaskUnreadableError`. A single torn or corrupted `task.yaml` therefore crashes `tick`, `status` and `plan_tick`, instead of being reported as a per-task `TaskLoadError`.
**Fix:** Add `except UnicodeDecodeError as error: raise TaskUnreadableError(task_dir, f"{TASK_FILE} is not valid UTF-8") from error` next to the other handlers.

### WR-05: Destructive git operations use a branch and worktree learned from t3 with no guard

**File:** `src/code_factory/tick.py:415-435`, `src/code_factory/stages/agent_run.py:68-69`, `src/code_factory/lifecycle.py:316`, `src/code_factory/clients/git.py:134-165`
**Issue:** `task.branch` and `task.worktree` are overwritten by `thread_facts(state)` from whatever t3 reports on every poll. They then feed `git push --force-with-lease origin <branch>`, `git branch -D <branch>`, `git push origin --delete <branch>` and `git worktree remove --force <path>`. The only validation is `_ref`, which rejects a leading `-`. If t3 ever reports the base branch (for example before the worktree branch exists, or a differently named branch), the runner force-pushes or deletes `main`. The branch the runner itself chose, `task_branch(task)`, is available and is never compared.
**Fix:** Refuse in `PublishExecutor._targets` and `Tick._clean_up` when `task.branch != f"cf/{task.id}-{task.slug}"`. Do the same in `_release_session` for the verifier branch prefix. Alternatively, stop letting `thread_facts` overwrite a branch that is already set.

### WR-06: `commit_leftovers` runs `git add -A` and pushes unverified content, and prompts steer spec and plan files into the PR

**File:** `src/code_factory/clients/git.py:118-132`, `src/code_factory/stages/publish_pr.py:36`, `src/code_factory/prompts/discuss.md:23-24`, `src/code_factory/prompts/plan.md:25-26`
**Issue:**
- `git add -A` stages everything untracked and not ignored, such as `.env` files, caches and logs, and the publish stage pushes it. It runs after `verify_cmd` and `verify_review`, so the PR can contain a commit nobody verified.
- The discuss and plan prompts tell the agent to write the spec and plan "in the task directory". The agent only sees its worktree. Report validation (`checked_source`) rejects any path outside the worktree. The agent will therefore write `spec.md` or `plan.md` inside the worktree, where `commit_leftovers` commits them into the target repo's PR.

**Fix:**
- Publish should fail or warn if leftovers exist rather than silently committing them. Alternatively, run the leftover commit before `verify_cmd`.
- Name an explicit scratch location in the prompts, for example "a file under `.cf/` in the worktree". Add `.cf/` to the worktree's `info/exclude`, so the files are copied by `copy_into_run` but never committed.

### WR-07: `kill_group` can signal an unrelated process group (PID reuse)

**File:** `src/code_factory/stages/command.py:120-125`, `src/code_factory/process.py:116-123`
**Issue:** `cancel` reads `pid` from the run dir and calls `os.killpg(pid, SIGTERM)` without checking that the process is still the wrapper. It does not even check whether `exit_code` exists, which means the process has already finished. `_reconcile` calls `cancel` on budget exhaustion before `poll`, so a finished command's recycled PID can be hit. In the factory container, PID reuse over days is realistic, and the group could be `t3 serve`.
A narrower related case: `start()` writes `command.started`, spawns, then writes the pid file. A crash between spawn and the pid write leaves an uncancellable orphan that keeps running in the worktree next to the retry.
**Fix:** Skip the kill when `exit_code` exists. Record the process start time (`/proc/<pid>/stat` field 22) next to the pid and compare it before `killpg`. Write the pid file from inside the wrapper (`echo $$ > pid.tmp && mv`) so there is no window.

### WR-08: `find_thread` only scans the first 50 threads, so replay can start a duplicate thread

**File:** `src/code_factory/clients/t3.py:43, 155-158, 247-258`
**Issue:** Replay-safety for `start_thread` and for `AgentIDEOutcomeUnknown` depends on `find_thread` locating the thread by branch. The scan is truncated to `FIND_THREAD_SCAN_LIMIT = 50`. I could not verify the ordering of `t3 thread list`. ASSUMPTION: if it is oldest-first, or the project has more than 50 threads (verifier threads add one per verify run), the lookup silently returns `None` and a second thread is started on a branch that already has one. The fallback loop also runs `show()` on all 50 candidates, one subprocess each, and a single odd thread fails the whole lookup (see CR-01).
**Fix:** Verify the list ordering, or page through all results. Only fall back to `show()` for titles that do not parse, and skip (do not raise on) threads whose `show` fails.

### WR-09: `verify_review` can pass with `outcome: ok` while `goal_met` is false

**File:** `src/code_factory/default_pipeline.yaml:47-58`, `src/code_factory/tick.py:689-708`, `src/code_factory/lifecycle.py:248-259`
**Issue:** The runner trusts `outcome` alone. The verdict schema has `goal_met: bool` and `issues: list[str]`, but nothing ties them to `outcome`. A verifier that returns `outcome: ok, goal_met: false`, or `ok` with non-empty `issues`, advances to the PR gate. This is the cross-model check the whole design relies on, and it is enforced only by prose in the prompt.
**Fix:** Add a model validator on built reports when the stage declares it, or a pipeline-level `pass_when: goal_met`. Simplest: treat a verifier stage whose bool field `goal_met` is false as `FAIL` in `_apply_finished`.

### WR-10: `show` always prints `spec: none` and `verdict: none`

**File:** `src/code_factory/task_store.py:25, 27, 248-255, 477-483`
**Issue:** `read_artifacts` reads `<task_dir>/spec.md` and `runs/*/verdict.json`. Since Phase 3 nothing writes either file. Spec and verdict live in `artifacts/spec.json` and `artifacts/verdict.json`. The operator-facing `code-factory show` therefore hides the spec and the verifier verdict. `read_latest_verdict` also sorts directory names lexicographically, so `"99-x"` outranks `"100-x"`.
**Fix:** Read `read_artifact(task_id, "spec")` and `read_artifact(task_id, "verdict")`, or drop the two constants and the dead reader.

### WR-11: Conflict handling misreads paths and flags legitimate files

**File:** `src/code_factory/clients/git.py:94-96, 195-214`
**Issue:**
1. `_unmerged` uses `git diff --name-only` without `-z`. With the default `core.quotepath`, non-ASCII or special file names come back quoted (`"caf\303\251.txt"`). `worktree / name` then does not exist, `_has_markers` returns False, and the file is treated as resolved. The later `git add -- <quoted>` fails with a pathspec error. `_staged` already uses `-z`, so the two are inconsistent.
2. `continue_rebase` runs `_has_markers` over every staged path, not only unmerged ones. Any file with a line beginning `<<<<<<<` or `>>>>>>>` is reported as an unresolved conflict. Examples are docs about merge conflicts, or this repo's own test fixtures. The rebase then loops until `max_attempts_per_stage` and ends in NEEDS_HUMAN.

**Fix:** Use `-z` in `_unmerged` and split on NUL. Check markers only in paths from `--diff-filter=U`, and also require a `=======` line.

### WR-12: Config numbers are unvalidated

**File:** `src/code_factory/models.py:228-240`
**Issue:** `max_attempts_per_stage`, `stall_timeout_minutes`, `BackoffConfig.base_seconds` and `max_seconds`, and `BudgetConfig.per_task` and `per_day` have no bounds. A typo of `0` or a negative value gives surprising behaviour:
- `max_attempts_per_stage: 0` fails every stage on its first failure.
- `stall_timeout_minutes: 0` stalls every quiet run.
- A negative `base_seconds` produces a `not_before` in the past, which disables backoff.

**Fix:** `Field(ge=1)` on the attempt and timeout fields, `ge=0` on backoff, `gt=0` on budgets.

## Info

### IN-01: Allow-listed JSON log formatter silently drops context

**File:** `src/code_factory/cli.py:46-91`
**Issue:** `JsonLogFormatter` only emits fields in `LOG_FIELDS`. Extras such as `worktree` (`stages/worktree.py:13`), `path` (`agent.py:232`), `base_ref`, `base_sha` (`git.py:80`) and `reason` variants are dropped. "verifier worktree left behind" logs no path, so the reproduce-context rule is not met. `exc_info` is never emitted, so `logger.exception(...)` calls lose their traceback.
**Fix:** Emit every non-standard `record.__dict__` key (with `default=str`) and `exc_info` when present, instead of an allow-list.

### IN-02: Redaction can corrupt text and misses secret shapes

**File:** `src/code_factory/process.py:15, 126-137`
**Issue:** `secret_values` takes any non-empty value of `*_TOKEN/_KEY/_SECRET/_PASSWORD` variables. A short value such as `1` or `a` is replaced throughout prompts, PR bodies and git output. Names such as `*_PAT`, `*_AUTH`, `*_CREDENTIALS` and URLs with embedded passwords are never redacted.
**Fix:** Ignore values shorter than about 8 characters, and extend the suffix list.

### IN-03: `write_file_atomic` in `command.py` duplicates `task_store.write_text_atomic`

**File:** `src/code_factory/stages/command.py:64-67`
**Issue:** The copy has no `fsync` and uses a fixed temp name. `stages` may not import `task_store` (import-linter contract), so the helper belongs in a shared leaf module such as `code_factory/fsutil.py`. The marker, pid and exit files are crash-recovery state and deserve the same durability.

### IN-04: Operator `cancel` and PR-gate `approve` leave processes and worktrees behind

**File:** `src/code_factory/operations.py:287-288`, `src/code_factory/lifecycle.py:367-369, 413-416`
**Issue:** `cancel` on a RUNNING task only clears the lease. The detached command keeps running and the verifier worktree stays. Operator `approve` at the PR gate marks DONE without the worktree and branch cleanup that the merge path performs. A failing `_clean_up` is retried every tick with a log line and no alarm or bound.

### IN-05: Dead and inconsistent bits

**File:** `src/code_factory/models.py:155`, `src/code_factory/stages/command.py:82-88`, `src/code_factory/operations.py:422-427`
**Issue:**
- `Task.verified_base_sha` is never read or written.
- `CommandExecutor.prepare` does not check for a worktree, unlike the other executors. The failure shows up after `Dispatch` and costs an attempt, instead of being refused up front.
- `plan_tick` (the `--dry-run` path) ignores STOP and the budgets that the real tick applies, so the dry-run report can disagree with what a real tick does.

### IN-06: Run directories orphaned by a crash between `create_run_dir` and `Dispatch`

**File:** `src/code_factory/tick.py:516-542`, `src/code_factory/task_store.py:338-349, 381-385`
**Issue:** `prompt.md` is written before the Dispatch commit. A crash in that window leaves a non-empty run dir that `remove_empty_run_dir` never removes. `count_runs`, used for "Cost $cost over $attempts runs" in the PR body, then over-counts. Cosmetic, but the PR text is wrong.

---

_Reviewed: 2026-11-10T00:36:00Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
