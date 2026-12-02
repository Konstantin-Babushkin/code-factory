# The cf CLI runs t3, git and node with no timeout

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: fix(cf): bound t3, git and node subprocess calls with a timeout (T-0219)
Date: 2026-11-28
Source: cf watcher night pass 2026-11-28T23:29Z (code review)
Related files:
- t3/bin/cf/ports/t3.py:123
- t3/bin/cf/ports/git.py:11
- t3/bin/cf/ports/spend.py:31

## Context
Every port of the `cf` package calls `subprocess.run(..., check=False)` without `timeout=`. Checked by hand: no
`timeout` appears in `t3/bin/cf/ports/`. A `t3 workflow` call to a server that accepts the connection and never
answers, a `git clone` on a stalled network, or `cf spend` over a huge transcript tree blocks `cf` forever.

## Why it matters
The watcher and the operator drive the conveyor through `cf`; a hung call stalls a whole watcher pass with no error,
and the shift log is written only at the end of the pass.

## Next step
Give each port a bounded timeout (per command kind), map `subprocess.TimeoutExpired` to the port's existing error
(`ToolError`/`SpendError`) with the command name, and test the mapping with a fake binary that sleeps.
