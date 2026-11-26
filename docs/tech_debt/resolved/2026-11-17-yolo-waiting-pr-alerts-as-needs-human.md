# Under YOLO every PR waiting for CI alerts as needs-human

Severity: must
Effort: high
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-17
Source: task 4 review of the yolo-mode feature (L47)
Related files:
- src/code_factory/lifecycle.py (`needs_human`)
- src/code_factory/watchdog_checks.py (`_evidence`, `_task_alert`)
- src/code_factory/thread_status.py

## Context
With `yolo: true` the PR is no longer a human gate: the runner merges it once checks pass (L47). `lifecycle.needs_human` still maps every WAITING task to `AT_GATE`, so the watchdog and `thread_status` alert on every YOLO PR that is merely waiting for CI. A merge that is refused for good (e.g. branch protection) logs `yolo merge failed` on each tick but is indistinguishable from a normal CI wait in the alerts.

## Why it matters
Alert noise on every YOLO task trains the operator to ignore needs-human alerts, and a genuinely stuck merge gets no distinct signal.

## Next step
Make needs-human depend on the pipeline and `config.yolo` (the PR gate is not a human gate under YOLO) and alert only when a YOLO PR has waited longer than a threshold. Needs a decision-log entry for the threshold and the changed alert semantics.
