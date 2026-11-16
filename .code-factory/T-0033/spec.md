# T-0033 spec — name T3 mutating operations once; log context on "outcome unknown"

## Goal
In `src/code_factory/clients/t3.py`:
1. Add module constants `THREAD_START = "thread start"` and `THREAD_SEND = "thread send"`.
   `MUTATING_OPERATIONS = frozenset({THREAD_START, THREAD_SEND})`. `start_thread` and `send`
   use the constants (`operation = THREAD_START` / `THREAD_SEND`). The literals
   `"thread start"` / `"thread send"` appear exactly once each in the module.
2. The `"t3 call outcome unknown"` warning keeps `extra["result"] = operation` (existing test
   relies on it) and adds context: `branch=<spec.branch>` on a `thread start` timeout,
   `thread_id=<thread_id>` on a `thread send` timeout. No other extra keys required; do not add
   `branch` to send or `thread_id` to start (the client doesn't know them). Mechanism is free
   (e.g. optional keyword context passed through `_run` -> `_timeout_failure`); keep mypy strict,
   no `Any`.
3. Extend `tests/test_t3_client.py::test_a_timeout_on_a_mutating_call_is_outcome_unknown` to
   assert the new field (BRANCH for start, THREAD_ID for send).
4. Resolve the debt item: `Status: resolved` + commit sha, `git mv` to
   `docs/tech_debt/resolved/`, move the INDEX row — same commit as the fix.

## Non-goals
- No enum/StrEnum for all operations ("thread list", "thread show", ... stay literals).
- No change to error types, retry, or tick behavior.
- No rename of the `result` log key.

## Acceptance checks
1. `grep -c '"thread start"' src/code_factory/clients/t3.py; grep -c '"thread send"' src/code_factory/clients/t3.py` -> expected: `1` then `1`.
2. `grep -cE 'operation = "thread (start|send)"' src/code_factory/clients/t3.py` -> expected: `0`.
3. `uv run python -c 'from code_factory.clients import t3; assert t3.MUTATING_OPERATIONS == {t3.THREAD_START, t3.THREAD_SEND}; print(t3.THREAD_START + "|" + t3.THREAD_SEND)'` -> expected: `thread start|thread send`.
4. `bash .code-factory/T-0033/probe_outcome_unknown.sh 2>/dev/null | grep -c -x -e 'thread start | thread start | cf/T-0001-probe | None' -e 'thread send | thread send | None | thr-probe'` -> expected: `2`.
   (Probe: stub t3 that hangs on the given call, 0.5s timeout; prints `<call> | result | branch | thread_id` of the warning record. Before the fix it prints `None | None`.)
5. `uv run pytest tests/test_t3_client.py -k outcome_unknown -q` -> expected: last line contains `2 passed`, and the test body asserts `branch`/`thread_id` on the record.
6. `test -f docs/tech_debt/resolved/2026-11-09-t3-operation-names-are-free-text.md && test ! -e docs/tech_debt/active/2026-11-09-t3-operation-names-are-free-text.md && grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-09-t3-operation-names-are-free-text.md` -> expected: `1`.
7. `make verify` -> expected: exit 0.

## Open questions
None.
