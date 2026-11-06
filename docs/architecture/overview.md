# Architecture overview

One-page map of the system. Grows as the project does.

## What it is

A dev-only CLI that runs a task conveyor over a target git repo. The operator
adds tasks; a deterministic `tick` advances each task through align → approve →
implement → verify → rebase/re-verify → human review, launching headless agent
CLIs in per-task git worktrees. A scheduled watchdog agent (T3 Code scheduled
task) calls `tick` and escalates anomalies. Full design: `docs/design/v0.md`.

## Stack

CLI: Python 3.14 + uv (L01). Agents: Claude Code (`claude -p`) and Codex
(`codex exec`) via their CLIs. Per-task workflow engine: gsd-core inside the
agent session. Scheduler/UI: T3 Code. See decision_log.md for why.

## Main pieces

TBD as we build. Proposed in `docs/design/v0.md` §Modules.

## Source of truth

- Task state: `<tasks_dir>/<task-id>/task.yaml`, written only by the runner (L03).
- Stage outputs: artifact files next to it (`spec.md`, `verdict.json`, ...),
  written by agents.
- Code: the target repo's git history; per-task branches in worktrees.
- gsd `.planning/` inside a worktree is gsd's own state, read-only to the runner.
