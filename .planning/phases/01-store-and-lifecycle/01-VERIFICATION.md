---
phase: 01-store-and-lifecycle
verified: 2026-11-06T08:30:00Z
status: passed
score: 5/5 roadmap success criteria verified; 27/27 requirements satisfied in code
behavior_unverified: 0
overrides_applied: 0
gaps: []
warnings:
  - "tick --dry-run recreates an absent .tick.lock (src/code_factory/task_store.py:170, lock_path.open('a')), so the store is not byte-identical in that one edge case (lock file deleted by hand)"
  - "show on a hand-corrupted journal.jsonl or a missing brief.md exits 1 with a raw traceback, not a clear error (src/code_factory/task_store.py:229 read_journal, :250 read_artifacts; cli.py:275 catches only StoreError/InvalidInputError/IllegalTransitionError)"
  - "REQUIREMENTS.md (OPS-04..10, OBS-01 unchecked / Pending) and ROADMAP.md (01-04 unchecked, '3/4 plans executed') still show plan 01-04 as open although it landed"
---

# Phase 1: Store and Lifecycle Verification Report

**Phase Goal:** The operator can queue, inspect and steer tasks through a CLI backed by a typed, crash-safe file store and a pure, table-tested lifecycle policy, with no agent, T3, git, GitHub or Telegram involved.
**Verified:** 2026-11-06, main @ 730f96f
**Status:** passed (3 warnings, 0 blockers)
**Re-verification:** No, initial verification

## Gate

`make verify` (exit 0), result lines:

```
All checks passed!                      (ruff check)
56 files already formatted              (ruff format --check)
Success: no issues found in 15 source files   (mypy strict)
App does not import tests KEPT
lifecycle imports no code_factory module but models (ARCH-01) KEPT
phase-1 core makes no subprocess or network calls (ARCH-02) KEPT
Contracts: 3 kept, 0 broken.
============================= 663 passed in 13.92s =============================
```

`check-markers` (fake-done scan) is part of the `verify` target (Makefile:9) and passed. `grep TODO|FIXME|XXX|TBD|HACK src tests` returned nothing. `git status` clean before and after verification.

## Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | `init`, `add`, `status [--json]`, `show` work; new task is `queued` with brief, priority, gate; `status --json` is stable JSON | VERIFIED | CLI round trip below. `init` wrote factory.yaml; `add "Fix the login bug!" --brief b.md --priority 1 --gate auto` printed `T-0001 queued Fix the login bug!`; `status --json` parsed with `json.load`, top-level keys `['tasks','errors']`, fixed per-task field set (cli.py:107-127); `show T-0001` printed record, brief, `spec: none`, `verdict: none`, journal. Schema pinned by `test_status_json_schema_is_stable` (tests/test_cli.py:290). |
| 2 | `approve`/`reject --notes`/`hold`/`resume`/`cancel` each atomically rewrite task.yaml and append exactly one journal line; illegal command exits nonzero and changes nothing | VERIFIED | hold/resume/cancel run live: journal went 1 -> 2 (hold) -> 3 (resume), 1 -> 2 (cancel); one line per command. Illegal cases (hold on held, approve/reject/resume on queued, cancel/hold on cancelled, unknown id, `../x`, reject without --notes, plain `tick`) all exited 1 or 2 and sha256 of the whole store was identical before/after. approve/reject (all three variants) verified by tests/test_operator_commands.py:39,55,72,85 (fixtures place tasks in awaiting_approval / awaiting_review) and `test_refused_command_changes_nothing` (:186). |
| 3 | Malformed task.yaml is an explicit per-task error in `status` while others load; interrupted write keeps previous task.yaml; second `.tick.lock` holder refused | VERIFIED | Live: invalid YAML (`T-0004-broken`) and schema violation (`priority: 0`, `T-0005-badfield`) both listed as `load error: ...` in `status` text and in `status --json` `errors[]`, three good tasks still listed, store unchanged. Live lock: external process held flock; `tick --dry-run` printed `tick skipped: lock held` (exit 0), `hold` and `add` exited 1 `.tick.lock is held by another process; nothing was done`, store identical. Interrupted write: `test_interrupted_write_keeps_previous_task_yaml` (tests/test_task_store.py:56), `test_state_is_written_before_journal` (:78), `test_second_lock_holder_is_refused` (:123). write_text_atomic = mkstemp + fsync + replace + dir fsync (task_store.py:80-92). |
| 4 | `tick --dry-run` prints per task dispatch or skip reason and leaves store byte-identical | VERIFIED | Live output: `T-0001  dispatch  align  slot_free` / `T-0002  skip  -  held` / `T-0003  skip  -  terminal` / load errors as `skip - load_error: ...`; sha256 identical after. With `max_running: 1` only one task dispatched. Plain `tick` rejected by argparse (exit 2, store identical). Caps, WIP, ordering covered by tests/test_dispatch.py (28 tests; wip_cap, stage_cap, max_running, feature-before-debt, priority, created_at, reason precedence). Edge: see warning 1. |
| 5 | v0 section 6 policy executable, one named table test per row, `make verify` passes, import-linter contract: lifecycle imports only models | VERIFIED | lifecycle.py `transition` is a pure match over 22 typed events with `assert_never`. tests/test_lifecycle.py: 663-test run includes 498 tests in test_lifecycle.py (parametrized) with ids like `awaiting_approval + approve -> approved`, every v0 section 6 row incl. gate auto/human threshold, retry-or-fail, hold/resume, plus an exhaustive state x event illegal matrix (`test_illegal_pairs_raise`), no-mutation and re-validation checks. Import-linter contract ARCH-01 KEPT (pyproject.toml forbids cli/operations/task_store); the exact "only models + stdlib allowlist" is enforced by the AST test tests/test_architecture.py:21, which backstops the forbidden-list contract. |

**Score:** 5/5. No behavior-dependent truth left unexercised (all state transitions have executing tests).

## Requirements Coverage

| Req | Status | Evidence |
|-----|--------|----------|
| MODEL-01..04 | SATISFIED | models.py: frozen/extra-forbid pydantic `Task` (all v0 section 5 fields + title, created_at, resume_state), 13-state `TaskState`, `FactoryConfig` with `wip_review_cap` ge=5 le=10 (live: cap 3 -> `invalid config`, nothing created), `JournalEntry`. tests/test_models.py (45). |
| STORE-01..05 | SATISFIED | task_store.py: `T-NNNN-slug/` dirs, `yaml.safe_load`/`safe_dump`, atomic write, append+fsync journal, `fcntl.flock(LOCK_EX|LOCK_NB)`, per-task `TaskLoadError`. `test_python_yaml_tag_is_not_executed` (:203). |
| LIFE-01..05 | SATISFIED | lifecycle.py `transition` / `IllegalTransitionError` / `decide_dispatches` (sort key `(kind is not FEATURE, priority, created_at, id)`, WIP cap checked first for implement, then stage cap, then max_running; a reason for every task). |
| OPS-01..03 | SATISFIED | Live round trip; re-`init` exits 1 `already exists; leaving it unchanged`, store identical. |
| OPS-04 | SATISFIED | Live `show`; spec/verdict via tests/test_show_and_tick.py:74. |
| OPS-05, OPS-06 | SATISFIED (tests) | Not CLI-reachable in M1 per brief; operator tests drive the real `main()` for approve, reject (awaiting_approval -> queued with notes appended to brief), reject (awaiting_review -> implementing), `--respec` (-> queued). Illegal-state paths exercised live. |
| OPS-07 | SATISFIED | Live hold/resume round trip (`queued -> held -> queued`, `resume_state` set then cleared). Note: REQUIREMENTS text says "any non-terminal"; code refuses hold on `held`/`blocked` per D-04 (documented in L16, decision_log.md:118). Consistent with the locked decision. |
| OPS-08 | SATISFIED | Live cancel; refused on cancelled; tests cover held/failed/blocked/awaiting_review sources (D-05). |
| OPS-09 | SATISFIED | Live and test. |
| OPS-10 | SATISFIED | operations._steer: load config -> lock -> load -> `lifecycle.transition` (raises before any write) -> notes -> `save_transition` (task.yaml then journal). cli.py only parses, builds `Operations`, prints. Illegal commands: nonzero + store identical (live). |
| ARCH-01, ARCH-02 | SATISFIED | Contracts KEPT; no subprocess/network imports in phase-1 modules. |
| OBS-01 | SATISFIED | Live JSON log lines on stderr carry task_id, from_state, to_state, reason, decision, stage, attempt (cli.py:24-37, operations.py). No brief/notes in log (`test_transition_logs_structured_line_without_notes`, operator tests :223). |

