# `cf add --set` accepts an empty key and gives a JSON error for a missing `=`

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: fix(cf): reject --set overrides without a key, without `=`, or for debt
Date: 2026-11-28
Source: cf watcher night pass 2026-11-28T17:07Z
Related files:
- t3/bin/cf/add.py:38
- t3/bin/cf/add.py:44

## Context
`parse_add_args` splits `--set` with `value.partition("=")` and does not check the key. Checked by hand:
`--set =1` yields the override `("", 1)`, which `start_payload` writes into the run config as key `""`;
`--set x` (no `=`) fails with `not JSON: Expecting value`, which does not say the `=` is missing. `start_payload` also
applies overrides after it drops `debt`, so `--set debt=...` puts the key back into a run's config.

## Why it matters
A typo in an override starts a run with a junk config key instead of failing at the CLI boundary, and the error for
the common typo misleads.

## Next step
In `parse_add_args`, reject an empty key or a missing `=` with `CliError("--set needs key=json")`, and reject `debt`;
add the cases to the `cf add` tests.
