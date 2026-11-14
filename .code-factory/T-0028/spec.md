# T-0028 spec — 02-08 test hygiene (IN-01, IN-02, IN-03)

Source: docs/tech_debt/active/2026-11-09-gap-closure-test-hygiene.md (Severity nice, Effort low).

## Goal
Remove three weak spots in the test suite and one in the Telegram client log:

1. **Fake parity case (tests/test_ports_contract.py, tests/fakes.py).** Today `fake_ide`
   scripts `ide.error = AgentIDEOutcomeUnknown("thread send", "timed out")` and the
   contract test asserts the same value back, which proves nothing. Fix: give
   `FakeAgentIDE` a send-specific knob `is_send_timing_out: bool = False`. When true,
   `FakeAgentIDE.send` raises an `AgentIDEOutcomeUnknown` that the fake builds itself
   with operation `"thread send"` (other methods unaffected). `fake_ide` sets that knob
   instead of constructing the error. `test_ports_contract.py` no longer constructs
   `AgentIDEOutcomeUnknown(...)` anywhere. The existing `ide.error` mechanism stays for
   other tests (test_stage_agent.py, test_tick_crash.py unchanged).
2. **Reset helper (tests/http_stub.py `_answer_once`).** Replace the `time.sleep(0.05)`
   before the linger-0 reset with a `threading.Event` handshake: the reset happens
   only after the event is set (bounded `wait(timeout=...)`, a few seconds). The event
   must be set once the client has parsed the response headers — e.g. the test
   (or `serve_raw`) wraps `http.client.HTTPResponse.begin` via `monkeypatch` to set it
   after the original returns. Implementer picks the exact wiring; the only remaining
   `time.sleep` in http_stub.py is the `Reply.delay_seconds` one.
3. **serve_raw exit (tests/http_stub.py).** Leaving `serve_raw` when no client ever
   connected must not block on `thread.join(timeout=5)`: unblock `accept()` (e.g.
   `listener.shutdown`/close before join, or a listener timeout) and have the server
   thread exit quietly on that OSError (pytest runs with `filterwarnings = error`,
   so an unhandled thread exception fails the run). Exit must take < 1 s.
4. **Connect-timeout test (tests/test_telegram_client.py).** Mark
   `test_send_reports_a_connect_timeout` with
   `@pytest.mark.skipif(sys.platform != "linux", reason=...)` — `full_backlog_url`
   relies on Linux dropping SYNs on a full `listen(0)` queue.
5. **Telegram generic failure log (src/code_factory/clients/telegram.py).** The
   `except (OSError, HTTPException, ValueError)` branch passes the exception class name
   to the `"telegram send failed"` warning as `extra={"error_type": type(error).__name__}`.
   Other branches keep their current extras. Error message text and redaction
   behaviour unchanged. Existing tests for truncated body (IncompleteRead) and
   reset-mid-body assert the `error_type` attribute on the warning record.
6. Resolve the debt item: `Status: resolved`, `Resolved in: <sha>`, `git mv` to
   `docs/tech_debt/resolved/`, move the INDEX row — same commit as the fix.

## Non-goals
- No change to T3Client, the AgentIDE port, or FakeAgentIDE's generic `error` knob.
- No new log fields on HTTPError / timeout / URLError branches.
- No CI or non-Linux runner setup; no replacement for `full_backlog_url` on other OSes.
- No refactor of `serve` (the HTTP-server helper).

## Acceptance checks
1. `grep -c "AgentIDEOutcomeUnknown(" tests/test_ports_contract.py` -> expected: `0`
2. `grep -c 'AgentIDEOutcomeUnknown("thread send"' tests/fakes.py` -> expected: `1`
3. `uv run pytest -q tests/test_ports_contract.py -k unknown_outcome` -> expected: last line starts with `2 passed`
4. `grep -c "time\.sleep" tests/http_stub.py` -> expected: `1`; and `grep -n "time\.sleep" tests/http_stub.py | grep -c delay_seconds` -> expected: `1`
5. `grep -c "threading.Event" tests/http_stub.py tests/test_telegram_client.py | awk -F: '{s+=$2} END {print (s>=1)}'` -> expected: `1`
6. `for i in $(seq 20); do uv run pytest -q -p no:cacheprovider tests/test_telegram_client.py -k reset_mid_body | tail -1; done | grep -c "^1 passed"` -> expected: `20`
7. `cd tests && uv run python -c "import time,http_stub
t=time.monotonic()
with http_stub.serve_raw(b''): pass
print(time.monotonic()-t < 1)"` -> expected: `True`
8. `grep -B3 "def test_send_reports_a_connect_timeout" tests/test_telegram_client.py | grep -cE 'skipif\(\s*sys\.platform'` -> expected: `1`
9. From `tests/`, run with proxy vars unset (`env -u http_proxy -u HTTP_PROXY -u https_proxy -u HTTPS_PROXY -u all_proxy -u ALL_PROXY uv run python -`) this script:
   ```
   import logging
   from http_stub import serve_raw
   from code_factory.clients.telegram import TelegramClient
   from code_factory.ports import NotifierError
   records = []
   class H(logging.Handler):
       def emit(self, r): records.append(r)
   logging.getLogger("code_factory.clients.telegram").addHandler(H())
   with serve_raw(b'HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{"ok"') as url:
       try:
           TelegramClient(token="1:X", destination="1", timeout_seconds=2, base_url=url).send("x")
       except NotifierError:
           pass
   print([getattr(r, "error_type", None) for r in records if r.getMessage() == "telegram send failed"])
   ```
   -> expected: `['IncompleteRead']`
10. `grep -c '"error_type"' tests/test_telegram_client.py` -> expected: a number `>= 2`
11. `test -f docs/tech_debt/resolved/2026-11-09-gap-closure-test-hygiene.md && ! test -e docs/tech_debt/active/2026-11-09-gap-closure-test-hygiene.md && grep -c "^Status: resolved" docs/tech_debt/resolved/2026-11-09-gap-closure-test-hygiene.md` -> expected: `1`
12. `make verify` -> expected: exits 0, pytest summary line shows `passed` and no `failed`/`error`.

Baselines on main (verified): check 7 prints `False` (~5 s), check 9 prints `[None]`, check 4 first count is `2`.

## Open questions
None.
