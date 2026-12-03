# Stryker cache seed keeps an empty incremental file, so the next verify crashes

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: active
Date: 2026-12-03
Source: day watcher shift 2026-12-03, a `make verify` stopped mid-Stryker in the walkthrough-port worktree
Related files:
- t3/mutation/incremental_cache.py:8
- Makefile:153

## Context
`seed` keeps any existing `t3/reports/stryker-incremental.json` (`if local.exists()`), even a 0-byte one. Stryker creates
that file empty at the start of a run, so a `make verify` stopped mid-Stryker leaves it empty. The next `make verify` in
that worktree then fails in `t3.mutation-incremental` with `SyntaxError: Unexpected end of JSON input` from
`ProjectReader.readIncrementalReport`. `publish` already treats an empty file as missing (line 18); `seed` does not.

## Why it matters
An interrupted verify (timeout, Ctrl-C, a cancelled agent step) turns every later verify in that worktree red with an
error that names no file, until someone deletes the file by hand. A cf fix agent can burn its turn on it.

## Next step
In `seed`, treat a local file that is empty or not valid JSON like a missing one: replace it from the cache, or delete it
so Stryker does a full pass. Add a case to `tests/test_incremental_cache.py`.
