# <short title>

Severity: <blocker | must | nice>
Effort: <low | high>
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: active
Date: YYYY-MM-DD
Source: <task / review / conversation that surfaced it>
Related files:
- <path:line>

## Context
What the debt / workaround / brittle path / missing test is.

## Why it matters
Impact if left unresolved.

## Next step
Smallest useful follow-up action, or "revisit when <trigger>".

<!-- On resolve: set Status: resolved, add `Resolved in: <task id | commit sha>` (a cf task's id T-NNNN, since its
     squash merge carries the fix; a sha only for a change made outside cf),
     git mv into resolved/ — same commit as the fix.
     Won't fix or merged (L32): set Status: wontfix, add `Closed: <date>, <reason>`,
     git mv into resolved/. -->
