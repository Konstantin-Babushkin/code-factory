# T-0040 plan — ruff format skips markdown

One commit: `chore(ruff): skip markdown in ruff format`. Steps 1-3 land together
(debt resolve rule: same commit as the fix).

## Step 1 — pyproject.toml
After line 36 (`extend-exclude = [".claude/worktrees"]`, end of `[tool.ruff]`),
insert a blank line and:

```toml
[tool.ruff.format]
exclude = ["*.md"]
```

so it sits before `[tool.ruff.lint]`. Nothing else in the file changes.

Check:
- `grep -A1 -E '^\[tool\.ruff\.format\]$' pyproject.toml` -> second line `exclude = ["*.md"]`
- acceptance check 1 (markdown probes in `.planning/`, `docs/`, `.code-factory/`) -> `rc=0`
- acceptance check 2 (`tests/zz_fmt_probe.py` with `x=1`) -> count >= 1
- remove the probes afterwards (the checks do it); `git status --short` shows only intended files.

## Step 2 — decision log L40
Append to `docs/architecture/decision_log.md` after L39, same shape:

```
## L40 — ruff format skips markdown

`ruff format` (0.17) also formats ```` ```python ```` fences in `*.md`. Agents
write markdown mid-phase (`.planning/` PATTERNS/SUMMARY, `docs/`, `.code-factory/`
specs and plans), so an unformatted excerpt failed `make verify` and the pre-commit
hook blocked commits that touched no code.

- **What.** `[tool.ruff.format] exclude = ["*.md"]` in `pyproject.toml`. Format
  only: `ruff check` already skips markdown. `*.py` is formatted and checked as before.
- **Explicit paths still format.** No `force-exclude`, so `uv run ruff format x.md`
  still rewrites a file on request; `make verify`/`make fmt` pass `.` and the
  pre-commit `ruff-format` hook takes only Python files.
- **Rollback.** Delete the table.

Not chosen: excluding only `.planning` (leaves `docs/` and `.code-factory/` with the
same blocker); keeping fence formatting and making executors run `ruff format` on
markdown (rewrites quoted excerpts, one more step agents forget).

Reason: prose excerpts are not code; a style gate on them blocked unrelated commits.
Operator decision (2026-11-14).
```

Check: `grep -ciE '^## L40 .*markdown' docs/architecture/decision_log.md` -> `1`.

## Step 3 — resolve the debt item
- `git mv docs/tech_debt/active/2026-11-07-ruff-formats-planning-markdown.md docs/tech_debt/resolved/`
- In the moved file: `Status: active` -> `Status: resolved`; add on the next line
  `Resolved in: T-0040 commit "chore(ruff): skip markdown in ruff format"` (repo
  convention in `resolved/`). Leave the rest of the body as is. No INDEX row to move (L35).

Check: acceptance check 5 -> `2`; `make debt.list` no longer lists it as active.

## Step 4 — gate and commit
- `make verify; echo rc=$?` -> last line `rc=0` (~7 min; run with a long timeout).
- Commit all three changes in one Conventional Commit with the attribution trailer.
- `git show --stat HEAD` -> exactly `pyproject.toml`, `docs/architecture/decision_log.md`,
  and the debt file rename (plus `.code-factory/T-0040/` task artifacts if the runner tracks them).

## Coverage
| Acceptance check | Step |
|---|---|
| 1 markdown probes rc=0 | 1 |
| 2 .py still checked | 1 |
| 3 pyproject grep | 1 |
| 4 L40 heading | 2 |
| 5 debt resolved | 3 |
| 6 make verify | 4 |
