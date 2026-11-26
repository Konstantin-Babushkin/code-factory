# Manager agent: minor findings deferred from the per-task and final reviews

Severity: nice
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: per-task and final reviews of the manager agent (SDD ledger, deleted with the workspace)
Related files:
- src/code_factory/manager.py, manager_store.py, manager_run.py, manager_desk.py
- src/code_factory/operations.py, render.py, cli.py, watchdog.py, watchdog_checks.py
- tests/test_manager.py, test_manager_store.py, test_manager_run.py, test_cli.py, test_watchdog.py

## Context
Each item was judged minor by a reviewer and deliberately not fixed in the branch. Work them in a cleanup
pass, or pick the ones a real run makes matter.

Config and pipeline: a half-set provider/model branch has no test; `ManagerAgentMissingError` wording
misleads when a verifier exists; `resolve_pipeline` computes `kept` when yolo is off; no test that a
non-agent human gate is stripped under a manager.
Journal: `event` is a free-form string; manager entries are found by a reason-prefix match; no reject-event
journal test; the stage-done outcome tests sit in `test_tick_gates.py`.
Pure rules: an escalate followed by a human ANSWER is dropped from the agreement lines; `ALLOWED_VERDICTS`
is a public mutable dict; `settle_verdict` does not check that a cited clause appears in the soul;
`decision_id` uses `-` and doubles as a directory name (safe while `Identifier` has no `-`).
Store: a torn last log line raises forever with no documented repair path; `mkdir(parents=True)` results are
not fsynced; `decision_id` is not validated as a path component; `exists()` then append is racy (single writer).
Runner: three `AgentIDEOutcomeUnknown` failures on start can leave a thread with no run record; an orphan run
whose task directory is gone logs every run; run directories are never pruned, so the sweep reads every run id
each run; a nudge sent before `write_run(nudged=True)` can nudge twice; `read_file_in_task` loads a whole file
before the size cap; a symlink escape out of the task directory has no test; `reported_paths` overwrites
silently on a name collision; an unparsable stage artifact is skipped with no log line; a line starting with
`## ` inside a human note or answer cuts a precedent block short; `manager_run.py` is about 720 lines (outcome
scan and precedents are a clean seam).
Prompts: the decision prompt is not stage-aware (e2e guidance shows at plan gates); floor and clause tests only
count bullets; no `PRECEDENT_LIMIT` cap test; no test for `$` inside artifacts and precedents.
CLI: `manager verdict` accepts a verdict for a released run and prints "saved"; `manager desk` has no guard for a
missing `manager` section; `case _` means run; no CLI test for `manager run` with a manager and a soul, nor
`desk` with a missing checkout; `render` imports `manager_store` for the decisions path.
Watchdog: no test pins that the alert key is unchanged for firing alerts; the watchdog wiring in `cli.py` is
untested.
Operations: `retry` stays "operator retry"; the `_reject` actor default is redundant; the heading uses
`actor.value.capitalize()`.

## Why it matters
None of it is wrong behaviour today. Together they are test gaps and small boundary smells that make the
manager harder to change safely.

## Next step
Revisit after the first real shadow run; fix what the run touches and close the rest as wontfix with a reason.
