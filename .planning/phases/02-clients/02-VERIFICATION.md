---
phase: 02-clients
verified: 2026-11-09T00:00:00Z
status: gaps_found
score: 4/5 must-haves verified
behavior_unverified: 0
overrides_applied: 0
gaps:
  - truth: "SC4 / SEC-01 / CLIENT-05: Tokens never appear in task store files, rendered prompts, logs or error text, proven by redaction tests at each client"
    status: partial
    reason: "TelegramClient.send lets raw InvalidURL / ValueError escape. Message contains the bot token (or token text). Not a NotifierError, not redacted. Reproduced (CR-01)."
    artifacts:
      - path: "src/code_factory/clients/telegram.py"
        issue: "send() catches only HTTPError, TimeoutError, URLError, OSError. Request(...) and urlopen can raise http.client.InvalidURL, http.client.HTTPException (IncompleteRead, BadStatusLine) and ValueError (bad base_url); none are caught or routed through _failure/redact. _http_failure catches only ValueError around error.read(). from_environ does not strip the token, so a trailing newline from a secret file triggers InvalidURL."
      - path: "tests/test_telegram_client.py"
        issue: "No test for a malformed token (newline / space / NUL), a truncated body, or a bad base_url, so the redaction proof does not cover these paths."
    missing:
      - "Strip the token in from_environ"
      - "Catch (OSError, HTTPException, ValueError) around Request construction, urlopen and response.read(), and raise self._failure(...) from None"
      - "Widen the error.read() except in _http_failure to (ValueError, OSError, HTTPException)"
      - "Redaction tests: token with newline, space and NUL; server that truncates the body; bad base_url; assert NotifierError and token absent from str(error) and log records"
deferred: []
human_verification:
  - test: "Run `make smoke` against the live factory container (`make factory.up` first)"
    expected: "tests/test_smoke_t3.py::test_thread_lifecycle_in_container and ::test_start_on_taken_branch_fails_inside_t3 pass with real t3 0.1.7: find_thread returns None, start_thread yields a thread, show returns a typed ThreadState, GitClient.clean_up removes worktree and branch, taken-branch start ends FAILED"
    why_human: "Operator skipped plan 02-07 Task 3 (paid agent run, needs the docker container). The smoke tests exist, are collected (4 tests under -m smoke) and are excluded from `make verify`, but the live run has never been executed, so SC5's real-t3 exercise is not evidenced."
  - test: "Run the Telegram smoke pair (`TELEGRAM_BOT_TOKEN` + `CF_SMOKE_TELEGRAM_CHAT_ID` set, `make smoke`)"
    expected: "Message reaches the test chat; bad-token run raises NotifierError with the token absent from the error and log records"
    why_human: "Needs a real bot and chat. Roadmap lists live gh and Telegram smoke as deferred (debt 2026-11-06-gh-telegram-live-smoke-deferred), so informational only."
---

# Phase 2: Clients Verification Report

**Phase Goal:** Every external tool the conveyor needs (git, T3, GitHub, Telegram) sits behind a typed client with a fake of the same interface, with vendor shapes and secrets contained inside the client
**Verified:** 2026-11-09
**Status:** gaps_found
**Re-verification:** No, initial verification

## Goal Achievement

### Observable Truths

