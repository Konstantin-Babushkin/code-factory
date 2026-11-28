# `cf pause` accepts zero or negative minutes and crashes with a traceback on a huge number

Severity: nice
Effort: low
Status: resolved
Resolved in: T-0199 commit "fix(cf): reject cf pause minutes outside 1..525600"
Date: 2026-11-28
Source: night debt audit 3 (read of t3/bin/cf/cli.py and pause.py)
Related files:
- t3/bin/cf/cli.py:88
- t3/bin/cf/pause.py:6
- t3/workflows/lib/policy.ts:268
- tests/test_cfpkg_cli.py:149

## Context
`cmd_pause` (cli.py:88) takes `int(argv[0])` with no range check. `cf pause 0` or `cf pause -30`
stores a `cf/pause` whose `until` is already past and prints "paused until <past time>";
`pauseRemainingMinutes` (policy.ts:268) then treats it as no pause, so the command reports success and
does nothing. `cf pause 99999999999` makes `timedelta(minutes=...)` in `pause_until` (pause.py:6)
raise `OverflowError`, which `main` does not catch: the operator sees a Python traceback. The tests
(test_cfpkg_cli.py:149) cover only a missing and a non-numeric argument.

## Why it matters
An operator who mistypes the pause gets a false "paused" line while runs keep spending, or a
traceback instead of the usage text.

## Next step
Reject minutes outside 1..a sane cap (for example one year) with `UsageError` in `cmd_pause`, and
add parametrized cases for 0, a negative number and an overflowing one to test_cfpkg_cli.py.
