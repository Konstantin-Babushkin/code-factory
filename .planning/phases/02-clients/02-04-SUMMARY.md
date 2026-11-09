---
phase: 02-clients
plan: 04
subsystem: clients
tags: [github, gh-cli, telegram, urllib, redaction, stub-executables, local-http-server, fixtures]
requires:
  - phase: 02-clients
    provides: ports (CodeHost, Notifier, errors), models (PrRef, PrState), process.run/redact/failure_detail, tests/stubs.py, tests/redaction.py (plan 02-02)
provides:
  - GitHubClient (CodeHost): pr_state, create_draft_pr, find_pr, from_environ
  - TelegramClient (Notifier): send, from_environ
  - tests/http_stub.py (Reply, RecordedRequest, RecordingServer, serve) for local HTTP tests, reused by 02-06
  - tests/fixtures/gh with a provenance README
  - live gh and Telegram probes listed in the deferred-smoke debt item
affects: [02-06, 02-07, 03]
actuals:
  tokens: 9100
  tasks: 3
  commits: 4
tech-stack:
  added: []
  patterns: [gh flags in --flag=value form, body on stdin, message-text classification, URL-in-token client built only inside send, raise-from-None redaction, local ThreadingHTTPServer stub]
key-files:
  created:
    - src/code_factory/clients/github.py
    - src/code_factory/clients/telegram.py
    - tests/test_github_client.py
    - tests/test_telegram_client.py
    - tests/http_stub.py
    - tests/fixtures/gh/README.md
    - tests/fixtures/gh/pr_view_open_draft.json
    - tests/fixtures/gh/pr_view_changes_requested.json
    - tests/fixtures/gh/pr_view_closed.json
    - tests/fixtures/gh/pr_view_merged.json
    - tests/fixtures/gh/pr_list_hit.json
    - tests/fixtures/gh/pr_list_empty.json
    - tests/fixtures/gh/err_pr_not_found.txt
    - tests/fixtures/gh/err_pr_exists.txt
    - tests/fixtures/gh/pr_create_ok.txt
  modified:
    - docs/tech_debt/active/2026-11-06-gh-telegram-live-smoke-deferred.md
key-decisions:
  - "pr_state checks state before reviewDecision; an unknown state is a CodeHostError, never a default"
  - "PR_URL is https, plain host, no userinfo, /pull/<n>; it gates every pr_url before gh runs"
  - "already-exists is classified on stderr text (exit code ignored) and the existing URL is searched unanchored"
  - "TelegramClient builds the token URL only inside send; every NotifierError is raised from None after redact"
requirements-completed: [CLIENT-03, CLIENT-04, CLIENT-05, SEC-01]
status: complete
---

# Phase 2 Plan 04: GitHubClient and TelegramClient Summary

`GitHubClient` (gh CLI) and `TelegramClient` (stdlib urllib) now implement `CodeHost` and `Notifier`, each proven at its real boundary (stub `gh` executable with recorded fixtures; a local HTTP server on 127.0.0.1) with per-client redaction tests.

## Commits

- d784ad6 feat(02-04): read pull request state through gh (Task 1 tracer)
- ef84dab feat(02-04): open and find draft pull requests through gh (Task 2)
- 8dcbdfd feat(02-04): send Telegram alerts through the Bot API (Task 3)
- deb1c24 docs(02-04): list the live gh and Telegram probes (Task 3 debt)

## What was built

- Task 1: `GitHubClient.pr_state` plus private `_PrView` and a first-match `_pr_state` mapping (OPEN+CHANGES_REQUESTED, OPEN, MERGED, CLOSED, else error). Four recorded gh views, the recorded not-found stderr, 20 test cases (mapping rows, URL rejection before any gh call, argv and cwd, missing binary, token redaction).
- Task 2: `create_draft_pr` (flags in `--flag=value` form, body on stdin, last non-empty stdout line must be a PR URL, `PrAlreadyExists` from stderr text with the URL searched unanchored), `find_pr` (`--state=all`, `TypeAdapter(list[_PrListItem])`, every url checked against `PR_URL`), `from_environ` (PATH, HOME, GH_TOKEN only when non-empty, `secret_values`). Create/find/state redaction test with a stub echoing `$GH_TOKEN`; title and body never reach a log record.
- Task 3: `TelegramClient` with token from `TELEGRAM_BOT_TOKEN` only, `tests/http_stub.py`, 12 tests (ok, 401, ok:false, non-JSON reply, 502 without JSON, closed port, timeout, failure log, from_environ, Notifier typing). Debt item now carries the seven concrete live probes.

## Fixtures

`pr_view_*`, `err_pr_not_found`, `pr_list_hit`, `pr_list_empty` were recorded 2026-11-09 by running gh 2.103.3 read-only against `cli/cli` with the exact argv the client uses. `err_pr_exists.txt` and `pr_create_ok.txt` are `derived` (gh source and help text); the README says so and the debt item lists them for replacement on first live use.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] RED commits folded into GREEN commits**
- **Found during:** all three tasks
- **Issue:** the pre-commit hook runs `make verify`, so a failing-tests-only `test(02-04)` commit cannot land, and the orchestrator forbade `--no-verify`.
- **Fix:** wrote tests first, confirmed they fail (collection error / AttributeError / ModuleNotFoundError), then committed tests and implementation together. Same trade as plans 02-02 and 02-03.
- **Commit:** d784ad6, ef84dab, 8dcbdfd

**2. [Rule 2 - Missing critical] Telegram catches raw `OSError`**
- **Found during:** Task 3
- **Issue:** `urlopen` raises a read-stage `ConnectionResetError` raw (not wrapped in `URLError`), which would escape `send` as a non-`NotifierError`.
- **Fix:** an `OSError` branch after `URLError`, same `unreachable` detail, redacted, `from None`. Not separately tested (needs a server that resets mid-reply); covered by the shared failure path.
- **Commit:** 8dcbdfd

**3. [Rule 3 - Blocking] Not run in a worktree**
- The plan's red_policy suggests `make worktree.new`; the orchestrator runs this plan sequentially on the main tree, so no worktree was created.

**4. Tracer gate in a non-interactive session**
- Config is `interactive` but `auto_advance` is false and the session cannot be resumed after a checkpoint (same as 02-02 and 02-03). The tracer's `<verify>` (`pytest tests/test_github_client.py` and `make verify`) was re-run green before Task 2 started; no human-verify checkpoint was raised.

Task 2 lint note: `pytest.raises` blocks with a branch (PT012) were refactored into three small operation functions passed as parameters.

## Known Stubs

None. `err_pr_exists.txt` and `pr_create_ok.txt` are derived fixtures, tracked in the existing tech-debt item `2026-11-06-gh-telegram-live-smoke-deferred` (severity must).

## Threat Flags

None beyond the plan's threat model; T-02-30..T-02-36 mitigations are implemented and tested (token echo stub, bad-URL rows including credentialed URL and `--web`, env-recording stub, body/alert-text marker checks, `from None` assertions).

## Verification

- `make verify`: 772 passed, ruff, mypy strict and import-linter (6 contracts kept) clean.
- `grep -rnE "reviewDecision|--body-file|--state=all" src | grep -v clients/github.py`: empty. `grep -rn "sendMessage|api.telegram.org" src | grep -v clients/telegram.py`: empty.
- Debt filed: none new; updated `docs/tech_debt/active/2026-11-06-gh-telegram-live-smoke-deferred.md` with "Probes for the first live run".

## Self-Check: PASSED

All 15 created files exist, commits d784ad6, ef84dab, 8dcbdfd, deb1c24 are in `git log`.