| # | Truth (ROADMAP SC) | Status | Evidence |
|---|--------------------|--------|----------|
| 1 | SC1: git client rebases onto `base_ref`, commits leftovers, pushes, cleans up worktree and branch, on real temp repos; clean and conflict are typed results | VERIFIED | `src/code_factory/clients/git.py` has rebase/continue_rebase/abort_rebase/rebase_in_progress/commit_leftovers/push (`--force-with-lease`)/clean_up. `models.Clean` and `models.Conflict(files)` are frozen dataclasses. `tests/test_git_client.py` (44 tests) builds bare-origin + clone + worktree in temp dirs; no subprocess monkeypatching. Part of the 858 green tests. |
| 2 | SC2: T3 client starts a worktree thread, sends, returns typed `ThreadState`; GitHub opens draft PR and returns PR state; Telegram sends alert; `init` registers T3 project | VERIFIED | `ThreadStatus` = idle/busy/waiting_for_answer/failed; `ThreadState` carries last_activity, last_message, branch, worktree_path, run ids. `T3Client.show/find_thread/start_thread/send`, `GitHubClient.create_draft_pr/find_pr/pr_state` (`PrState` open/merged/closed/changes_requested), `TelegramClient.send` all present and exercised by stub executables, recorded fixtures and a local HTTP server. `cli.py:340` wires `T3Client.from_environ` into `init`; `tests/test_init.py` covers `init --checkout`. |
| 3 | SC3: each client ships a fake with the same interface; no CLI flag / JSON shape / vendor type outside its client module | VERIFIED | `tests/fakes.py` has `FakeAgentIDE`, `FakeCodeHost`, `FakeNotifier`; `tests/test_ports_contract.py` runs 35 cases over fake and real-with-stub against the `AgentIDE`/`CodeHost`/`Notifier` Protocols in `ports.py`. Grep of `src/` outside `clients/` for t3/gh/telegram flags, JSON keys and URLs returns nothing. `GitClient` has no port (P2-D17, logged in L23). Note debt `2026-11-09-vendor-leak-guard-not-in-verify` (guard not in `make verify`) is filed, severity nice. |
| 4 | SC4: tokens never appear in task store files, rendered prompts, logs or error text, proven by redaction tests at each client | FAILED (partial) | Redaction tests exist per client (t3, github, git, telegram, init) and pass. But `TelegramClient.send` has uncaught paths that bypass redaction; reproduced below. |
| 5 | SC5: `make verify` passes with import-linter contract `clients/*` never import `lifecycle`, `tick`, or each other; opt-in smoke run exercises real `t3` in the container | VERIFIED (contract and opt-in smoke code), live run routed to human | `make verify` run by me: `858 passed, 4 deselected`; `lint-imports`: `Contracts: 6 kept, 0 broken` incl. "clients are independent of each other (ARCH-03)" and "clients import no app layer (ARCH-03)" (forbids lifecycle, tick, operations, cli, task_store, pipeline, reports). Smoke tests exist, marker `smoke`, excluded by default (`-m 'not smoke'`), `make smoke` target present, 4 tests collected. The live t3 run was skipped by the operator (see Human Verification). |

**Score:** 4/5 truths verified (0 present, behavior-unverified)

### SC5 live-run decision

The roadmap wording is "an opt-in smoke run exercises the real `t3`". The deliverable is the opt-in smoke harness; it exists, collects, and is correctly gated out of `make verify`. A live execution depends on the docker container and a paid agent run, which only the operator can do. Treated as a human verification item, not a gap. T3 fixtures were also recorded from the live container (t3 v0.1.7) per `tests/fixtures/t3/README.md`, which partly mitigates the risk. The partly-derived fixtures are tracked as debt `2026-11-09-t3-fixtures-partly-derived`.

### CR-01 reproduction (independent)

Script run with `uv run python -I`, `TelegramClient(token=..., destination="1", timeout_seconds=1.0).send("x")`:

```
token "abc\n"       -> ESCAPED InvalidURL "URL can't contain control characters. '/botabc\n/sendMessage' ..."  (token text "abc" present)
token "ab cd"       -> ESCAPED InvalidURL "... '/botab cd/sendMessage' ..."  (full token present)
token "ab\x00cd"    -> ESCAPED InvalidURL "... '/botab\x00cd/sendMessage' ..."
base_url="notaurl"  -> ESCAPED ValueError "unknown url type: 'notaurl/botSECRETTOKEN123/sendMessage'"  (token leaked: True)
```

