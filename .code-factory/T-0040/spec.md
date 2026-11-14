# T-0040 spec — ruff format skips markdown

## Goal
`make verify` (`uv run ruff format --check .`) stops failing on Python code
fences inside markdown. Today ruff 0.17.4 formats ```` ```python ```` fences in
every `*.md` it finds (verified: an unformatted fence in `.planning/`, `docs/` or
`.code-factory/` makes `ruff format --check .` exit 1). Agents write those files
mid-phase (PATTERNS, SUMMARY, specs, plans), so the pre-commit `verify` hook
blocks commits that touch no code.

Change: in `pyproject.toml` add

```toml
[tool.ruff.format]
exclude = ["*.md"]
```

right after the existing `[tool.ruff]` table (keep `extend-exclude =
[".claude/worktrees"]` as is). Format-only: `ruff check` already reports
"No Python files found" for markdown, so lint behaviour does not change.
Python files (`*.py`) stay formatted and checked exactly as before.

Why all markdown and not just `.planning`: `docs/` and `.code-factory/` hold
agent-written excerpts too; a `.planning`-only exclude leaves the same blocker
one directory over. Verified locally: with the table, `ruff format --check .`
goes from 508 checked files to 133 (the 375 tracked `.md` files drop out).

Note: an explicit path still formats (`uv run ruff format foo.md` reformats it;
no `force-exclude`). That is fine: `make verify`/`make fmt` pass `.`, and the
pre-commit `ruff-format` hook has `types: [python]`.

## Decision log
Add `## L40 — ruff format skips markdown` to
`docs/architecture/decision_log.md` (after L39, same shape): what (the table
above), why (prose excerpts are not code; gate blocked unrelated commits), not
chosen (`.planning`-only extend-exclude; keep formatting and make executors run
`ruff format` on markdown — rewrites quoted excerpts), rollback (delete the
table). Operator decision at the discuss gate.

## Debt bookkeeping (same commit as the fix)
`git mv docs/tech_debt/active/2026-11-07-ruff-formats-planning-markdown.md
docs/tech_debt/resolved/`, set `Status: resolved`, add a line
`Resolved in: T-0040 commit "<commit subject>"` (repo convention, see other
files in `resolved/`).

## Non-goals
- No change to lint rules, `Makefile`, or `.pre-commit-config.yaml`.
- No reformatting of existing markdown.
- No `force-exclude`, no markdown linter.
- No tests: this is tool config; the checks below exercise it directly.

## Acceptance checks
1. `mkdir -p .planning/zzprobe docs/zzprobe .code-factory/zzprobe && for d in .planning/zzprobe docs/zzprobe .code-factory/zzprobe; do printf '# t\n\n```python\nx=1\n```\n' > $d/p.md; done; uv run ruff format --check . >/dev/null 2>&1; echo rc=$?; rm -r .planning/zzprobe docs/zzprobe .code-factory/zzprobe` -> expected: prints `rc=0`
2. `printf 'x=1\n' > tests/zz_fmt_probe.py; uv run ruff format --check . 2>&1 | grep -c 'tests/zz_fmt_probe.py'; rm tests/zz_fmt_probe.py` -> expected: prints a number >= 1 (Python files still checked)
3. `grep -A1 -E '^\[tool\.ruff\.format\]$' pyproject.toml` -> expected: second line is `exclude = ["*.md"]`
4. `grep -ciE '^## L40 .*markdown' docs/architecture/decision_log.md` -> expected: `1`
5. `test -f docs/tech_debt/resolved/2026-11-07-ruff-formats-planning-markdown.md && test ! -e docs/tech_debt/active/2026-11-07-ruff-formats-planning-markdown.md && grep -c -E '^(Status: resolved|Resolved in: .+)$' docs/tech_debt/resolved/2026-11-07-ruff-formats-planning-markdown.md` -> expected: `2`
6. `make verify; echo rc=$?` -> expected: last line `rc=0`

## Open questions
None blocking. Alternative the operator may pick at the gate: exclude only
`.planning` (narrower, leaves `docs/` and `.code-factory/` exposed).
