---
phase: 02-clients
reviewed: 2026-11-09T00:00:00Z
depth: standard
files_reviewed: 25
files_reviewed_list:
  - Makefile
  - pyproject.toml
  - src/code_factory/clients/__init__.py
  - src/code_factory/clients/git.py
  - src/code_factory/clients/github.py
  - src/code_factory/clients/t3.py
  - src/code_factory/clients/telegram.py
  - src/code_factory/cli.py
  - src/code_factory/models.py
  - src/code_factory/operations.py
  - src/code_factory/ports.py
  - src/code_factory/process.py
  - tests/fakes.py
  - tests/http_stub.py
  - tests/redaction.py
  - tests/stubs.py
  - tests/test_architecture.py
  - tests/test_git_client.py
  - tests/test_github_client.py
  - tests/test_ports_contract.py
  - tests/test_process.py
  - tests/test_smoke_t3.py
  - tests/test_smoke_telegram.py
  - tests/test_t3_client.py
  - tests/test_telegram_client.py
findings:
  critical: 1
  warning: 7
  info: 7
  total: 15
status: issues_found
---

# Phase 2: Code Review Report

**Depth:** standard
**Status:** issues_found

## Summary

The clients are in good shape. Argv construction uses `--flag=value` and stdin throughout. Import contracts hold. `make verify` is green (858 tests; clients about 98% branch coverage).

There is one real token leak: the Telegram client breaks its own "NotifierError never carries the URL" guarantee. The git client's input guards and conflict handling have gaps. The T3 client conflates "not delivered" with "timed out". Several `except` branches are untested.

## Critical Issues

### CR-01: Telegram token leaks through exceptions that are not caught

**File:** `src/code_factory/clients/telegram.py:51-82` (also 101)
**Issue:** `send()` only catches `HTTPError`, `TimeoutError`, `URLError` and `OSError`. Two other classes of exception escape raw.

- The bot token is embedded in the request path. `http.client.InvalidURL` is not an `OSError`, so it escapes. Its message contains the path.
- Reproduced with `TelegramClient(token="abc\n", ...).send("x")`:
  ```
  InvalidURL "URL can't contain control characters. '/botabc\n/sendMessage' ..."
  ```
  The same happens for a space or NUL in the token.
- `from_environ` does not strip the token. A trailing newline from a secret file or `.env` is a likely misconfiguration.
- The escaped exception is not a `NotifierError` and is not redacted. It reaches the CLI traceback and logs, which breaks P2-D09 and SC4.
- `http.client.IncompleteRead` and `BadStatusLine` are `HTTPException`, not `OSError`. They can come from `response.read()` and from `error.read()` in `_http_failure`, where only `ValueError` is caught. Those paths also escape as non-`NotifierError`.
- `Request(...)` raises `ValueError("unknown url type: <url>")` for a bad `base_url`, with the same leak.

**Fix:**
```python
from http.client import HTTPException

def from_environ(...):
    token = (environ.get(TOKEN_ENV) or "").strip()
    if not token:
        raise NotifierError(MISSING_TOKEN)
    ...

def send(self, text: str) -> None:
    try:
        request = Request(...)
        with urlopen(request, timeout=self._timeout_seconds) as response:
            ...
    except HTTPError as error: ...
    ...
    except (OSError, HTTPException, ValueError) as error:
        raise self._failure(self._unreachable_detail(error)) from None
```
Also wrap `error.read()` in `_http_failure` with `except (ValueError, OSError, HTTPException)`. Add tests with a token containing `\n` and a server that truncates the body. `_failure` already redacts the token, so the detail string is safe once it is routed there.

## Warnings

### WR-01: `_ref` only blocks a leading dash, so refspec and protected-branch injection get through

**File:** `src/code_factory/clients/git.py:217-219` (used at 80, 131, 142)
**Issue:**
- `push` passes `branch` as a refspec. A branch like `HEAD:refs/heads/main` or `a:b` becomes `git push --force-with-lease origin HEAD:refs/heads/main`, a force-push to another ref.
- `clean_up` runs `branch -D <branch>` and `push origin --delete <branch>`. Nothing stops `branch == "main"` or the base ref, which would delete the remote default branch.
- Today `branch` comes from `cf/<slug>`, so the risk is latent. The method is named as the guard, so it should actually guard.

**Fix:** Validate with a strict pattern, for example `^[A-Za-z0-9][A-Za-z0-9._/-]*$` with no `:`, `..`, whitespace or trailing `/`. Push `refs/heads/{branch}:refs/heads/{branch}` explicitly. In `clean_up`, refuse any branch that does not start with the factory prefix.

### WR-02: Non-ASCII conflicted filenames come back quoted, which wedges `continue_rebase`

