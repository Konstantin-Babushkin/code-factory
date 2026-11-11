# code-factory

## What This Is

A dev-only CLI that runs a task conveyor over a target git repo (L02). A senior engineer queues tasks; AI agents in roles (aligner, implementer, verifier, watchdog) align on a spec, implement in git worktrees, verify with a different model, and hand finished work back as draft PRs for human review, 24/7, falling back to tech debt when the feature queue is empty. A deterministic `code-factory tick` owns every state transition (L07); agents run as T3 Code threads inside the `factory` Docker container (L08, L10).

## Core Value

Queued tasks come back as verified, spec-matching draft PRs ready for human review, with every state transition decided by deterministic code and never by an LLM.

**Success metric (developer-facing):** the conveyor processes code-factory's own backlog unattended (L06 dogfood, M5), with every task passing `make verify` and a cross-model verdict before a draft PR is opened.

## Requirements

### Validated

- ✓ Container `factory` (M0, pre-roadmap): Docker image running `t3 serve`, claude, codex, gsd-core (pinned), git, uv, gh; compose with named volumes and explicit secrets; linked into the operator's host T3 (`infra/factory/`, commits 9d1920a, 4234a95)
- ✓ Design spikes resolved (O7 thread liveness/completion signals, O8 headless `t3 serve` + linking): findings recorded in `docs/design/v0.md` section 15
- ✓ Locked decisions L01-L15 and project coding standard (`docs/architecture/decision_log.md`, `docs/CODING_VALUES.md`)
- ✓ Typed clients (Phase 2, CLIENT-01..05, SEC-01, ARCH-03): git, T3, GitHub and Telegram behind ports with fakes and a shared contract suite; tokens never reach errors or logs; live t3 and Telegram smoke passed. Validated in Phase 2: Clients
- ✓ Lifecycle rewrite (Phase 1, PIPE-01..06): yaml stage pipeline loaded and validated, task state `(stage, status)`, pure `StageDone(outcome)` interpreter, `lifecycle dump|check`, AST naming guard. Validated in Phase 1: Lifecycle Rewrite
- ✓ Watchdog, alerts and debt feeder (Phase 4, WATCH-01, ALERT-01..02, DEBT-01..02, SCHED-01, SECRET-01): code-only watchdog with nine checks, deduped Telegram alerts, `code-factory daemon` scheduling tick and watchdog, tech-debt feeder; live UAT and security audit passed 2026-11-11 (L26, L27). Validated in Phase 4: Watchdog, Alerts and Debt Feeder

### Active

Full list with IDs: `.planning/REQUIREMENTS.md` (64 v1 requirements). One phase per design v0 section 14 milestone.

- [ ] M1 / Phase 1: typed models, file task store with journal and tick lock, pure lifecycle + dispatch policy, operator CLI (`init add status show approve reject hold resume cancel tick --dry-run`), no agents
- [ ] M3 / Phase 3: full `tick` (reconcile, leases, retries, budgets, ESTOP, reports, rebase, publish draft PR)
- [ ] M5 / Phase 5: dogfood, code-factory processes its own backlog

### Out of Scope

- Server, web UI, or database — status is a CLI command; watching happens in T3 threads and the task directory (L02, v0 non-goals)
- Auto-merge to the base branch — operator merges, code-factory never does (L12)
- Multi-repo or multi-operator coordination — v0 targets one repo, one operator
- Custom agent runtime — agents run in T3 threads (L08); per-task workflow inside implement is gsd-core
- Metrics stack — structured logs, `status --json`, journal and Telegram alerts are the monitoring baseline (L11)
- Agents running on the operator's host — container only (L10)
- LLM-driven state transitions or agents writing task state — runner is the only writer (L03, L07)
- Depending on gsd internals (`.planning` body, STATE.md prose) — gsd is used inside implement only (L09)

## Context

- Runtime: Python 3.14 + uv CLI inside the `factory` container; task state lives in files under `/factory/tasks/<repo>/` (L13), one directory per task, no database.
- Current code: only `src/code_factory/__init__.py` and an empty smoke test. Tooling already configured: ruff, mypy strict (`disallow_any_explicit`), import-linter, pytest, `make verify`.
- Prior art reviewed (OpenAI Symphony, Gas Town, gsd-core): reconcile before dispatch, deterministic daemon with LLM only for judgment, `verified_base_sha` to skip re-verify, ESTOP file, bounded retries. Avoid: agents writing their own state, multi-writer stores, uncapped retries.
- Spike results: Claude as implementer and Codex as verifier is the default. Codex login is deferred (O9): the interim verifier is a fresh Claude session on a different model (tech debt `2026-11-06-codex-verifier-deferred`).
- Open: O10 (does `code-factory init` create the T3 project via `t3 project add`, or by hand) is decided before Phase 2.
- Design is DRAFT (`docs/design/v0.md`, wins over `docs/architecture/workflow.md` on conflict); only items citing an Lxx are locked. Ingest report: `.planning/INGEST-CONFLICTS.md` (0 blockers).