No orphaned requirements: every ID mapped to Phase 1 appears in the plans.

## Locked decisions D-01..D-08 (L16)

| D | Status | Evidence |
|---|--------|----------|
| D-01 stage_caps | VERIFIED | models.py `stage_caps: dict[Stage, PositiveInt]`, optional; dispatch tests; docs/design/v0.md:300 documents the key. |
| D-02 --tasks-dir / env | VERIFIED | Live: no flag/env -> exit 2 naming both sources; env alone works; tests :237-262. |
| D-03 reject semantics | VERIFIED | lifecycle._reject + operations.reject; notes appended under `## Reject notes <UTC stamp>` heading. |
| D-04 resume_state | VERIFIED | `Task.check_resume_state` validator (models.py:85), hold refused on held/blocked, live resume returned to `queued`. |
| D-05 cancel sources | VERIFIED | `_cancel` refuses only TERMINAL_STATES. |
| D-06 config optionality | VERIFIED | t3/verifier/alerts/debt_feeder/gsd_version default None; `init` writes loadable config (live factory.yaml). |
| D-07 task fields / ids | VERIFIED | `T-0001`, `T-0002`, `T-0003` sequential; slug `fix-the-login-bug` from "Fix the login bug!". |
| D-08 write order | VERIFIED | task.yaml then journal, `ponytail:` comment at task_store.py:206 and :218. Window filed as debt. |

## Key Links

| From | To | Status |
|------|----|--------|
| cli.py | operations.Operations | WIRED (HANDLERS dict, cli.py:248-274) |
| operations._steer | lifecycle.transition -> store.save_transition | WIRED (operations.py:146-176) |
| operations.plan_tick | lifecycle.decide_dispatches | WIRED, data flows from `store.load_tasks()` (no static fallback) |
| entry point `code-factory` | cli.main | WIRED (`project.scripts` -> `code_factory:main`; `uv run code-factory` used for all live runs; test_console_entry_point_is_cli_main) |

## CLI Round Trip (commands relied on)

Store: `mktemp -d`/store; helper `cf() { uv run --quiet code-factory --tasks-dir "$S" "$@"; }`; fingerprint `snap() { (cd $S && find . -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum); }`.

