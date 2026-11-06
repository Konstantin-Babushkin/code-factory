# Architecture overview

One-page map of the system. Grows as the project does.

## What it is

A dev-only CLI that runs a task conveyor over a target git repo. The operator
adds tasks; a deterministic `tick` (L07) advances each task through align →
approve → implement → verify → rebase/re-verify → draft PR (L12). Each task is
one T3 Code thread with its own worktree (L08); tick sends one message per
stage. Everything runs inside the `factory` container (L10). A T3 scheduled
watchdog calls `tick` and escalates; alerts go to Telegram (L11). Full design:
`docs/design/v0.md`. Diagrams (components, state machine, sequences,
operator flow): `docs/architecture/workflow.md`.

## Stack

CLI: Python 3.14 + uv (L01). Runtime: Docker container `factory` running
`t3 serve`, Claude Code, Codex, gsd-core (pinned) (L10). Agents: T3 threads,
Claude implements, Codex verifies. Review: GitHub draft PRs. Alerts: Telegram.
See decision_log.md for why.

## Main pieces

TBD as we build. Proposed in `docs/design/v0.md` §Modules.

## Source of truth

- Task state: `/factory/tasks/<repo>/<task-id>/task.yaml` (volume outside the
  target repo, L13), written only by the runner (L03). Transition history:
  `journal.jsonl` next to it.
- Stage outputs: artifacts next to it (`spec.md`, `verdict.json`, ...),
  submitted by agents via `code-factory report` and validated.
- Code: the target repo's git history; per-task `cf/<task>` branches; review
  state: the GitHub PR.
- Live agent conversation: the task's T3 thread (observability, not state).
- gsd `.planning/` inside a worktree is gsd's own state, read-only to the runner.
