# code-factory — AGENTS.md

Standing brief for every AI agent working in this repo. Read it first. All
agents (Claude Code, Codex, Cursor, ...) read this one file; `CLAUDE.md` is a
symlink to it.

Keep this file short. It is loaded on every interaction. Project detail lives in
`docs/` and is read on demand.

## What we're building

A task conveyor for software engineering work: a senior engineer queues tasks,
AI agents of different roles align on the spec, implement in git worktrees,
verify with a different model, and hand finished work back for human review —
24/7, falling back to tech debt when the queue is empty.

Design: `docs/design/v0.md`. System map: `docs/architecture/overview.md`.
Global requirements: `docs/requirements/`. How the human drives this: `docs/HOW_TO_DEVELOP.md`.

## Stack

A T3 Code workflow (TypeScript, Node type stripping) plus a stdlib Python CLI (`cf`), Python
3.14 + uv for the CLI and the checks. Dev-only, no database of our own: run state lives in
T3's workflow journal. The `factory` Docker container runs only `t3 serve` with the cf workflow
deployed (live versions in `t3/workflows/cf.ts`, L52); each task is one workflow run. Review via GitHub draft PRs, alerts from `cf-watch`.

Why this stack and every other locked choice: `docs/architecture/decision_log.md`
(cite decisions by id, e.g. L01).

## The T3 workflow pipeline (cf@8 to cf@11, L51)

