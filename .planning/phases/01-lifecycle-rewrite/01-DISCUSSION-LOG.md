# Phase 1: Lifecycle Rewrite - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-11-07
**Phase:** 1-Lifecycle Rewrite
**Areas discussed:** Status vocabulary, Outcome routing, Pipeline change vs in-flight tasks, Gate source

---

Operator found the first gray-area menu too technical and asked for a plain pitch, then a list of problems with options, priority: simplicity, maintainability, low coupling.

## Status vocabulary

| Option | Description | Selected |
|--------|-------------|----------|
| Yaml-declared statuses | Flexible; every consumer depends on the yaml | |
| Fixed set in code | queued, running, waiting, blocked, failed, held, done, cancelled | ✓ |

**User's choice:** Fixed set in code.

## Outcome routing

| Option | Description | Selected |
|--------|-------------|----------|
| Per-stage routing tables in yaml | More power, a mini workflow engine | |
| One fixed rule | ok next; fail to on_fail or retry then failed; needs_human/questions to blocked | ✓ |

**User's choice:** One fixed rule.

## Pipeline change vs in-flight tasks

| Option | Description | Selected |
|--------|-------------|----------|
| Pin a pipeline copy per task | Safe, extra file and sync logic | ✓ |
| Live reload + orphan check | Simple, tasks can lose their stage | |

**User's choice:** "no live update", confirmed as pinning. Old `task.yaml` with `state:` hard-breaks, no migration.

## Gate source

| Option | Description | Selected |
|--------|-------------|----------|
| A: stage `gate:` in yaml only | One source; different gate needs a different pipeline | ✓ |
| B: yaml default + per-task override | Flexible, two sources and a precedence rule | |

**User's choice:** A, after an explanation (first answer was "I don't understand").

## Claude's Discretion

Module layout and import contract, default prompt files, enforcement mechanism for "no stage names outside the pipeline", operator event names, REQUIREMENTS re-mapping.

## Deferred Ideas

Per-task gate override; per-stage routing tables; in-flight pipeline migration.
