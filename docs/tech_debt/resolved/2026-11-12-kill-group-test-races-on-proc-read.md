# test_kill_group_stops_the_child_and_its_forked_helper can raise ProcessLookupError

Severity: nice
Effort: low
Status: resolved
Resolved in: commit "fix(tests): treat a vanished /proc entry as gone in is_alive"
Date: 2026-11-12
Source: T-0009 `make verify` run (the test failed once, then passed on three reruns and on the next full run)
Related files:
- tests/test_process.py (`is_alive`, `wait_until`)

## Context
`is_alive` reads `/proc/<pid>/stat`. When the killed helper disappears between the
check and the read, `read_text` raises `ProcessLookupError` and the test fails instead
of treating the process as gone.

## Why it matters
An intermittent red `make verify` on an unrelated change costs a five-minute rerun and
teaches people to ignore failures.

## Next step
Catch `ProcessLookupError` (and `FileNotFoundError`) in `is_alive` and return False.
