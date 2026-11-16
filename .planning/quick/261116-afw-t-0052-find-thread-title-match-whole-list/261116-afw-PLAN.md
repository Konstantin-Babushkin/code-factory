---
quick_id: 261116-afw
task: T-0052
mode: validate
---

# find_thread title-matches the whole thread list (T-0052)

Source plan (operator-approved): `.code-factory/T-0052/plan.md`; spec `.code-factory/T-0052/spec.md`.

1. Tests (`tests/test_t3_client.py`): add numbered-older-than-limit and
   legacy-branch-older-than-limit tests; rename the fifty-cap test to
   `..._shows_at_most_fifty_untitled_threads_and_logs_both_counts` (count 60, scanned 50, 1+50 calls).
2. Code (`src/code_factory/clients/t3.py`): drop the list slice; cap only the
   show-every-thread fallback at `items[:FIND_THREAD_SCAN_LIMIT]`; log `scanned`.
3. Debt: resolve and `git mv` `2026-11-09-find-thread-scan-limit.md` to `resolved/`.
4. `make verify`, one commit.
