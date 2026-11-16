# workflow.md diagrams show tick sending alerts and an external scheduler

Severity: nice
Effort: low
Status: resolved
Resolved in: T-0035 commit "docs(architecture): workflow diagrams send alerts from the watchdog, scheduled by the daemon"
Date: 2026-11-10
Source: plan 04-05 doc pass (L26)

Related files:
- docs/architecture/workflow.md

## Context
The sequence diagrams show `tick` sending Telegram messages and the watchdog run
by an external scheduler (lines ~23, 115, 137, 150, 189, 214, 220). After L26 the
watchdog is the only alert sender and `code-factory daemon` is the scheduler.

## Why it matters
A reader of the diagrams gets the wrong sender and scheduler; design v0, the
overview and the decision log are already current.

## Next step
Redraw the component, tick and failure sequences so alerts come from the
watchdog and the scheduler is the daemon.
