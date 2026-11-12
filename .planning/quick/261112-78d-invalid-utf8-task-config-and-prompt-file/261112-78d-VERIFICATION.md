---
phase: quick-261112-78d
verified: 2026-11-12T00:00:00Z
status: passed
score: 6/6 must-haves verified
behavior_unverified: 0
overrides_applied: 0
---

# Quick Task 261112-78d: Invalid UTF-8 handling Verification Report

**Goal:** invalid UTF-8 in task.yaml, factory.yaml and prompt templates produces clean per-file errors instead of tracebacks (spec T-0008, 10 acceptance checks).
**Commit verified:** b4b1d6d (on top of b9b670e)
**Status:** passed
**Re-verification:** No, initial verification

## Observable Truths

| # | Truth | Status | Evidence |
| - | ----- | ------ | -------- |
| 1 | Corrupt task.yaml: `status`, `status --json`, `tick --dry-run` exit 0, no traceback, good task listed and dispatched | VERIFIED | Spec checks 1, 2, 3 re-run by me. Output matched exactly. `read_task` has an `except UnicodeDecodeError` that raises `TaskUnreadableError` ("task.yaml is not valid UTF-8"). |
| 2 | Corrupt factory.yaml: `code-factory: <path>/factory.yaml: not valid UTF-8`, exit 1, no traceback | VERIFIED | Check 4 matched (exit=1, 0 tracebacks, expected line). `load_config` raises `ConfigError(path, "not valid UTF-8")`. |
| 3 | Corrupt templates/discuss.md: `lifecycle check` and `add` print the stage message and exit 1. `add` creates no task dir. No fallback to the shipped prompt. | VERIFIED | Checks 5 and 7 matched. After the failed `add` there are 2 task dirs, as expected. `read_prompt` returns the first existing override and does not catch the decode error. `build_pipeline` collects it as a `PipelineProblem`. |
| 4 | Corrupt templates/gate.md: `code-factory: pipeline: prompt gate.md is not valid UTF-8`, exit 1 | VERIFIED | Check 6 matched. The gate-note branch of `build_pipeline` appends `PipelineProblem(None, ...)`. |
| 5 | `pytest -k not_utf8` reports 5 passed, 0 failed | VERIFIED | Check 8: exit=0, "5 passed", 0 failed. The four new tests are in b4b1d6d: the task.yaml, factory.yaml, prompt template and gate note cases. |
| 6 | Debt item moved to resolved/ with `Status: resolved`; INDEX row moved | VERIFIED | Check 9: active=1, 1, 1, 0. The INDEX row sits at line 76, below `## Resolved` (line 75). |

**Score:** 6/6 truths verified

## Acceptance Checks (re-run from scripts in the scratchpad)

| Check | Result |
| ----- | ------ |
| 1 status with corrupt task.yaml | PASS (exit=0 / 0 / load error line / 1) |
| 2 tick --dry-run with corrupt task.yaml | PASS (exit=0 / 0 / dispatch line / skip line) |
| 3 status --json | PASS (`['T-0001'] [('task.yaml is not valid UTF-8', 'failed')]`) |
| 4 corrupt factory.yaml | PASS (exit=1 / 0 / TMP/s/factory.yaml line) |
| 5 corrupt discuss.md, lifecycle check | PASS (exit=1 / 0 / stage discuss line) |
| 6 corrupt gate.md, lifecycle check | PASS (exit=1 / 0 / pipeline line) |
| 7 corrupt discuss.md, add | PASS (exit=1 / 0 / stage discuss line / 2 task dirs) |
| 8 pytest -k not_utf8 | PASS (exit=0 / 5 passed / 0) |
| 9 debt item moved | PASS (1 / 1 / 1 / 0, with active=1 meaning absent from active/) |
| 10 make verify | Not re-run. The commit exists, and the pre-commit hook ran `make verify` and passed, per the orchestrator. |

## Required Artifacts and Wiring

| Artifact | Status | Details |
| -------- | ------ | ------- |
| `src/code_factory/task_store.py` | VERIFIED | Two `except UnicodeDecodeError` branches. They sit in the live paths `read_task`, which `load_tasks` calls, and `TaskStore.load_config`. |
| `src/code_factory/pipeline.py` | VERIFIED | Adds `PromptUnreadableError` and `read_prompt_file`. `build_pipeline` converts the error to `PipelineProblem`, so every existing `except PipelineError` caller handles it. |
| `tests/test_task_store.py`, `tests/test_pipeline.py` | VERIFIED | Four new `not_utf8` tests, all passing. |
| `docs/tech_debt/` | VERIFIED | Item moved to resolved/ and the INDEX row moved. |

## Anti-Patterns

No TBD, FIXME or XXX markers in the touched source files. No stubs.

## Notes (non-blocking)

- The debt item's `Resolved in:` field holds the commit subject, not a sha. This matches the other resolved items in the repo, and the sha is unknown before the commit is made.
- `read_prompt_file` also guards shipped package prompts. The spec lists this as a non-goal, but it is harmless and does not change behavior.

## Gaps Summary

None. The phase goal is achieved. Bad UTF-8 in task.yaml, factory.yaml and prompt templates now gives clean per-file errors with no traceback. Other tasks keep loading and dispatching.

---

_Verified: 2026-11-12_
_Verifier: Claude (gsd-verifier)_