None is a `NotifierError`; none is redacted. SC4 says tokens never appear in error text and the client's own contract (P2-D09, "NotifierError never carries the URL") is broken on these paths. The trigger is a plausible misconfiguration (a trailing newline from a secret file; `from_environ` does not strip). Severity: BLOCKER for SC4/SEC-01 as worded, with a small, well-defined fix. Phase 2 does not yet call Telegram from any runtime path (Phase 4 consumer), so exposure today is nil, but the phase claimed this guarantee as proven.

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `src/code_factory/clients/git.py` | GitClient | VERIFIED | Substantive, tested on real repos; see warnings WR-01..04 |
| `src/code_factory/clients/t3.py` | T3Client | VERIFIED | Implements full `AgentIDE`; used by `cli.py` init |
| `src/code_factory/clients/github.py` | GitHubClient | VERIFIED | Implements `CodeHost`; used via contract suite |
| `src/code_factory/clients/telegram.py` | TelegramClient | PARTIAL | Works; redaction gap CR-01 |
| `src/code_factory/ports.py` | Ports and typed errors | VERIFIED | `AgentIDE`, `CodeHost`, `Notifier`, `ProjectRegistry` Protocols |
| `src/code_factory/process.py` | Runner, redaction | VERIFIED | explicit env, mandatory timeout, redact-before-clip |
| `tests/fakes.py` | Fakes of same interface | VERIFIED | contract suite shared with real clients |
| `tests/test_smoke_t3.py`, `tests/test_smoke_telegram.py` | Opt-in smoke | VERIFIED (exists), not run | 4 tests collected |
| `pyproject.toml` import-linter contracts | ARCH-02/03 | VERIFIED | 6 kept, 0 broken |

### Key Link Verification

| From | To | Via | Status |
|------|----|-----|--------|
| `cli.py init` | `T3Client` | `T3Client.from_environ(os.environ)` at cli.py:340 into `ProjectRegistry` seam | WIRED |
| Fakes and real clients | Ports | Protocols in `ports.py`, contract suite | WIRED |
| Clients | `process.run` / `redact` | used by git, github, t3, telegram | WIRED (telegram bypasses on uncaught paths) |
| Clients | app layer | forbidden by import-linter | ENFORCED |

Clients other than T3 are not called from runtime code yet; that is by design (executors arrive in Phase 3), and they are proven through tests and fakes.

### Data-Flow Trace (Level 4)

Not applicable. The phase renders no dynamic UI data. Client outputs are parsed from stub-executable and HTTP-stub replies into typed models in tests.

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Full gate | `make verify` | 858 passed, 4 deselected; ruff, format, mypy strict, lint-imports, marker scan green | PASS |
| Import contracts | `uv run lint-imports` | Contracts: 6 kept, 0 broken | PASS |
| Smoke collected | `uv run pytest -m smoke --collect-only -q` | 4 tests collected | PASS |
| Telegram token leak | script above | InvalidURL/ValueError escape with token text | FAIL |

### Probe Execution

SKIPPED. No `probe-*.sh` declared by any plan.

### Requirements Coverage

Requirement IDs in PLAN frontmatter: CLIENT-01 (02-05, 02-07), CLIENT-02 (02-02, 02-03, 02-06, 02-07), CLIENT-03 (02-04, 02-06), CLIENT-04 (02-04, 02-06), CLIENT-05 (all), ARCH-02 (02-02), ARCH-03 (02-01 per SUMMARY, 02-02, 02-07), SEC-01 (all). All 8 IDs from the task are accounted for. REQUIREMENTS.md maps no other ID to Phase 2 (no orphans). Plan 02-01 has no PLAN file in the directory (old executed plan, only its SUMMARY remains; ROADMAP states this).