The pipeline runs as a T3 workflow; the v1 Python runner is removed (L52). Source: `t3/` —
`workflows/cf.ts` (wires and registers cf@8 to cf@11 and `cf-debt`), `workflows/lib/pipeline.ts` (the cf@8 to cf@11 body on the
engine port `lib/ports/engine.ts`), `workflows/cf-watch.ts` (`cf-watch`), `workflows/cf-pr-sync.ts` (`cf-pr-sync`, ends a review wait whose PR is merged or closed on GitHub, L81), `workflows/cf-merge-batch.ts` (`cf-merge-batch`, started by `cf merge-batch`: many PRs merged with `[skip ci]`, one deploy per chunk, L82), `workflows/cf-watcher.ts` (`cf-watcher`, the watcher clock: its tick wakes one thread per shift, L64; the role is `.ai_skills/watcher`), `workflows/cf-tg.ts` (`cf-tg`, the operator's Telegram chat with the watcher thread, L68), pure `workflows/lib/policy.ts` and
`lib/watch.ts` (alert decisions) with table tests and fake-engine scenarios in `t3/tests/` (`make t3.test`), prompts,
the `cf` CLI, a typed stdlib-only Python package in `t3/bin/cf/` (L59). `make t3.deploy`
installs it into `~/.t3/workflows` (inside the container; the entrypoint runs it at start).
Read `docs/design/t3-workflows.md` and `docs/guides/t3-workflows.md` first; the T3 workflow API
is in `.ai_skills/t3-workflows/SKILL.md`.

- Changing a workflow body that has live runs (`cf ls`): bump `version`, keep the old body until
  its runs end; never rename, reorder or re-type a live version's steps.
- `make t3.deploy` hot-reloads `cf.ts`, `lib/` and prompts, no T3 restart: `cf.ts` imports policy
  dynamically (mtime in the URL) and deploy stamps the deployed `cf.ts` with a lib hash, since the
  loader reloads a file only when its bytes change. A reload re-runs in-flight steps: deploy when no
  long step runs. An image update restarts T3 and redeploys `t3/` from that commit (L52).
- cf@8 to cf@11 are the registered versions (L72, L75, L83, L84); `cf add` and `cf-debt` start cf@11, cf@8, cf@9 and cf@10 stay until their runs end.
  Both merge in one step `yolo-merge-<k>` (L62) and add steps only on the runtime path (the repo config's `runtime.enabled`,
  L61); with it off a run has none of them. cf@9 also frees the run slot while a run waits on a person at the spec gate, the plan
  gate or a failed-step ask, unless the repo config sets `holdSlotWhenBlocked` (L75). cf@10 also builds a PR walkthrough page
  before each human review ask whose head has none (`walkthrough-*` steps; never blocks the run; L83). cf@11 runs every step with external
  I/O as `stepTry`: an idempotent one retries with backoff, then a failure asks retry / stop and gives the run's slot back (L84), instead of
  pausing the run in the engine with the slot held. `t3/tests/step-names.test.ts` pins all four versions' steps. Docker is touched only inside those steps and `onEnd`.
- New decisions in the workflow go into `lib/policy.ts` as pure functions with table tests.

## How to verify (the gate)

Nothing is "done", "fixed", or "working" until checks pass. The one command:

```
make verify
```

`verify` = ruff lint + format check (`t3/bin`, `tests`) + mypy strict (`tests`, `infra/factory`, the `cf` package) +
import-linter (`make lint-imports`) + mutmut over the cf pure modules (`make py.mutation`, 80% killed) +
fake-done marker scan + pytest (infra and debt-label tests) + `t3.test` (cf policy). State the command you ran and the result line in your
reply. Predicting that tests pass is not the same as running them.

## Stop and ask first

Surface to the human and wait for a decision when:

- An architectural claim isn't in the decision log.
- A locked decision (Lxx) looks wrong — propose changing it, don't just
  ignore it.
- A library/API/CLI behavior is unverified after a real check.
- Evidence conflicts (doc vs code vs prior decision vs what the human said).
- A destructive operation is involved (`git reset --hard`, force push, `rm -rf`,
  deleting branches/worktrees, overwriting uncommitted work).
- A choice trades stability for speed — pick stability and surface it.

Ask format: the trigger, 2-3 options, your recommendation, then wait.

## Decisions

- `docs/architecture/decision_log.md` is the single source of locked decisions.
- `docs/architecture/decision_log_v1.md` holds the superseded v1-runner decisions, kept for history, not binding;
  `decision_log.md` keeps a stub per moved id.
- `docs/architecture/ideal_decisions.md` holds target decisions that are not in the MVP
  (I01...); promote one into the decision log when its trigger fires.
- New non-trivial choice: give 2-3 options + tradeoffs + a recommendation, let
  the human pick, then log it as a new `Lxx`. Don't re-litigate logged decisions.
- Ground claims in evidence: a cited decision, a file you read, a command you
  ran, docs you fetched, or the human's confirmation. Flag guesses as
  `ASSUMPTION:` and surface them before acting.

## Keep it simple, keep it small

- Simplest solution that actually works. Three similar lines beat a premature
  abstraction. Don't add speculative features or flexibility nobody asked for.
- Default to surgical edits. Don't refactor or rename adjacent code unless asked;
  note the tangent and raise it after.
- One concern per commit. Commits are semantic checkpoints — one logical unit of
  work, not micro-commits.

## Project invariants

- The T3 workflow journal is the only task state; only cf workflow steps (live versions in
  `t3/workflows/cf.ts`) and `cf` (through `t3 workflow`) change it. Agents write only their stage artifacts in the worktree.
- Every step is replay-safe: the body replays from the top after a wait or restart, so side
  effects, I/O, clock reads and store reads live inside `step` or `agent`, and code between
  them is deterministic.
- Pipeline decisions are pure functions in `t3/workflows/lib/policy.ts` with table tests;
  `cf.ts` only wires steps.
- Agents, models and commands come from the repo config (`config/repos/<repo>.json`); the
  workflow picks no agent or model itself.

## Finishing work properly

New behavior ships with its tests, a log line on the important decision
branches, and a rollback path on anything touching git or task state — in the
same change, not as a follow-up. Don't leave `TODO`, `pass`, or unreachable
branches as if they were finished.

## Capturing ideas and debt (don't lose them)

Non-blocking work survives in files, not just in a reply. One file per item,
`YYYY-MM-DD-short-slug.md`, from `docs/<dir>/TEMPLATE.md`. No INDEX file: the
directories are the index (L35); list with `make debt.list` / `make ideas.list`.

- Good idea that isn't for now → `docs/ideas/`.
- Known-bad code, missing test, risky shortcut, deferred fix → `docs/tech_debt/active/`.
  Tag `Severity:` — **blocker** (corruption / silent partial success /
  source-of-truth / paid-API drain) | **must** (correctness/maintainability, or
  deferred with a named trigger) | **nice**. Also tag `Effort: low | high`
  (rubric in TEMPLATE.md). The filing agent sets both; a human never assigns
  labels. `make verify` fails on a missing or invalid label.
- Blocker → fix it now or stop and ask; never just file it and move on.
- On fixing debt: flip `Status: resolved`, add `Resolved in:` with the task id (T-NNNN, for a squash-merged cf task) or a commit sha, `git mv` into
  `docs/tech_debt/resolved/` — in the same commit as the fix.
- Not worth fixing or a duplicate: `Status: wontfix` + `Closed:` reason, same move
  (L32). Never for a blocker.
- Before your final reply, state whether you filed any item and its path.

## Tools and skills

- Reuse the project's command surface (`Makefile`) instead of ad-hoc shell.
- Planning and execution: gsd skill suite (`gsd-plan-phase`, `gsd-execute-phase`, ...).
- User-facing text (explanations, reviews): caveman — terse, no filler.
- Commit messages: Conventional Commits, normal prose — NOT caveman.
- Writing code: ponytail — simplest thing that works, no speculative abstractions.
- Project-specific skills live in `.ai_skills/` (see its `README.md`). When a
  project workflow repeats, add a skill there (use `skill-creator`) instead of
  re-deriving it each session.
- Parallel work: `make worktree.new SLUG=<slug>`; land the branch through a GitHub PR, never by committing on the root checkout's `main` (L67).

## Code style

Full coding standard: `docs/CODING_VALUES.md` — read it before writing code.
The essentials:

- Explicit types at every boundary; mypy strict, no `Any`, no `dict[str, Any]`.
  Pydantic (or dataclasses) for task files and agent outputs.
- No docstrings or comments except a non-obvious *why*.
- One operation per function, one concern per module. Decide and act in
  separate functions.
- Positive boolean names (`is_approved`), never negated.
- Bounded retries with attempt count + last error persisted on the task; no
  infinite loops, no silent fallbacks.
