# manager_run is not covered by the no-subprocess contract

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: Task 7 (manager runner)
Related files:
- pyproject.toml (ARCH-02 and ARCH-03 contracts)
- src/code_factory/stages/agent_run.py (`turn_state`, `is_settled`, `TurnState`)

## Context
`manager_run.py` reuses `turn_state` / `is_settled` from `stages.agent_run`, which imports
`stages.registry` -> `stages.command` -> `process` -> `subprocess`. So `manager_run` cannot
be listed in the ARCH-02 / ARCH-03 contracts, although it makes no subprocess call itself
(the IDE and source control are injected ports). It is listed only in the fsutil-leaf contract.
`manager_desk.py` imports `shipped_prompt` from `manager_run`, so it inherits the same gap.

## Why it matters
A future direct subprocess call in the manager runner would not be caught by import-linter.

## Next step
Move `TurnState`, `turn_state` and `is_settled` into a leaf module (for example
`thread_turns.py`, importing only `models`), re-export from `stages.agent_run`, then add
`code_factory.manager_run` and `code_factory.manager_desk` to the ARCH-02 and ARCH-03 lists.
