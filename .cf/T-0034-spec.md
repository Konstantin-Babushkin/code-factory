# T-0034 spec — vendor-leak guard in `make verify`

## Goal

ROADMAP Phase 2 SC3 (no vendor flag, JSON key or URL shape outside
`src/code_factory/clients/`) is today proven only by one-time greps in plan
acceptance (`02-04-PLAN.md` Tasks 2-3, `02-07-PLAN.md` Task 2). Make it a
permanent AST test in `tests/test_architecture.py`, so `make verify` fails when a
vendor literal is copied into core. Resolve the debt item
`docs/tech_debt/active/2026-11-09-vendor-leak-guard-not-in-verify.md` in the same
commit.

## Grounding (checked 2026-11-13 on this branch)

- `tests/test_architecture.py` already has the pattern: `scan_package(exempt_files,
  findings_of)` walks `PACKAGE_DIR.rglob("*.py")` and skips `NAME_EXEMPT_DIRS =
  {"clients"}`; `stage_id_findings` / `status_findings` return
  `"<lineno>: <repr>"` strings. Reuse both; add no new scanning helper.
- Vendor JSON keys live in clients as pydantic `Field(alias="...")` keywords
  (13 today: `activeRunId completedAt isError latestRunId pendingRequestCount
  questionAnswer redirectTo reviewDecision runId sessionId threadId updatedAt
  worktreePath`).
- An AST scan of every string constant outside `clients/` today finds none of
  those keys, none of the flags/URLs below. Core does use its own CLI flags
  (`cli.py`: `--json`, `--file`, `--notes`, ...) and the provider id
  `"claudeAgent"` (`cli.py:64`), so generic flags like `--json` and provider
  ids must NOT be in the list.

## Design

In `tests/test_architecture.py`:

1. `VENDOR_FLAGS_AND_URLS`: a module constant (frozenset or set of str) with
   exactly these vendor-only literals: `"--body-file"`, `"--state=all"`,
   `"--force-with-lease"`, `"--pathspec-from-file"`, `"api.telegram.org"`,
   `"sendMessage"`.
2. `client_aliases() -> frozenset[str]`: parse every `*.py` under
   `PACKAGE_DIR / "clients"` and collect the string value of every `alias=`
   keyword argument of a call (`ast.keyword` with `arg == "alias"` and an
   `ast.Constant` str value). New client keys join the guard automatically.
3. `vendor_literals() -> frozenset[str]` = `client_aliases() | VENDOR_FLAGS_AND_URLS`.
4. `vendor_literal_findings(source: str) -> list[str]`: for every `ast.Constant`
   whose value is a `str` (this includes the constant parts of f-strings), emit
   one finding per vendor literal that is a **substring** of the value, formatted
   `f"{lineno}: {literal!r}"`, sorted by line then literal.
5. Tests (names must contain `vendor` so `-k vendor` selects them):
   - `test_no_module_outside_clients_names_a_vendor_literal`:
     `assert scan_package(set(), vendor_literal_findings) == []`.
   - `test_vendor_scan_catches_keys_flags_and_urls_in_any_string`: a table test on
     an inline source with a plain key (`"threadId"`), a key inside a longer string,
     an f-string flag (`f"--body-file={x}"`), a URL (`"https://api.telegram.org/x"`)
     and a clean line (`"--json"`), asserting the exact findings list.
   - `test_vendor_literals_cover_every_client_alias`: `client_aliases()` contains at
     least `{"threadId", "reviewDecision", "pendingRequestCount"}` and is a subset
     of `vendor_literals()` (guards against the alias collector silently finding
     nothing).

No change under `src/`. Types explicit, mypy strict clean.

Debt bookkeeping (same commit as the test):
- `git mv` the item to `docs/tech_debt/resolved/`, set `Status: resolved`, add a
  line `Resolved in: T-0034 commit "<subject of the commit>"` (house style of
  other resolved items).
- Move its row in `docs/tech_debt/INDEX.md` from `## Active` to `## Resolved`,
  link path `resolved/2026-11-09-vendor-leak-guard-not-in-verify.md`.

Commit: one Conventional Commit, e.g.
`test(arch): guard vendor literals outside clients in make verify`.

## Non-goals

- No guard on `tests/` (test code may name vendor argv/keys freely, per 02-07).
- No generic flag ban (`--json`, `--force`, ...) and no provider-id ban
  (`claudeAgent`): core legitimately uses them.
- No change to import-linter contracts, clients, or any `src/` module.
- No scan of comments or natural-language prose beyond string constants
  (e.g. the "gh" word in `tick.py:111` is fine).

## Acceptance checks

Run from the repo root on a clean tree.

1. `make verify; echo "exit=$?"` -> expected: the pytest summary line says
   `passed` with no `failed`, and the last line is `exit=0`.
2. `uv run pytest tests/test_architecture.py -q -k vendor 2>&1 | tail -1` ->
   expected: one line that starts with `N passed` where N ≥ 3, and contains no
   `failed` (e.g. `3 passed, 40 deselected in 0.12s`).
3. `printf '\nLEAK = "threadId"\nLEAK2 = f"--body-file={LEAK}"\n' >> src/code_factory/tick.py; uv run pytest tests/test_architecture.py -q -k vendor 2>&1 | grep -oE "tick\.py [0-9]+: '[^']+'" | sort -u; git checkout -- src/code_factory/tick.py`
   -> expected: exactly two lines, one ending `: 'threadId'` and one ending
   `: '--body-file'`, both starting `tick.py `; afterwards `git status --short`
   prints nothing.
4. `test ! -e docs/tech_debt/active/2026-11-09-vendor-leak-guard-not-in-verify.md && grep -cE '^(Status: resolved|Resolved in: T-0034)' docs/tech_debt/resolved/2026-11-09-vendor-leak-guard-not-in-verify.md`
   -> expected: prints `2`.
5. `grep -c 'resolved/2026-11-09-vendor-leak-guard-not-in-verify.md' docs/tech_debt/INDEX.md; grep -c 'active/2026-11-09-vendor-leak-guard-not-in-verify.md' docs/tech_debt/INDEX.md`
   -> expected: prints `1` then `0`.
6. `git diff --stat main...HEAD -- src` -> expected: prints nothing (no source change).

## Open questions

None. ASSUMPTION: substring matching is fine because no core string today
contains any listed literal; if a future false positive appears, narrow that
literal rather than add an exemption mechanism.
