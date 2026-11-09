---
phase: 02-clients
plan: 06
subsystem: testing
tags: [fakes, contract-tests, agent-ide, code-host, notifier, stubs]
requires:
  - phase: 02-clients
    provides: ports and models (02-02), T3Client and dispatch stub (02-03), GitHubClient, TelegramClient and http_stub (02-04)
provides:
  - FakeAgentIDE (full), FakeCodeHost, FakeNotifier in tests/fakes.py
  - FAKE_NOW, thread_state, StartedThread, SentMessage, CreatedPr
  - tests/test_ports_contract.py: one scenario suite over fake and real-with-stub for all three ports
affects: [03]
actuals:
  tokens: 5500
  tasks: 2
  commits: 2
tech-stack:
  added: []
  patterns: [builder fixture per implementation returns the port type, scripted error raised once then cleared, state queues pop until one is left, ExitStack for per-test HTTP servers]
key-files:
  created:
    - tests/test_ports_contract.py
  modified:
    - tests/fakes.py
    - tests/test_fakes.py
key-decisions:
  - "Fakes are recording dataclasses with typed frozen call records, not mocks; the real client is the reference when they disagree"
  - "FakeCodeHost blocks a second PR only while the head's current state is OPEN or CHANGES_REQUESTED, like gh"
  - "Fake PR urls skip any url already scripted in states, so a created PR never collides with a scripted one"
requirements-completed: [CLIENT-05, CLIENT-02, CLIENT-03, CLIENT-04]
status: complete
---

# Phase 2 Plan 06: In-memory fakes Summary

In-memory `FakeAgentIDE`, `FakeCodeHost` and `FakeNotifier` pass the same 35-case contract suite as the real `T3Client`, `GitHubClient` and `TelegramClient` behind a dispatch stub (`t3`, `gh`) or a local HTTP server, so Phase 3 tests that use the fakes exercise real behavior.

## Commits

- d6dc1ab feat(02-06): complete the in-memory AgentIDE fake (Task 1 tracer, human-approved)
- 9af4539 feat(02-06): add CodeHost and Notifier fakes (Task 2)

## What was built

- Task 1: `FakeAgentIDE` (`find_thread`, `start_thread`, `send`, `show`, scripted error), `thread_state`, `FAKE_NOW`, `StartedThread`, `SentMessage`; six AgentIDE scenarios over `fake` and `t3-stub`. 16 tests across contract and fake suites.
- Task 2: `FakeCodeHost` (`create_draft_pr`, `find_pr`, `pr_state`, scripted error), `CreatedPr`, `FakeNotifier`. Contract scenarios: no PR, open PR found and blocking, closed PR not blocking, `pr_state` for all four `PrState` values, unknown PR error (over `fake` and `gh-stub`); delivered once and rejected send (over `fake` and `telegram-http`). Contract suite now 35 cases; full suite 858 tests.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] RED commits folded into GREEN commits**
- **Found during:** both tasks
- **Issue:** the pre-commit hook runs `make verify`, so a failing-tests-only `test(02-06)` commit cannot land and `--no-verify` was forbidden for this run.
- **Fix:** wrote tests first, confirmed they fail (collection errors on the missing fakes), committed tests and implementation together (same trade as 02-02 to 02-05).
- **Commit:** d6dc1ab, 9af4539

**2. [Rule 1 - Bug] Fake PR url collided with a scripted PR**
- **Found during:** Task 2
- **Issue:** the counter-based url `.../pull/1` equalled a PR the test had scripted as `.../pull/1`, so a created PR could overwrite scripted state. Found by `test_created_prs_get_distinct_urls`.
- **Fix:** `_next_pr` advances the counter until the url is not in `states`.
- **Commit:** 9af4539

**3. [Rule 3 - Blocking] Notifier `send` returns-None assertion dropped**
- **Issue:** the plan says `send` "returns None"; mypy strict rejects `assert x.send(...) is None` (`func-returns-value`).
- **Fix:** the test calls `send` and asserts the delivered text instead; the `-> None` signature is enforced by the `Notifier` protocol under mypy.
- **Commit:** 9af4539

**4. [Rule 2 - extra branch coverage] Fake error branches tested**
- `tests/test_fakes.py` covers the scripted-error-once branches of `FakeCodeHost` and `FakeNotifier`, the `pr_state` pop-then-stay rule, and distinct created urls.

**5. Tracer gate and execution mode**
- The human approved the tracer before this continuation; no further checkpoint raised. Not run in a worktree (sequential on the main tree), so `make worktree.new/land` was not used.

No fake/real disagreement forced a change to a real client; `FakeAgentIDE` needed no change in Task 2.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-02-50: fakes live in `tests/`, the "App does not import tests" import-linter contract passes in `make verify`. T-02-51: every scenario runs on fake and real-with-stub, and the real client is the reference.

## Verification

- `make verify`: 858 passed; ruff, mypy strict, import-linter and marker scan clean.
- `uv run pytest -q tests/test_ports_contract.py`: 35 passed.
- `grep -n "import factories\|from factories" tests/fakes.py` prints nothing; `class FakeCodeHost` and `class FakeNotifier` present in `tests/fakes.py`.
- Debt filed: none.

## Self-Check: PASSED

`tests/fakes.py`, `tests/test_ports_contract.py`, `tests/test_fakes.py` exist; commits d6dc1ab and 9af4539 are in `git log`.
