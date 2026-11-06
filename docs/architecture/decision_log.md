# Decision log

Locked decisions. Cite by id (L01, L02, ...). Agents must not re-litigate a
logged decision; to change one, add a new entry that supersedes it.

## L01 — Stack

Python 3.14 + uv, mypy strict, ruff, pytest, import-linter. Reason: typed
boundaries (Pydantic-style schemas for task files and agent outputs), easy
subprocess/git orchestration, matches the operator's house values.

## L02 — Standalone, dev-only tool

code-factory is its own repo, used only by developers, like a library/tool for
building software. It drives work in *target* repos; it is never deployed as a
service. Reason: operator decision (2026-11-06).

## L03 — File-based task store, one writer

Tasks are a data structure in a dedicated directory (inside or outside the
target repo, set by config): one directory per task. The runner is the only
writer of task state; agents write only their stage artifacts. Reason: durable,
diffable, readable by agents and humans without a server; single writer avoids
the multi-writer drift observed in Gas Town.

## L04 — Alignment gate is configurable, human approval by default

Before implementation, an agent restates the task as a spec with acceptance
checks. By default the human approves it before work starts; the gate mode is
configurable. Reason: operator decision (2026-11-06); practitioner reports name
review bandwidth as the bottleneck, so human effort moves to the spec.

## L05 — WIP cap on work awaiting human review

New implementation work pauses while the number of tasks awaiting final human
review is at the cap. Cap is configurable in the 5-10 range. Reason: operator
decision (2026-11-06); limits stale branches and review rot.

## L06 — Dogfood: first target repo is code-factory itself

v0 is built by hand (gsd); once the loop works, code-factory processes its own
backlog. The runner executes from a pinned install, not from the working tree it
is modifying. Reason: operator decision (2026-11-06).
