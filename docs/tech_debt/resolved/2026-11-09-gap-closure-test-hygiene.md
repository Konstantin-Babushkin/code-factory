# 02-08 tests: tautological fake case, timing-dependent socket helpers, thin Telegram failure log

Severity: nice
Effort: low
Status: resolved
Resolved in: T-0028 commit "test: make 02-08 socket helpers deterministic and fake parity honest"
Date: 2026-11-09
Source: gap-closure re-review of 3a8b61c..c2396f9 (IN-01, IN-02, IN-03)
Related files:
- tests/test_ports_contract.py:82-83, 133-140
- tests/http_stub.py:107-111
- tests/test_telegram_client.py:49-57
- src/code_factory/clients/telegram.py (generic failure branch)

## Context
(1) The contract-suite fake case scripts `AgentIDEOutcomeUnknown` and asserts it back, so it proves nothing about fake parity; only `thread send` is covered. (2) The connection-reset test relies on a 50 ms sleep, `full_backlog_url` on Linux SYN-drop with `listen(0)`, and `serve_raw` can block 5 s in `join`. (3) The generic Telegram failure branch logs no error type, so a TLS failure, reset or IncompleteRead leaves nothing to reproduce from.

## Why it matters
Flaky risk under load or on non-Linux; weaker reproduce-context on the Telegram error path.

## Next step
Revisit when any of these tests flakes, or when CI runs on non-Linux. Fix: Event instead of sleep, `skipif` non-Linux for the backlog test, `extra={"error_type": type(error).__name__}` on the warning, name or script the fake case.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
