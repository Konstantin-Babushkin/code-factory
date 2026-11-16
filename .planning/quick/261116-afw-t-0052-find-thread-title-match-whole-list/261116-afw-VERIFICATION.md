---
status: passed
---
# Verification — 261116-afw (T-0052)

- New tests fail without the fix (3 failed, 14 passed), pass with it (17 find_thread tests pass).
- Acceptance checks 1-5 run as written: `1 passed` ×3, `1`, `active=1` / `1`.
- `make verify` exit 0: 2713 passed, 7 deselected.
- First verify run caught the new `scanned` log key missing from `cli.LOG_FIELDS`; added.
