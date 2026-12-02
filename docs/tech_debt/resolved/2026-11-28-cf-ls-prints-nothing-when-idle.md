# `cf ls` prints nothing when no cf run is live

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: fix(cf): cf ls says when no run is live (T-0218)
Date: 2026-11-28
Source: cf watcher night pass 2026-11-28T21:08Z
Related files:
- t3/bin/cf/cli.py:74

## Context
`cmd_ls` prints one line per live cf run and nothing else (`cli.py:74-76`). Checked by hand at 21:09Z: with no live run
the command exits 0 with empty output.

## Why it matters
An empty output reads the same as a broken pipe or a wrong `CF_WORKFLOWS`; the watcher and the operator have to
cross-check with `t3 workflow list` to tell "idle" from "nothing came back".

## Next step
Print `no live cf runs` (and the `--all` hint) when the list is empty; add the case to the `cf ls` CLI tests.
