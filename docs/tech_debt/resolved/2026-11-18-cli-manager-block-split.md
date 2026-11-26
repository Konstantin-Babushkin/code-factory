# cli.py holds the whole manager command block

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: Task 10 (L49)
Related files:
- src/code_factory/cli.py (manager parser and `handle_manager*`)

## Context
`cli.py` is about 990 lines. The `manager` subparser and its handlers (`handle_manager`,
`handle_manager_verdict`, `handle_manager_run`, `handle_manager_desk`, about 75 lines) are a
cohesive unit that imports manager modules nothing else in the file uses.

## Why it matters
The file mixes every command's wiring; a new command family grows it further.

## Next step
Move the manager parser and handlers into `cli_manager.py` and import them from `cli.py`,
keeping the command surface unchanged.
