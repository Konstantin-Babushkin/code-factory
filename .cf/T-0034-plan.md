# T-0034 plan — vendor-leak guard in `make verify`

Spec: `.cf/T-0034-spec.md`. One commit at the end. No change under `src/`.

Prototype checked on 2026-11-14 (scratch script, same logic as below): the alias
collector finds the 13 client keys, the scan of `src/code_factory` outside
`clients/` finds nothing, and the table source gives the expected findings.

## Step 1 — add the scanner helpers to `tests/test_architecture.py`

File: `tests/test_architecture.py` (place after `test_status_scan_still_flags_task_statuses_next_to_thread_status`, before `SOURCE_CONTROL_METHODS`).

```python
VENDOR_FLAGS_AND_URLS = frozenset(
    {
        "--body-file",
        "--state=all",
        "--force-with-lease",
        "--pathspec-from-file",
        "api.telegram.org",
        "sendMessage",
    }
)


def client_aliases() -> frozenset[str]:
    aliases: set[str] = set()
    for path in sorted((PACKAGE_DIR / "clients").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.keyword)
                and node.arg == "alias"
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
            ):
                aliases.add(node.value.value)
    return frozenset(aliases)


def vendor_literals() -> frozenset[str]:
    return client_aliases() | VENDOR_FLAGS_AND_URLS


def vendor_literal_findings(source: str) -> list[str]:
    forbidden = vendor_literals()
    hits = sorted(
        (node.lineno, literal)
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        for literal in forbidden
        if literal in node.value
    )
    return [f"{lineno}: {literal!r}" for lineno, literal in hits]
```

Reuse the existing `PACKAGE_DIR` and `scan_package`; no new constants beyond
`VENDOR_FLAGS_AND_URLS`. `scan_package` already skips `clients/` via
`NAME_EXEMPT_DIRS`.

Check: `uv run mypy tests/test_architecture.py` (or `make typecheck`) -> no errors.

## Step 2 — add the three tests

Same file, right after the helpers:

```python
def test_no_module_outside_clients_names_a_vendor_literal() -> None:
    assert scan_package(set(), vendor_literal_findings) == []


def test_vendor_scan_catches_keys_flags_and_urls_in_any_string() -> None:
    source = (
        'x = "threadId"\n'
        'y = "read reviewDecision now"\n'
        'z = f"--body-file={x}"\n'
        'u = "https://api.telegram.org/x"\n'
        'w = "--json"\n'
    )

    assert vendor_literal_findings(source) == [
        "1: 'threadId'",
        "2: 'reviewDecision'",
        "3: '--body-file'",
        "4: 'api.telegram.org'",
    ]


def test_vendor_literals_cover_every_client_alias() -> None:
    aliases = client_aliases()

    assert {"threadId", "reviewDecision", "pendingRequestCount"} <= aliases
    assert aliases <= vendor_literals()
```

Check: `uv run pytest tests/test_architecture.py -q -k vendor 2>&1 | tail -1`
-> `3 passed, N deselected ...` (spec check 2).

Check (spec check 3, then restore):
`printf '\nLEAK = "threadId"\nLEAK2 = f"--body-file={LEAK}"\n' >> src/code_factory/tick.py; uv run pytest tests/test_architecture.py -q -k vendor 2>&1 | grep -oE "tick\.py [0-9]+: '[^']+'" | sort -u; git checkout -- src/code_factory/tick.py`
-> two lines `tick.py <n>: 'threadId'` and `tick.py <n>: '--body-file'`; `git status --short src` empty.

## Step 3 — resolve the debt item

- `git mv docs/tech_debt/active/2026-11-09-vendor-leak-guard-not-in-verify.md docs/tech_debt/resolved/`
- In the moved file: `Status: active` -> `Status: resolved`; add right below it
  `Resolved in: T-0034 commit "test(arch): guard vendor literals outside clients in make verify"`.
  Keep `Severity:` and `Effort:` lines (verify checks labels).
- `docs/tech_debt/INDEX.md`: delete the row
  `- [nice] [SC3 vendor-leak check is one-time greps, not in make verify](active/2026-11-09-vendor-leak-guard-not-in-verify.md)`
  from `## Active`; add the same row with link `resolved/2026-11-09-vendor-leak-guard-not-in-verify.md`
  as the first line under `## Resolved` (newest-first, matching existing order).

Check (spec checks 4 and 5):
- `test ! -e docs/tech_debt/active/2026-11-09-vendor-leak-guard-not-in-verify.md && grep -cE '^(Status: resolved|Resolved in: T-0034)' docs/tech_debt/resolved/2026-11-09-vendor-leak-guard-not-in-verify.md` -> `2`
- `grep -c 'resolved/2026-11-09-vendor-leak-guard-not-in-verify.md' docs/tech_debt/INDEX.md; grep -c 'active/2026-11-09-vendor-leak-guard-not-in-verify.md' docs/tech_debt/INDEX.md` -> `1`, `0`

## Step 4 — gate and commit

- `make verify; echo "exit=$?"` -> pytest line `passed`, no `failed`, `exit=0` (spec check 1).
  If ruff format complains, run `uv run ruff format tests/test_architecture.py` and re-run.
- One commit with `tests/test_architecture.py`, the moved debt file and `docs/tech_debt/INDEX.md`:
  `test(arch): guard vendor literals outside clients in make verify` (body: why — SC3 was
  one-time greps; now `make verify` fails on a copied vendor key/flag/URL), plus the
  Co-Authored-By trailer.
- `git diff --stat main...HEAD -- src` -> empty (spec check 6).

## Rollback

Test-and-docs only: `git revert <sha>` restores the debt item to `active/` and removes the test.
