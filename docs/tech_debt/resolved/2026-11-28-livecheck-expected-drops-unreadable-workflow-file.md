# live-check's `expected` list silently drops a workflow file it cannot read

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: fix(t3): live-check expected and field fail loudly instead of passing on a shorter list
Date: 2026-11-28
Source: night debt audit 2 (2026-11-28)
Related files:
- t3/workflows/lib/livecheck-cli.ts:39
- t3/workflows/lib/livecheck-cli.ts:26
- t3/bin/live-check.sh:69
- t3/tests/livecheck-cli.test.ts:39

## Context
`livecheck-cli.ts expected` builds the list of `name@version` that live-check step 3 requires to be registered. It reads
every `t3/workflows/*.ts`, and a failed read becomes `""` (livecheck-cli.ts:39:
`text.ok ? text.value : ""`). A file that cannot be read then defines no workflows, so its `cf@N` is not expected and
`missing` can never flag it; the command still exits 0 (live-check.sh:69). `field` (livecheck-cli.ts:26) calls
`JSON.parse` unguarded, so bad JSON prints a stack trace instead of a reason. t3/tests/livecheck-cli.test.ts covers only
`evidence`, `save-record` and `load-failures`; `expected`, `missing`, `duplicates`, `since` and `field` have no test of
their real entry.

## Why it matters
live-check is the post-merge gate of code-factory itself. A swallowed read error makes it pass with a shorter expected
list: silent partial success on a check whose job is to say every defined workflow is registered.

## Next step
In `expected`, print the read reason to stderr and exit 1 on the first failed read (as the `listFiles` failure above
it does); in `field`, catch the parse error and exit 1 with a one-line reason. Add tests to
t3/tests/livecheck-cli.test.ts that spawn `expected` on a temp workflows dir (two files, one unreadable via chmod 000)
and `field` on bad JSON. Do not touch live-check.sh. Gate: `make verify`.