**File:** `src/code_factory/clients/git.py:191-195`
**Issue:**
- `git diff --name-only` quotes unusual paths by default (`core.quotePath=true`).
- Reproduced: a conflict on `café.txt` printed `"caf\303\251.txt"` with the quotes.
- `Conflict.files` then carries the escaped string to the agent.
- `continue_rebase` calls `_has_markers(worktree / name)`, which is false for a path that does not exist, so the marker check is skipped.
- Then `git add -A -- '"caf\303\251.txt"'` fails with a pathspec error and raises `GitError`. The rebase stays in progress.

**Fix:** Use `diff --name-only -z --diff-filter=U` and split on `\0`. Add a test with a non-ASCII filename.

### WR-03: `continue_rebase` marker guard misses files the agent already staged

**File:** `src/code_factory/clients/git.py:90-103`
**Issue:**
- Markers are only checked in files that are still unmerged. Once the agent runs `git add file`, the file leaves the unmerged set.
- A staged file that still contains `<<<<<<<` is committed silently.
- This contradicts the decision-log claim that `continue_rebase` refuses while conflict markers remain.

**Fix:** Before `rebase --continue`, run `git diff --cached --check`. It exits non-zero on leftover conflict markers. Alternatively scan every file in `git diff --name-only -z --cached`. Add a test where the agent stages a file that still has markers.

### WR-04: `clean_up` treats broad errors as "already gone" and can leave a directory behind

**File:** `src/code_factory/clients/git.py:28, 143-161`
**Issue:**
- `"No such file or directory"` matches any ENOENT message. That includes `fatal: cannot change to '<checkout>'` for a wrong checkout path, which is a real error.
- `"is not a working tree"` is treated as success. If the directory exists but is no longer registered, for example after an earlier prune, it stays on disk.
- The method still logs `task git state removed`, which is a silent partial success.

**Fix:**
- Match the specific git wording only.
- After the steps, assert `not worktree.exists()`, or `shutil.rmtree` an unregistered leftover under the worktree root.
- Do not log "removed" while the directory remains.

### WR-05: T3 timeout is reported as `AgentIDEUnavailable`, the same as "server not reachable"

**File:** `src/code_factory/clients/t3.py:195-211, 267-268`
**Issue:**
- A `ProcessTimeoutError` on `thread send` or `thread start` may happen after t3 accepted the message. It maps to the same `AgentIDEUnavailable` as "no server", where nothing happened.
- A caller treating `Unavailable` as safe to retry will double-send. `send` has no lookup tool equivalent to `find_thread`.
- This conflicts with the invariant that a crash plus rerun must not double-dispatch.

**Fix:** Raise a distinct subclass, for example `AgentIDEOutcomeUnknown`, for timeouts on mutating calls. Document that the caller must call `show().latest_run_id` before resending. Keep `Unavailable` for the server-down markers and a missing binary.

### WR-06: One bad unrelated thread aborts the whole branch lookup

**File:** `src/code_factory/clients/t3.py:243-254`
**Issue:**
- The second loop calls `self.show()` for up to 50 threads. Only `ThreadNotFound` is skipped.
- A thread with an unknown status, a missing `updatedAt` or odd output raises `AgentIDEError` and fails `find_thread`.
- That also fails `start_thread` for every task. One stale or foreign thread blocks all new work, and no retry will fix it.
- Failing closed is defensible for replay-safety, but there is no bound and no signal.

**Fix:** For threads other than the one being matched, log a warning with the thread id and continue. Raise only if no thread matched and at least one scan error occurred, so the caller knows the answer is uncertain.

### WR-07: Several `except` branches are untested (known telegram gap plus four more)

**File:** `src/code_factory/clients/telegram.py:76-78, 96`; `src/code_factory/clients/git.py:211-212, 98->102`; `src/code_factory/clients/t3.py:152-153`
**Issue:** Coverage run on `clients/` and `process.py` shows these as uncovered:
- telegram `except OSError` in `send`
- telegram `_unreachable_detail` with a `TimeoutError` reason (a connect timeout, which differs from the read timeout the current test hits)
- git `_run` `ProcessError` mapping (missing git binary)
- t3 `find_thread` bad-shape branch
- git `continue_rebase` where no files are unmerged

New behavior must ship with its tests.

**Fix:**
- Telegram `OSError`: a server that resets mid-body. A stub that sends a short `Content-Length` and closes would also exercise the `IncompleteRead` path from CR-01.
- Telegram connect timeout: a non-routable address with a tiny timeout.
- Git `_run` mapping: a bogus `argv_prefix`.
- T3 bad shape: `Route("thread list *", stdout="{}")`.
- Git no-unmerged path: a test where the agent already staged everything, which also covers WR-03.

## Info

### IN-01: `ProcessStartError` blames the program when `cwd` is missing