## Constraints

- **Tech stack**: Python 3.14 + uv, mypy strict, ruff, pytest, import-linter (L01); runtime deps pydantic v2 + pyyaml only, dev adds `types-PyYAML` and the pydantic mypy plugin (L15)
- **Verification gate**: nothing is done until `make verify` passes (ruff lint + format, mypy strict, import-linter, fake-done marker scan, pytest); applies to every phase
- **Single writer**: runner (`tick` and operator commands) is the only writer of `task.yaml`; agents write only stage artifacts (L03)
- **Boundaries**: `lifecycle` imports only `models`; `clients/*` never import `lifecycle`, `tick`, or each other; agent CLI flags and output formats stop at their client module
- **Replay safety**: re-running `tick` after a crash must not double-dispatch or lose a result; writes are atomic (temp + rename) and state is written only after the operation it records succeeded
- **Security**: agents only inside the container, non-root, secrets passed explicitly and never written to task store, prompts or logs (L10)
- **Dependencies**: any new dependency needs operator approval and a logged decision
- **Method**: TDD for production behavior; new behavior ships with tests, decision-branch logging and a rollback path in the same change

## Key Decisions

<decisions>
## Locked Decisions (ADR: docs/architecture/decision_log.md)

Do not re-litigate. To change one, propose superseding it with a new Lxx.

- **L01 Stack:** Python 3.14 + uv, mypy strict, ruff, pytest, import-linter; typed schemas for task files and agent outputs.
- **L02 Standalone dev-only tool:** own repo, used by developers, drives work in target repos, never deployed as a service.
- **L03 File-based task store, one writer:** one directory per task; runner is the only writer of task state; agents write only stage artifacts.
- **L04 Alignment gate configurable, human by default:** agent restates the task as a spec with acceptance checks; human approves before work starts unless gate=auto.
- **L05 WIP cap on awaiting review:** new implementation pauses while `awaiting_review` count is at the cap; cap configurable in 5-10.
- **L06 Dogfood:** v0 is built by hand (gsd); then code-factory processes its own backlog, running from a pinned install, not the working tree it modifies.
- **L07 Deterministic tick, LLM watchdog:** `tick` is plain Python and owns every transition; the watchdog runs `tick`, reads `status --json`, escalates, and never edits task files.
- **L08 One task = one T3 thread:** own worktree; tick sends one message per stage and polls; results return through `code-factory report`, validated by the runner.
- **L09 Spec format: own prompt + schema:** align uses a code-factory template and validated spec schema, not `gsd-spec-phase`; gsd is used inside implement only.
- **L10 Container from day one:** agents never run on the operator's host; one `factory` image; secrets passed explicitly.
- **L11 Monitoring baseline:** structured JSON logs, `status --json`, append-only transition journal per task, Telegram alerts; no metrics stack.
- **L12 Final review via draft PR:** runner pushes `cf/<task>` and opens a draft PR; target CI is an extra gate; operator merges, code-factory never does.
- **L13 Task store outside the target repo:** default a container volume `/factory/tasks/<repo>/`; backup = volume snapshot.
- **L14 Prompt templates use stdlib `string.Template`:** rendered with `substitute()`; no loops or conditionals in templates.
- **L15 Runtime deps pydantic + pyyaml:** task files, config, journal entries and agent outputs are pydantic v2 models; YAML via `safe_load` / `safe_dump`; dev adds `types-PyYAML` and the pydantic mypy plugin.
</decisions>

Roadmap-level decisions (not ADR-locked):

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| M0 recorded as Validated; phase numbering starts at 1 = M1 | M0 container shipped before roadmap creation | — Pending |
| 5 phases map 1:1 to design v0 section 14 milestones M1-M5 | Operator-directed; each milestone is a verifiable delivery boundary. Overrides `coarse` granularity (2-4 phases) | — Pending |
| `research: false` in config | Design is locked and spiked | — Pending |
| v0 and workflow.md reference each other | Benign mutual pointer; v0 wins on conflict | ✓ Good |

## Evolution

This document evolves at phase transitions and milestone boundaries.

**After each phase transition:**
1. Requirements invalidated? Move to Out of Scope with reason
2. Requirements validated? Move to Validated with phase reference
3. New requirements emerged? Add to Active
4. Decisions to log? Add to Key Decisions (and a new Lxx in `docs/architecture/decision_log.md` if non-trivial)
5. "What This Is" still accurate? Update if drifted

**After each milestone:**
1. Full review of all sections
2. Core Value check: still the right priority?
3. Audit Out of Scope: reasons still valid?
4. Update Context with current state

---
*Last updated: 2026-11-11 after Phase 4 (Watchdog, Alerts and Debt Feeder) completion*
