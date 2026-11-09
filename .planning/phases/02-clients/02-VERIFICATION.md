---
phase: 02-clients
verified: 2026-11-09T00:00:00Z
status: human_needed
score: 5/5 must-haves verified
behavior_unverified: 0
overrides_applied: 0
re_verification:
  previous_status: gaps_found
  previous_score: 4/5
  gaps_closed:
    - "SC4 / SEC-01 / CLIENT-05 (CR-01): TelegramClient.send leaked the token through uncaught InvalidURL / ValueError"
  gaps_remaining: []
  regressions: []
gaps: []
deferred: []
human_verification:
  - test: "Run `make factory.up`, then `make smoke` against the live factory container"
    expected: "tests/test_smoke_t3.py::test_thread_lifecycle_in_container and ::test_start_on_taken_branch_fails_inside_t3 pass with real t3 0.1.7: find_thread returns None, start_thread yields a thread, show returns a typed ThreadState, GitClient.clean_up removes worktree and branch, taken-branch start ends FAILED"
    why_human: "SC5 live run. Needs the docker container and a paid agent run; operator skipped plan 02-07 Task 3. The 4 smoke tests exist, collect under -m smoke and are excluded from `make verify`, but have never been executed live."
  - test: "Telegram smoke pair: set TELEGRAM_BOT_TOKEN and CF_SMOKE_TELEGRAM_CHAT_ID, run `make smoke`"
    expected: "Message reaches the test chat; bad-token run raises NotifierError with the token absent from error and log records"
    why_human: "Needs a real bot and chat. Roadmap defers live gh and Telegram smoke (debt 2026-11-06-gh-telegram-live-smoke-deferred), so informational only."
---

# Phase 2: Clients Verification Report

**Phase Goal:** Every external tool the conveyor needs (git, T3, GitHub, Telegram) sits behind a typed client with a fake of the same interface, with vendor shapes and secrets contained inside the client
**Verified:** 2026-11-09
**Status:** human_needed
**Re-verification:** Yes, after gap-closure plan 02-08

## Goal Achievement

### Observable Truths

| # | Truth (ROADMAP SC) | Status | Evidence |
|---|--------------------|--------|----------|
| 1 | SC1: git client rebases onto `base_ref`, commits leftovers, pushes, cleans up, on real temp repos; clean and conflict are typed | VERIFIED (regression check) | `clients/git.py` rebase/continue_rebase/abort_rebase/commit_leftovers/push (`--force-with-lease`)/clean_up; `Clean`/`Conflict` typed. Tests run on real temp repos, all green in `make verify`. 02-08 made `continue_rebase` scan unmerged plus staged non-deleted files (`_staged`, `--diff-filter=d`, `-z`) and stage exactly those; tests at `tests/test_git_client.py:191-235` cover staged markers, stale index, all-staged, empty staged resolution. |
| 2 | SC2: T3 starts a worktree thread, sends, returns typed `ThreadState`; GitHub draft PR + state; Telegram alert; `init` registers T3 project | VERIFIED (regression check) | `T3Client`, `GitHubClient` (`create_draft_pr`, `find_pr`, `pr_state`), `TelegramClient.send` present; `cli.py` init wires `T3Client.from_environ`. 02-08 added `AgentIDEOutcomeUnknown` (ports.py:18), `MUTATING_OPERATIONS` (t3.py:39) and `_timeout_failure` (t3.py:274): timeouts on project add / thread start / thread send are outcome-unknown, read-call timeouts stay `AgentIDEUnavailable`. Tests `test_t3_client.py:562-587`, contract `test_ports_contract.py:83,136`. |
| 3 | SC3: each client has a fake with the same interface; no vendor shapes outside client modules | VERIFIED (regression check) | `tests/fakes.py` fakes, shared contract suite (37 cases now, was 35) over fake and real-with-stub. Contract "core modules import neither clients nor process" kept. |
| 4 | SC4: tokens never appear in store files, prompts, logs or error text, proven by redaction tests at each client | VERIFIED (was FAILED) | CR-01 closed, independently reproduced below. `telegram.py`: `from_environ` strips the token, `send` builds the `Request` inside the `try`, one `except (OSError, HTTPException, ValueError)` raises `NotifierError("telegram request failed: <ExceptionClass>")` from None via `_failure`; `_http_failure` tolerates the same exceptions. 23 telegram tests pass. |
| 5 | SC5: `make verify` passes with import-linter contract that `clients/*` never import `lifecycle`, `tick` or each other; opt-in smoke exercises real `t3` | VERIFIED for gate and contract; live run routed to human | `make verify` run by me: 881 passed, 4 deselected (ruff, format, mypy strict, lint-imports, marker scan green). `lint-imports`: Contracts: 6 kept, 0 broken. 4 smoke tests collect under `-m smoke`. The live t3 run is not executed (human item). |