**File:** `src/code_factory/process.py:72-77`; caller `src/code_factory/clients/github.py:162-168`
**Issue:** A missing `cwd` makes `subprocess.run` raise `FileNotFoundError`. The error reads "cannot start gh: No such file or directory", which points at the binary instead of the checkout.
**Fix:** Include `cwd` presence in the reason, or check `cwd.is_dir()` first and raise a clear message.

### IN-02: Timeout kills only the direct child

**File:** `src/code_factory/process.py:54-71`
**Issue:** `subprocess.run` kills only the direct child. Helpers such as `git-remote-https` or ssh survive. A SIGKILLed `git rebase` or `commit` can also leave a stale `index.lock`, so the next replay fails with a confusing error.
**Fix:** Use `Popen(start_new_session=True)` and `os.killpg` on timeout. Document or handle the stale lock in the git client.

### IN-03: Redaction is env-only and substring-only

**File:** `src/code_factory/process.py:95-106`
**Issue:**
- In the container (`infra/factory/entrypoint.sh`) the GitHub token lives in gh's config file, not in env. `secret_values(os.environ)` returns nothing for it, so redaction of gh and git output relies on that output never echoing it.
- Very short secret values, such as `KEY=1`, would redact common characters everywhere.
- Encoded variants are not covered.

**Fix:** Skip secrets shorter than about 8 characters. Optionally read the token from the gh config at startup, or note the reliance in the decision log.

### IN-04: T3 positional arguments are not guarded against a leading dash

**File:** `src/code_factory/clients/t3.py:134, 170, 198, 215`
**Issue:** `thread_id` and `str(checkout)` are passed positionally. A value starting with `-` would be parsed as an option. `GitClient._ref` guards this, but the T3 client does not.
**Fix:** Validate `thread_id` against `^[\w:.-]+$` and a non-dash first character. Insert `--` where the t3 CLI allows it.

### IN-05: Telegram has no 4096-character cap

**File:** `src/code_factory/clients/telegram.py:56-62`
**Issue:** An alert built from `last_message` longer than Telegram's limit gets HTTP 400, which becomes a `NotifierError`. The alert is lost exactly when a long agent message is the thing to report.
**Fix:** Truncate to the limit with an ellipsis before sending, and log the truncation.

### IN-06: The gh-stub contract cases for "open blocks, closed does not" only test the stub

**File:** `tests/test_ports_contract.py:236-250, 278-291`
**Issue:** The stub's `pr create` route is chosen by the same predicate (`is_head_open`) the test asserts, so the client's own logic is barely exercised. The client only classifies on the fixture text, which is also covered in `test_github_client`.
**Fix:** Keep these as parse and classification checks. Do not count them as proof of "closed PR does not block", since gh decides that in reality.

### IN-07: Telegram bad-token smoke test needs real credentials it does not use

**File:** `tests/test_smoke_telegram.py:18-22, 33-47`
**Issue:** `smoke_chat_id()` skips unless the real `TELEGRAM_BOT_TOKEN` is set, but the bad-token test uses a fake token. It could run with only a chat id.
**Fix:** Split the skip condition so the bad-token test does not require `TOKEN_ENV`.

---

_Reviewed: 2026-11-09_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_

---

# Gap-closure re-review (3a8b61c, ca8bb8b, c2396f9) — 2026-11-09

Reviewer: gsd-code-reviewer, deep. `make verify` green. Status: issues_found, 0 critical, 3 warning, 5 info.

CR-01, WR-03 (staged markers) and WR-05 (T3 timeout) confirmed closed on the main path. No path found where the raw, stripped, repr-escaped or URL-encoded token reaches a message, log line, or str/repr of the raised error.

| ID | Finding | Disposition |
|----|---------|-------------|
| WR-01 | Token reachable via `NotifierError.__context__` (`raise ... from None` inside `except` keeps `__context__`) | Fixed: failures are raised outside the handlers; tests assert `__context__ is None` |
| WR-02 | `continue_rebase` scan/staging covers every path of the replayed commit (non-UTF-8 paths, argv size, quoted vs raw names) | Filed `must`: `docs/tech_debt/active/2026-11-09-continue-rebase-scans-whole-replayed-commit.md` |
| WR-03 | `AgentIDEOutcomeUnknown` has no consumer; covers idempotent `project add`; log lacks ids | Filed `must`: `docs/tech_debt/active/2026-11-09-t3-outcome-unknown-has-no-consumer.md` |
| IN-01..03 | Tautological fake case, timing-dependent socket helpers, thin Telegram failure log | Filed `nice`: `docs/tech_debt/active/2026-11-09-gap-closure-test-hygiene.md` |
| IN-04 | `MUTATING_OPERATIONS` couples to free-text operation strings | Filed with WR-03 item |
| IN-05 | `_run` handler order decides timeout vs start-error classification | Accepted as is |
