# code-factory — Coding Values

What code this project welcomes and rejects. Agents read this before writing;
reviewers judge against it. `AGENTS.md` carries the short version loaded every
turn — this is the full reference, read on demand.

The owner can override any value — when they do, log it as a decision (`Lxx` in
`docs/architecture/decision_log.md`) and update this file. An agent that
disagrees with a value raises it; it does not quietly ignore it.

## Vision

Code reads like the architecture says it works. Open a file → see its
responsibility, its data, its failure path. No hidden state, no lifecycle spread
across the codebase, no clever indirection. Stable > fast.

Top-level code shows the real decisions: lifecycle transitions, gate rules,
dispatch order, retry/give-up rules. Technical detail — CLI flags, subprocess
plumbing, git porcelain, file layout of a task dir — hides behind intent-named
boundaries.

## Stack

- **Runtime:** Python 3.14 + uv. Why → `L01`.
- **Storage:** files (one directory per task). Why → `L03`.
- **External processes:** `git`, `claude`, `codex`, gsd-core (inside agent sessions).

## Code values

- Explicit types at every boundary (task files, agent outputs, CLI results,
  config). No implicit `Any` / `dict[str, Any]` / untyped escape hatch.
- Self-documenting code. Names carry meaning. Comment only where the *why* isn't
  obvious — never to restate the code.
- One operation per routine, one concern per module. A file that grows to mix
  concerns = a boundary problem → surface it, don't bury it.
- Information hiding: each module hides one design secret — a likely-change area,
  an external format, a complexity source. Agent CLI shapes stop at their client.
- Simplest thing that works. No speculative features, no flexibility nobody
  asked for.
- Build exactly to the spec — every acceptance criterion met, nothing extra.
- Limits/caps (WIP, attempts, budget, timeouts) live in config + code checks.

## Coupling

- One writer per piece of state. Task state: the runner only (L03).
- Cross-module reads via typed views or the owner's functions, never by reaching
  into another module's files.
- Shared code = error classes, base types, cross-cutting helpers. Not lifecycle
  logic.
- No singletons, no mutable globals. Dependencies built at the CLI entry point
  and passed explicitly; tests pass fakes for external processes only.

## File + function boundaries

Surface a boundary problem to the human when:

- A function can't be named in one sentence → mixed responsibilities.
- A file mixes concerns (subprocess + persistence + lifecycle rule together).
- A change needs editing 3+ unrelated places → coupling problem.
- A param list passes ~5 raw args → group into a typed object.
- Nesting passes ~3 deep → guard clauses / early returns.
- A function both decides and acts → split "decide" from "do".

## Validation + assertions

Validate at the boundary, then trust the types inside.

- Task files, config, agent outputs: parsed into typed models on read; malformed
  → explicit error state on the task, never a silent default.
- Agent outputs are untrusted: schema-validate, and re-run the deterministic
  checks (the target repo's verify command) instead of trusting a claimed pass.
- Assertions for invariants types can't express ("task must be `approved`
  before `implementing`").

Naming: positive boolean predicates (`is_approved`, `has_worktree`).

## Naming

English throughout: identifiers, files, comments, commits, PR titles.
User-facing strings may be localized.

## State management

- One source of truth per fact. Task lifecycle: `task.yaml`. Code: git.
- Ephemeral op state (lease holder, pid, heartbeat, attempt, last error) = fields
  on the task record, not a side store.
- In-memory holds only non-serializable handles; a restart drops them by design
  and `tick` rebuilds from files.
- Data-shape classes stay shape-only. Transitions and rules live in lifecycle
  functions, not methods on the model.
- Writes are atomic (write temp + rename) so a crash never leaves a half-written
  task file.

## Failure handling

- **Critical** (task state writes, merging to a base branch, deleting worktrees
  or branches): fail loud. Raise and surface. No silent retry, no fallback.
- **Non-critical** (agent stage runs, notifications, debt discovery): bounded
  retry + backoff (attempt cap, max delay). Exhausted → task goes to a terminal
  `failed`/`blocked` state with last error, logged, surfaced in `status`. No
  zombie loops. `tick` reconciliation picks up dead runs.

## External process clients

Each external tool gets one client module: `git`, `claude`, `codex`.

- The client owns command-line construction, environment, timeouts, output
  parsing, and log redaction.
- The client returns our own types; raw CLI JSON never escapes it.
- Tests use real `git` in temp repos; agent CLIs are faked at the client
  interface (they cost money and are nondeterministic).

## Testing

- **Unit** — pure lifecycle/policy rules as table tests; names read like
  requirements.
- **Integration** — real git, real filesystem, temp dirs; crash/replay of `tick`.
- **E2E** — one scripted run with fake agent CLIs end to end; an opt-in smoke
  with real CLIs on a throwaway repo.
- Assert behavior, not internal call counts or private methods.

## Logging + sensitive data

- Structured logs with task id, stage, attempt, run id.
- Redact by default: prompts, agent transcripts, diffs. Store transcripts as
  task artifacts, not in logs. Hash for correlation when needed.
- Every decision branch (dispatch, skip, give up, gate wait) logs why.

## Tech debt + refactoring

- Refactor for taste = no. Refactor when a boundary breaks = yes, as its own
  scoped task surfaced to the human.
- Debt found during normal work → a `docs/tech_debt/active/` item. No silent fix
  in an unrelated change.
- A deliberate cut is a logged tech_debt item with a trigger and the owner's
  sign-off, never silent.

## Operational baseline

Ships with the initial implementation, not as a follow-up: tests per the
pyramid, structured logs at decision branches, atomic state writes with rollback
on git failures, typecheck + lint clean at commit, no fake-done markers.

## Dependencies

- Latest compatible versions; commit the lockfile.
- A new dependency = ask first. Ladder: stdlib → already-installed → new.