| Command | Result |
|---------|--------|
| `init --target https://example.com/r.git` | exit 0 `created .../factory.yaml` |
| `init --target https://example.com/other.git` | exit 1 `already exists; leaving it unchanged`, STORE-IDENTICAL |
| `add "Fix the login bug!" --brief b.md --priority 1 --gate auto`; `add "Second task"`; `add "Third task" --priority 3 --gate human` | `T-0001/2/3 queued`, exit 0 |
| `status`, `status --json`, `status T-0002`, `show T-0001` | as described under truth 1 |
| `hold T-0002` | `T-0002: queued -> held`, `state: held`, `resume_state: queued`, journal 2 lines |
| `hold T-0002` | exit 1 `illegal transition: held + hold`, STORE-IDENTICAL |
| `approve T-0001`, `reject T-0001 --notes x` (queued) | exit 1 `illegal transition: queued + approve` / `queued + reject`, STORE-IDENTICAL |
| `reject T-0001` (no notes) | exit 2 argparse `--notes required`, STORE-IDENTICAL |
| `cancel T-0099`, `cancel ../x` | exit 1 `no task with id ...`, STORE-IDENTICAL |
| `tick` | exit 2 `the following arguments are required: --dry-run`, STORE-IDENTICAL |
| `tick --dry-run` | exit 0; three decision lines; STORE-IDENTICAL-after-dry-run |
| `resume T-0002` | `held -> queued`, `resume_state: null`, journal 3 lines; second `resume` exit 1, STORE-IDENTICAL |
| `cancel T-0003`; `cancel T-0003`; `hold T-0003` | first ok (journal 2 lines); the other two exit 1, STORE-IDENTICAL |
| malformed task.yaml x2, then `status`, `status --json`, `tick --dry-run`, `status T-0004`, `cancel T-0004` | load errors reported, good tasks listed, exit 0 for read paths, exit 1 for cancel; STORE-IDENTICAL |
| external flock holder, then `tick --dry-run`, `hold`, `add`, `status` | skipped / refused as above, STORE-IDENTICAL-while-locked; `hold T-0001` succeeds after release |
| `factory.yaml` `wip_review_cap: 3`, `add x` | exit 1 `invalid config ... greater_than_equal`; no task dir created |
| no `--tasks-dir`, no env | exit 2 `no task store: pass --tasks-dir or set CODE_FACTORY_TASKS_DIR` |

## Anti-Patterns

None blocking. No debt markers, no stubs, no static-return data sources; `status`/`tick` read real files.

## Warnings (not gaps; none contradicts a success criterion or requirement text)

1. **tick --dry-run can create `.tick.lock`.** `TaskStore.tick_lock` opens the lock path with mode `"a"` (task_store.py:170). `init` always creates the file, so the byte-identical guarantee holds in all normal flows (verified), but if the lock file is deleted by hand, `tick --dry-run` recreates it (file count 14 -> 15 in my run). Suggested fix: open read-only or treat missing lock as a store error. Not filed as debt by me (no-write constraint).
2. **Corrupt journal / missing brief gives a traceback from `show`.** After appending a non-JSON line to `journal.jsonl`, `show T-0002` ended with `pydantic_core.ValidationError: ... Invalid JSON` (exit 1); after deleting `brief.md`, `FileNotFoundError`. OPS-10 asks for "a clear error" for invalid commands; here the command is valid and the store was hand-corrupted, and nothing is changed, so this is a robustness edge rather than a failed criterion. Fix: wrap `read_journal`/`read_artifacts` failures into `TaskUnreadableError`. Related: `hold` with a deleted `journal.jsonl` succeeds and silently recreates a one-line journal (history loss), which falls under the already-filed crash/reconcile debt.
3. **Planning bookkeeping stale.** REQUIREMENTS.md lines 38-44, 56 and traceability rows 158-167 still read Pending/unchecked for OPS-04..10 and OBS-01; ROADMAP.md:31 says `3/4 plans executed` and :37 leaves 01-04 unchecked. The orchestrator should flip these after accepting this verification.

Known and filed, not re-reported: docs/tech_debt/active/2026-11-06-task-store-crash-windows.md, 2026-11-06-run-failed-redispatch-gap.md (Phase 3).

## Human Verification Required

None.

## Gaps Summary

No gaps. All five roadmap success criteria hold in the code and under a real CLI round trip; `make verify` is green (663 tests, 3 contracts kept).

---

_Verified: 2026-11-06_
_Verifier: Claude (gsd-verifier)_

## Follow-up

- Warning 2 (raw traceback from `show` on corrupt journal / missing brief) fixed in 77f0215: both raise `TaskUnreadableError`, exit 1, regression tests in tests/test_show_and_tick.py.
- Warning 3 (stale REQUIREMENTS/ROADMAP bookkeeping) fixed in the phase-complete docs commit.