**Score:** 5/5 truths verified (0 present, behavior-unverified); SC5 live run outstanding as a human item.

### CR-01 independent re-test

Script run with `uv run python -I` (scratchpad `cr01.py`), `TelegramClient(...).send("x")` with log capture at DEBUG:

| Token / base_url | Result |
|---|---|
| `abc\n` | NotifierError "telegram request failed: InvalidURL", no token text |
| `ab cd` | NotifierError ... InvalidURL |
| `ab\x00cd` | NotifierError ... InvalidURL |
| `SECRETTOKEN123`, base `notaurl` | NotifierError ... ValueError, no leak |
| base `ht!tp://x`, `http://`, `http://[::1`, port 99999, connection refused | NotifierError, no leak (messages carry only scheme or errno text) |
| `SECRETTOKEN123é`, `SECRET<U+2028>TOKEN` (non-latin1) | NotifierError ... UnicodeEncodeError, no leak |

No exception escaped; `SECRET` absent from `str`, `repr` and all captured log records. All paths that escaped in the first verification are now NotifierError.

### Required Artifacts

| Artifact | Status | Details |
|----------|--------|---------|
| `src/code_factory/clients/git.py` | VERIFIED | Substantive, wired via contract/tests; WR-03 fixed |
| `src/code_factory/clients/t3.py` | VERIFIED | Full `AgentIDE`, WR-05 fixed, used by `cli.py init` |
| `src/code_factory/clients/github.py` | VERIFIED | `CodeHost` implementation, 29 tests |
| `src/code_factory/clients/telegram.py` | VERIFIED (was PARTIAL) | CR-01 closed |
| `src/code_factory/ports.py` | VERIFIED | Protocols plus typed errors incl. `AgentIDEOutcomeUnknown` |
| `src/code_factory/process.py` | VERIFIED | explicit env, mandatory timeout, redact-before-clip |
| `tests/fakes.py`, `tests/http_stub.py` (`serve_raw`) | VERIFIED | |
| `tests/test_smoke_t3.py`, `tests/test_smoke_telegram.py` | VERIFIED (exists), not run live | 4 tests collected |
| `pyproject.toml` import-linter contracts | VERIFIED | 6 kept, 0 broken |
| 13 tech-debt files + INDEX rows | VERIFIED | all 13 exist with `Severity:`, 1 INDEX row each (21 dated 2026-11-09 files, 21 rows) |

### Key Link Verification

| From | To | Via | Status |
|------|----|-----|--------|
| `TelegramClient.send` | `_failure` / `redact` | every caught exception becomes `self._failure(...)` | WIRED (all paths) |
| `T3Client._run` | `_timeout_failure` | `ProcessTimeoutError` classified by `MUTATING_OPERATIONS` | WIRED |
| `cli.py init` | `T3Client` | `T3Client.from_environ(os.environ)` | WIRED |
| Fakes and real clients | Ports | Protocols + contract suite | WIRED |
| Clients | app layer | import-linter forbids | ENFORCED |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Full gate | `make verify` | 881 passed, 4 deselected; all linters green | PASS |
| Import contracts | `uv run lint-imports` | 6 kept, 0 broken | PASS |
| Smoke collected | `uv run pytest -m smoke --collect-only -q` | 4/885 collected | PASS |
| Telegram token leak | cr01.py, 11 cases | all NotifierError, no leak in error or logs | PASS |

### Probe Execution

SKIPPED. No `probe-*.sh` declared.

### Requirements Coverage

