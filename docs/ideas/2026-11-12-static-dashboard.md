# Static HTML dashboard rendered by tick

Date: 2026-11-12
Source: operator, while discussing T3 transparency (L29): "where can we draw a dashboard for observability?"
Related files:
- src/code_factory/cli.py (`status --json`)
- src/code_factory/tick.py
- task store: `task.yaml`, `journal.jsonl`, `runs/<n>-<stage>/`

## Context
Thread titles (L29) give a glance in the T3 sidebar; there is no place for detail
across tasks without a shell. Operator picked option A out of: static HTML from tick,
`status --watch` in a terminal, the draft PR body, Grafana/Prometheus.

Proposal: each tick renders `dashboard.html` into the task store from the same data as
`status --json` (pure render function, table-tested), served read-only by a stdlib
`http.server` in the container and opened in a browser or a T3 preview tab. One row per
task: id, stage, status, time in stage, last error, links to the thread and PR. A
meta refresh keeps it current between ticks.

## Why it matters
The operator sees what every task is doing, and why one is stuck, without reading the
task store. No database, no new writer of task state (L03), stdlib only (L15).

## Next step
Decided as L30 (port 127.0.0.1:7332, after L29). Queued as a conveyor task, held until T-0009 merges.
Built in T-0011 (`dashboard.py`, `dashboard_server.py`, `infra/factory/start-dashboard.sh`).