| Requirement | Description | Status | Evidence |
|-------------|-------------|--------|----------|
| CLIENT-01 | git client rebase/leftovers/lease push/cleanup, typed, real repos | SATISFIED | git.py, 44 tests (warnings WR-01..WR-04 below) |
| CLIENT-02 | T3 client, typed `ThreadState`, `find_thread`, `send` returns run id | SATISFIED | t3.py, 55 tests, contract suite, `init` registration |
| CLIENT-03 | GitHub draft PR, find, state | SATISFIED | github.py + fixtures |
| CLIENT-04 | Telegram alert, token from env not `factory.yaml` | SATISFIED | `from_environ` reads `TELEGRAM_BOT_TOKEN`; no token field in config (see CR-01 for error-path gap) |
| CLIENT-05 | Vendor shapes stop at client; typed errors; fakes | SATISFIED | grep clean outside clients; fakes + contract |
| ARCH-02 | Pure core makes no subprocess/network calls (re-scoped P2-D08) | SATISFIED | contract "pure core and store make no subprocess or network calls" kept |
| ARCH-03 | clients never import lifecycle/tick/each other | SATISFIED | two contracts kept |
| SEC-01 | Tokens never written to store, prompts or logs; redaction tested at each client | PARTIAL | Tests pass at each client; telegram error path leaks (CR-01). REQUIREMENTS.md marks Complete; should be reopened until CR-01 is fixed. |

### Anti-Patterns Found

TBD/FIXME/XXX/TODO grep over `clients/`, `ports.py`, `process.py`: none. `make verify` marker scan green. No stubs found.

| File | Pattern | Severity | Impact |
|------|---------|----------|--------|
| `clients/telegram.py` | Unredacted exception paths | BLOCKER | CR-01, see gaps |
| `clients/git.py:217` | `_ref` blocks only a leading dash (WR-01: refspec and protected-branch injection; latent, branch is `cf/<slug>` today) | WARNING | Advisory from review, not independently reproduced |
| `clients/git.py:191` | `diff --name-only` without `-z` quotes non-ASCII paths (WR-02) | WARNING | Advisory; wedges `continue_rebase` |
| `clients/git.py:90` | `continue_rebase` marker check skips already-staged files (WR-03) | WARNING | Advisory; contradicts decision-log claim |
| `clients/git.py:143` | `clean_up` "already gone" markers broad (WR-04) | WARNING | Advisory |
| `clients/t3.py:195` | Timeout on mutating call maps to `AgentIDEUnavailable` (WR-05) | WARNING | Advisory; double-send risk on retry, Phase 3 must handle |
| `clients/t3.py:243` | One bad thread aborts `find_thread` (WR-06) | WARNING | Advisory |
| several | Untested except branches (WR-07) | WARNING | Advisory |

WR-01..07 are carried as warnings (the review's findings, trusted but unreproduced here). None breaks a roadmap success criterion on its own. They should be filed as `docs/tech_debt/active/` items (WR-03 and WR-05 as must) or fixed before Phase 3 consumes the git and T3 clients.

TDD note: RED commits are absent for every plan (pre-commit hook runs `make verify`); tests and implementation were committed together. Advisory only, not a gap.

### Human Verification Required

1. **Live T3 smoke**
   - **Test:** `make factory.up`, then `make smoke`
   - **Expected:** both `tests/test_smoke_t3.py` tests pass against real t3 0.1.7
   - **Why human:** needs the docker container and a paid agent run; operator skipped it.
2. **Telegram live smoke (informational, deferred by roadmap)**
   - **Test:** set `TELEGRAM_BOT_TOKEN` and `CF_SMOKE_TELEGRAM_CHAT_ID`, run `make smoke`
   - **Expected:** send reaches the chat; bad-token error hides the token
   - **Why human:** real bot required.

### Gaps Summary

One blocker: SC4/SEC-01 is not fully achieved because `TelegramClient.send` leaks the token through uncaught `InvalidURL`/`ValueError` (reproduced). Everything else in the phase goal is delivered and wired: four typed clients, three fakes proven by a shared contract suite, import-linter contracts, `init` registration through the real `T3Client`, green `make verify`. The live t3 smoke run is outstanding for the operator and is a human item, not a gap. Close CR-01 (small fix plus tests), then re-verify; also decide whether to fix or file WR-01..07 before Phase 3.

---

_Verified: 2026-11-09_
_Verifier: Claude (gsd-verifier)_
