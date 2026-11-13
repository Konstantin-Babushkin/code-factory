# Tech debt

Known-bad code, missing tests, brittle paths, risky shortcuts. One file per item
in `active/`, from `TEMPLATE.md`; move to `resolved/` with `git mv` (don't delete)
when fixed, in the same commit as the fix. An item not worth fixing, or merged
into another, moves to `resolved/` too with `Status: wontfix` and a `Closed:`
reason (L32).

The directories are the index; there is no INDEX file to keep in sync (L34).
List them with `make debt.list`.

Severity (grep-able `Severity:` field):
- blocker = data corruption, silent partial success, source-of-truth violation,
            paid-API drain risk. Fix before shipping.
- must    = correctness/maintainability hygiene, or deferred work with a named
            trigger.
- nice    = cosmetic, speculative, honor-system.

Effort (grep-able `Effort:` field, set by the filing agent; the debt feeder ranks on it):
- low  = one focused change finishable in one run: a few files, existing
         patterns, no new decision, no operator action.
- high = anything else: a design choice or decision-log entry, several modules,
         infra or the container, an external account or an operator step.
