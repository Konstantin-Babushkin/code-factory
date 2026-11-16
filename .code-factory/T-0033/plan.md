# T-0033 plan

Spec: .code-factory/T-0033/spec.md. One commit: `refactor(t3): name mutating operations once and log their context`.

## Step 1 — constants (src/code_factory/clients/t3.py)
Next to `MUTATING_OPERATIONS` (line ~58):
```python
THREAD_START = "thread start"
THREAD_SEND = "thread send"
MUTATING_OPERATIONS = frozenset({THREAD_START, THREAD_SEND})
```
`start_thread`: `operation = THREAD_START`. `send`: `operation = THREAD_SEND`.
Check: `grep -c '"thread start"' src/code_factory/clients/t3.py` -> 1; same for send -> 1;
`grep -cE 'operation = "thread (start|send)"' ...` -> 0.

## Step 2 — context on the warning (same file)
- `_run(self, operation, args, stdin_text=None, context: Mapping[str, str] | None = None)`;
  pass `context` to `_timeout_failure(operation, error, context)` in the `ProcessTimeoutError` branch.
  (`Mapping` from `collections.abc`; add to the existing import if absent.)
- `_timeout_failure(self, operation: str, error: ProcessTimeoutError, context: Mapping[str, str] | None) -> AgentIDEError`:
  warning becomes `logger.warning("t3 call outcome unknown", extra={"result": operation, **(context or {})})`.
  Non-mutating branch unchanged.
- `start_thread`: `self._run(operation, [*args, "--json"], stdin_text=message, context={"branch": spec.branch})`.
- `send`: `self._run(operation, [...], stdin_text=message, context={"thread_id": thread_id})`.
- No other caller passes `context`.
Check: `bash .code-factory/T-0033/probe_outcome_unknown.sh 2>/dev/null | grep -c -x -e 'thread start | thread start | cf/T-0001-probe | None' -e 'thread send | thread send | None | thr-probe'` -> 2.

## Step 3 — test (tests/test_t3_client.py)
In `test_a_timeout_on_a_mutating_call_is_outcome_unknown` add a third parametrize field
`context: dict[str, str]`: `{"branch": BRANCH}` for thread-start, `{"thread_id": THREAD_ID}` for thread-send.
After the existing `result` assert:
```python
for key, value in context.items():
    assert vars(unknown[0])[key] == value
```
Check: `uv run pytest tests/test_t3_client.py -k outcome_unknown -q` -> `2 passed`.

## Step 4 — resolve debt
- Edit docs/tech_debt/active/2026-11-09-t3-operation-names-are-free-text.md: `Status: resolved`, add line after it:
  `Resolved in: commit "refactor(t3): name mutating operations once and log their context" (T-0033)`.
- `git mv` it to docs/tech_debt/resolved/.
- docs/tech_debt/INDEX.md: remove the `[nice] [T3 operation names ...](active/...)` row; append
  `- [nice] [T3 operation names are free-text literals duplicated in MUTATING_OPERATIONS](resolved/2026-11-09-t3-operation-names-are-free-text.md)` at the end of the resolved list.
Check: spec check 6 -> 1.

## Step 5 — gate and commit
`make verify` -> exit 0. Commit code, test, debt move and .code-factory/T-0033/ (spec, probe — check 4 needs the probe) in one commit.

## Rollback
Single commit; `git revert <sha>`. No task-state or git-behaviour changes.