IDs in PLAN frontmatter: CLIENT-01..05, ARCH-02, ARCH-03, SEC-01 (02-01 has only a SUMMARY). All 8 accounted for; no orphans.

| Requirement | Status | Evidence |
|-------------|--------|----------|
| CLIENT-01 | SATISFIED | git.py, real-repo tests |
| CLIENT-02 | SATISFIED | t3.py, contract suite, `init` registration |
| CLIENT-03 | SATISFIED | See below |
| CLIENT-04 | SATISFIED | token from env only, no config field; error path now redacted |
| CLIENT-05 | SATISFIED | vendor shapes contained; typed errors; fakes + contract |
| ARCH-02 | SATISFIED | "pure core and store make no subprocess or network calls" kept |
| ARCH-03 | SATISFIED | See below |
| SEC-01 | SATISFIED | CR-01 closed; redaction tested at each client |

**CLIENT-03 (REQUIREMENTS.md shows "Gaps Found"): satisfied by evidence.** The criterion is draft PR creation (body from a file), finding an existing PR for a branch, and reading state (open/merged/closed/changes_requested) as a typed result. `GitHubClient.create_draft_pr`, `find_pr`, `pr_state` exist (github.py:96/125/140), return `PrRef`/`PrState`, map `reviewDecision` via `_pr_state`, and are covered by 29 tests plus the `CodeHost` contract suite, all green. Nothing in the 02-08 gap list touches github.py. The "Gaps Found" label is stale, a leftover of the first verification's blanket reopening (commit 547209e). Residual: the GitHub contract cases partly test the stub (debt `2026-11-09-gh-contract-cases-test-the-stub`, nice) and no live `gh` smoke (deferred by roadmap).

**ARCH-03 (REQUIREMENTS.md shows "Gaps Found"): satisfied by evidence.** Criterion: import-linter contract that `clients/*` never import `lifecycle`, `tick`, or each other. `pyproject.toml:128-145` has an `independence` contract over `code_factory.clients.*` and a `forbidden` contract from `clients.*` to lifecycle, tick, operations, cli, task_store, pipeline, reports; a third contract blocks core modules from importing clients/process. `lint-imports` run by me: 6 kept, 0 broken. The "Gaps Found" label is stale, from the same blanket reopening.

REQUIREMENTS.md was not edited. CLIENT-03 and ARCH-03 can be flipped to Complete by the orchestrator.

### Anti-Patterns Found

TBD/FIXME/XXX/TODO grep over `clients/`, `ports.py`, `process.py`: none. Marker scan in `make verify` green. No stubs.

| Item | Severity | Note |
|------|----------|------|
| `git clean_up` broad "gone" markers (WR-04) | WARNING | Filed as debt `Severity: must` with a hard trigger (fix before the first runtime caller; none exists yet). The file itself says it matches the INDEX blocker definition (silent partial success) and was downgraded on operator instruction. Not a Phase 2 criterion break; Phase 3/4 planning must honor the trigger. |
| WR-01 ref guard allows refspecs, WR-02 quoted unmerged paths, WR-06 one bad thread aborts `find_thread`, WR-07 untested branches, IN-02, IN-03, IN-05 | WARNING | All filed as `must` debt with triggers; advisory from review, not blocking SC1-5. |

### Human Verification Required

1. **Live T3 smoke (SC5)**
   - **Test:** `make factory.up`, then `make smoke`
   - **Expected:** both `tests/test_smoke_t3.py` tests pass against real t3 0.1.7
   - **Why human:** docker container and paid agent run; operator skipped it.
2. **Telegram live smoke (informational, deferred by roadmap)**
   - **Test:** set `TELEGRAM_BOT_TOKEN` and `CF_SMOKE_TELEGRAM_CHAT_ID`, run `make smoke`
   - **Expected:** send reaches chat; bad-token error hides the token
   - **Why human:** real bot required.

### Gaps Summary

No gaps. CR-01 is closed and re-tested adversarially beyond the original reproduction; WR-03 and WR-05 are fixed with tests; the other review findings are filed as indexed debt. The only open item is the operator-run live smoke for SC5, which makes the status `human_needed` rather than `passed`.

---

_Verified: 2026-11-09_
_Verifier: Claude (gsd-verifier)_
