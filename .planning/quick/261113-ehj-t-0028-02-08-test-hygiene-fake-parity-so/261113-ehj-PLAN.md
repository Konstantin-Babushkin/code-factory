# T-0028 plan

One commit at the end (`test: make 02-08 socket helpers deterministic and fake parity honest`),
covering steps 1-6. Run `make verify` before committing.

## Step 1 — fake builds its own send timeout (spec item 1; checks 1-3)
Files: `tests/fakes.py`, `tests/test_ports_contract.py`.
- `FakeAgentIDE`: add field `is_send_timing_out: bool = False` (after `archive_error`).
- `FakeAgentIDE.send`: after `self._raise_scripted_error()`, add
  `if self.is_send_timing_out: raise AgentIDEOutcomeUnknown("thread send", "timed out")`.
  Import `AgentIDEOutcomeUnknown` from `code_factory.ports` in fakes.py if not already.
- `fake_ide` in test_ports_contract.py: replace `ide.error = AgentIDEOutcomeUnknown(...)`
  with `ide.is_send_timing_out = True`. Keep the `AgentIDEOutcomeUnknown` import only if
  still used (it is, in `pytest.raises`).
Check: `grep -c "AgentIDEOutcomeUnknown(" tests/test_ports_contract.py` -> 0;
`grep -c 'AgentIDEOutcomeUnknown("thread send"' tests/fakes.py` -> 1;
`uv run pytest -q tests/test_ports_contract.py -k unknown_outcome` -> `2 passed`.

## Step 2 — Event handshake for the reset (spec item 2; checks 4-6)
Files: `tests/http_stub.py`, `tests/test_telegram_client.py`.
- Replace `serve_raw(reply, *, is_reset: bool = False)` with
  `serve_raw(reply, *, reset_after: threading.Event | None = None)`; pass it to `_answer_once`.
- `_answer_once`: after `sendall`, `if reset_after is not None:` ->
  `reset_after.wait(timeout=5)` then the existing `SO_LINGER` setsockopt (keep its comment).
  Delete `time.sleep(0.05)`. `import time` stays (used by `Reply.delay_seconds`).
- Reset test (`test_send_reports_a_connection_reset_mid_body_without_the_token`): add
  `monkeypatch: pytest.MonkeyPatch` param; `headers_read = threading.Event()`;
  wrap `http.client.HTTPResponse.begin`:
  ```
  original = http.client.HTTPResponse.begin
  def begin(response: http.client.HTTPResponse) -> None:
      original(response)
      headers_read.set()
  monkeypatch.setattr(http.client.HTTPResponse, "begin", begin)
  ```
  then `serve_raw(reply, reset_after=headers_read)`. Comment one line of *why*: reset
  only after the client parsed headers, so it lands mid-body (else urllib wraps it as
  URLError). Prototype verified: client gets ConnectionResetError, 3/3 runs.
Check: sleep greps (1 / 1), Event grep (1), 20x reset loop -> 20.

## Step 3 — serve_raw exits promptly (spec item 3; check 7)
File: `tests/http_stub.py`.
- `_answer_once`: wrap `listener.accept()` in `try/except OSError: return` (listener shut
  down without a client; must not raise — `filterwarnings = error`).
- `serve_raw` finally: `with contextlib.suppress(OSError): listener.shutdown(socket.SHUT_RDWR)`
  before `thread.join(timeout=5)`. On Linux this wakes `accept()` (verified: < 1 s).
  Comment: why shutdown — close() alone does not wake a blocked accept().
Check: check 7 prints `True`; existing serve_raw tests still pass.

## Step 4 — skip connect-timeout test off Linux (spec item 4; check 8)
File: `tests/test_telegram_client.py`.
- `import sys`; decorate `test_send_reports_a_connect_timeout` with
  `@pytest.mark.skipif(sys.platform != "linux", reason="full_backlog_url relies on Linux dropping SYNs on a full accept queue")`
  (single line or wrapped — the `skipif(sys.platform` text must sit within 3 lines above `def`).
Check: check 8 -> 1.

## Step 5 — error_type on the generic Telegram failure (spec item 5; checks 9-10)
Files: `src/code_factory/clients/telegram.py`, `tests/test_telegram_client.py`.
- `_failure(self, detail, http_status=None, error_type: str | None = None)`; build extra
  as `dict[str, int | str]`: add `http_status` if set, `error_type` if set.
- Generic `except (OSError, HTTPException, ValueError) as error` branch: pass
  `error_type=type(error).__name__`. Other branches unchanged.
- Tests: in the truncated-body test assert the single `"telegram send failed"` record has
  `vars(record)["error_type"] == "IncompleteRead"`; in the reset test assert
  `== "ConnectionResetError"`. (Small helper `failure_record(caplog)` allowed.)
Check: check 9 script -> `['IncompleteRead']`; `grep -c '"error_type"' tests/test_telegram_client.py` >= 2.

## Step 6 — resolve the debt item (check 11)
- Edit `docs/tech_debt/active/2026-11-09-gap-closure-test-hygiene.md`: `Status: resolved`,
  add `Resolved in: <sha>` line under Status; `git mv` to `docs/tech_debt/resolved/`.
- `docs/tech_debt/INDEX.md`: move line 42 row from `## Active` to `## Resolved`, link path
  `resolved/...`, matching that section's row format.
- Sha line follows repo convention (resolved files cite the commit by message):
  `Resolved in: T-0028 commit "test: make 02-08 socket helpers deterministic and fake parity honest"`.
Check: check 11 -> 1.

## Step 7 — gate
`make verify` -> exit 0, no failed/error. Then commit (Conventional Commits, attribution line).

## No rollback concerns
Test-only changes plus a log field; revert = `git revert <sha>`.
