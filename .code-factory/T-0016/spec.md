# T-0016 spec: bound the numbers in factory.yaml

## Goal
`factory.yaml` refuses out-of-range numbers when it loads, so a typo can't quietly change how the conveyor handles failures. Today these fields take any number (`src/code_factory/models.py`):

| Field | Today | New bound | Pydantic message |
|---|---|---|---|
| `FactoryConfig.max_attempts_per_stage` | `int = 3` | `Field(default=3, ge=1)` | `Input should be greater than or equal to 1` |
| `FactoryConfig.stall_timeout_minutes` | `int = 15` | `Field(default=15, ge=1)` | `Input should be greater than or equal to 1` |
| `BackoffConfig.base_seconds` | `int = 60` | `Field(default=60, ge=0)` | `Input should be greater than or equal to 0` |
| `BackoffConfig.max_seconds` | `int = 1800` | `Field(default=1800, ge=0)` | `Input should be greater than or equal to 0` |
| `BudgetConfig.per_task` | `float \| None = None` | `Field(default=None, gt=0)` (None still means no cap) | `Input should be greater than 0` |
| `BudgetConfig.per_day` | `float \| None = None` | `Field(default=None, gt=0)` (None still means no cap) | `Input should be greater than 0` |

Defaults stay the same. `null` budgets are still accepted and still mean "no cap" (commit 97d4755, L24).
The refusal comes through the existing `TaskStore.load_config` -> `ConfigError` path. Every command that loads config
(for example `code-factory lifecycle check`) prints `code-factory: <path>: invalid config: <loc>: <msg>` and exits 1.
No new error path is added.

## Required changes
1. Add the six bounds above in `src/code_factory/models.py`. Follow the file's existing style (`Field(default=..., ge=...)`, as on `max_running`).
2. Tests in `tests/test_models.py`, one load test per field. Each test rejects the first bad value (`0` for the `ge=1` fields, `-1` for the backoff fields, `0` and a negative for the budgets) with `ValidationError`, and accepts the boundary (`1`, `0`, a small positive like `0.01`). Also test that the budgets accept `None`. Parametrized tests are fine.
3. Resolve the debt item. Set `Status: resolved` and add the fix commit sha. `git mv docs/tech_debt/active/2026-11-10-config-numbers-unbounded.md docs/tech_debt/resolved/`. Move its row from the active section to the resolved section of `docs/tech_debt/INDEX.md`. All of this goes in the same commit as the fix (AGENTS.md).
4. `make verify` passes.

## Non-goals
- No cross-field rule such as `max_seconds >= base_seconds`. It isn't in the brief; file an idea if it seems worth having.
- No upper bounds on any of the six fields.
- No changes to other numeric fields (already bounded with `PositiveInt` / `ge`), to `prices`, or to the error message format.
- No change to how backoff, stall detection, attempts or budgets behave at runtime.
- No decision-log entry. This is validation tightening and changes no locked decision.

## Acceptance checks
Run from the repo root. Each check uses a fresh temp task store that holds only `factory.yaml`.

1. `d=$(mktemp -d); printf 'target: {repo_url: x}\nmax_attempts_per_stage: 0\n' > "$d/factory.yaml"; uv run code-factory --tasks-dir "$d" lifecycle check 2>&1 | grep -E 'invalid config|pipeline ok'; echo "exit=${PIPESTATUS[0]}"` -> expected: a line containing `invalid config: max_attempts_per_stage: Input should be greater than or equal to 1`, then `exit=1`
2. Same as 1 but `stall_timeout_minutes: 0` -> expected: `invalid config: stall_timeout_minutes: Input should be greater than or equal to 1`, `exit=1`
3. Same but `backoff: {base_seconds: -1}` -> expected: `invalid config: backoff.base_seconds: Input should be greater than or equal to 0`, `exit=1`
4. Same but `backoff: {max_seconds: -1}` -> expected: `invalid config: backoff.max_seconds: Input should be greater than or equal to 0`, `exit=1`
5. Same but `budget_usd: {per_task: 0}` -> expected: `invalid config: budget_usd.per_task: Input should be greater than 0`, `exit=1`
6. Same but `budget_usd: {per_day: -5}` -> expected: `invalid config: budget_usd.per_day: Input should be greater than 0`, `exit=1`
7. Boundary values load: `d=$(mktemp -d); printf 'target: {repo_url: x}\nmax_attempts_per_stage: 1\nstall_timeout_minutes: 1\nbackoff: {base_seconds: 0, max_seconds: 0}\nbudget_usd: {per_task: 0.01, per_day: 0.01}\n' > "$d/factory.yaml"; uv run code-factory --tasks-dir "$d" lifecycle check 2>&1 | grep -E 'invalid config|pipeline ok'; echo "exit=${PIPESTATUS[0]}"` -> expected: `pipeline ok (default): ...`, `exit=0`
8. Null budgets and defaults load: the same command with `budget_usd: {per_task: null, per_day: null}`, then again with only the `target` line -> expected: both print `pipeline ok (default): ...` and `exit=0`
9. `test -f docs/tech_debt/resolved/2026-11-10-config-numbers-unbounded.md && test ! -e docs/tech_debt/active/2026-11-10-config-numbers-unbounded.md && grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-10-config-numbers-unbounded.md` -> expected: `1`
10. `make verify; echo "exit=$?"` -> expected: the pytest summary line shows `passed` with no `failed`, then `exit=0`

All checks were dry-run against a trial patch of the six `Field` bounds (since reverted). Checks 1-8 gave exactly the outputs above.

## Open questions
None.
