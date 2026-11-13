# T-0016 plan: bound the numbers in factory.yaml

Spec: `.code-factory/T-0016/spec.md`. One commit (code + tests + debt move together, per AGENTS.md).

## Step 1: add the bounds (`src/code_factory/models.py`)
- `BackoffConfig`: `base_seconds: int = Field(default=60, ge=0)`, `max_seconds: int = Field(default=1800, ge=0)`.
- `BudgetConfig`: `per_task: float | None = Field(default=None, gt=0)`, `per_day: float | None = Field(default=None, gt=0)`.
- `FactoryConfig`: `stall_timeout_minutes: int = Field(default=15, ge=1)`, `max_attempts_per_stage: int = Field(default=3, ge=1)`.
- `Field` is already imported. Keep the defaults as they are. Change nothing else.
- Check: acceptance checks 1-8 from the spec (temp store + `uv run code-factory --tasks-dir "$d" lifecycle check`).

## Step 2: load tests (`tests/test_models.py`)
- Add these `pytest.param`s to the existing `test_config_rejects_malformed_input` list (it uses `config_data_with`), each with an `id`:
  - `max_attempts_per_stage=0`, `stall_timeout_minutes=0`
  - `backoff={"base_seconds": -1}`, `backoff={"max_seconds": -1}`
  - `budget_usd={"per_task": 0}`, `budget_usd={"per_task": -1}`, `budget_usd={"per_day": 0}`, `budget_usd={"per_day": -5}`
- Add a new test `test_config_accepts_number_bounds_at_the_edge`. It validates `config_data_with(max_attempts_per_stage=1, stall_timeout_minutes=1, backoff={"base_seconds": 0, "max_seconds": 0}, budget_usd={"per_task": 0.01, "per_day": 0.01})` and asserts each of those six values on the loaded config.
- The `None` budget default is already covered by the defaults test at line ~208. Add an explicit `budget_usd={"per_task": None, "per_day": None}` case to the new accept test: parametrize the test, or add a second small test.
- Check: `uv run pytest tests/test_models.py -q`. All tests pass, and the new ids show under `-v`.

## Step 3: resolve the debt item
- In `docs/tech_debt/active/2026-11-10-config-numbers-unbounded.md`, change `Status: active` to `Status: resolved`. Below `Date:`, add `Resolved in: T-0016 commit "fix(config): bound attempt, stall, backoff and budget numbers in factory.yaml"`. This follows the convention in the other resolved items: the commit message stands in for the sha, which doesn't exist before the commit.
- `git mv docs/tech_debt/active/2026-11-10-config-numbers-unbounded.md docs/tech_debt/resolved/`
- `docs/tech_debt/INDEX.md`: remove the line `- [must] [factory.yaml numbers have no bounds](active/2026-11-10-config-numbers-unbounded.md)` from `## Active`. Add it to the top of `## Resolved` with the link path changed to `resolved/...`.
- Check: acceptance check 9 (prints `1`).

## Step 4: gate and commit
- `make verify` must end with exit 0 (acceptance check 10). It also validates the debt labels and the INDEX.
- Commit message: `fix(config): bound attempt, stall, backoff and budget numbers in factory.yaml`, then a short body and the Co-Authored-By trailer.

## Rollback
This is one commit, so roll back with `git revert <sha>`. It writes no task state and no git data at runtime. The only effect is that a `factory.yaml` that already holds an out-of-range value stops loading, and that is the intended refusal.
