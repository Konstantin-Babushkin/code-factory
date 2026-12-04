# Architecture overview

> **Superseded (L52, 2026-11-26).** This map describes the removed v1 Python runner
> (tick, task store, clients, daemon, dashboard). Today the container runs only `t3 serve`
> and the pipeline is the T3 workflow `cf` (live versions in `t3/workflows/cf.ts`: pipeline,
> `cf-debt`), `t3/workflows/cf-watch.ts` (`cf-watch`), `t3/workflows/cf-pr-sync.ts` (`cf-pr-sync`, L81), `t3/workflows/cf-merge-batch.ts` (`cf-merge-batch`, L82), `t3/workflows/cf-watcher.ts` (`cf-watcher`, L63, L64), `t3/workflows/cf-tg.ts` (`cf-tg`, L68), the `cf` CLI in the package `t3/bin/cf/`. Pure decisions in
> `t3/workflows/lib/`: `policy.ts` (core pipeline, YOLO, shared helpers), `watch.ts` (alerts), `budget.ts` (spend limits),
> `debt.ts` (debt ranking), `livecheck.ts` (live-check decisions), `tg.ts` (chat-bridge decisions; none of them import `node:*`). I/O: `ports/transcripts.ts`, `spend.ts`, `spend-cli.ts`,
> `livecheck-cli.ts`.
> Read `docs/design/t3-workflows.md` instead. Kept as history.

One-page map of the system. Grows as the project does.

## What it is

A dev-only CLI that runs a task conveyor over a target git repo. The operator
adds tasks; a deterministic `tick` (L07) advances each task, as `(stage, status)`,
through a yaml stage pipeline (L18): by default discuss → plan → implement →
rebase → run_checks → run_e2e → ai_review → acceptance_run → human_review (draft PR, L12),
with human gates
on discuss, plan and human_review (order and Phase 3 behavior: L24). Each task is one
T3 Code thread with its own worktree (L08); tick sends one message per agent
stage, and the verifier stage runs in a short-lived thread on another model;
`acceptance_run` runs the spec's checks in another fresh thread, in its own
worktree branched from the task branch (L28). Everything runs inside the
`factory` container (L10). A code watchdog (L19), run by `code-factory daemon`
inside the container next to `tick` (and next to `manager run` when a manager is
configured, L49), checks health and runs a closed runbook;
the watchdog is the only alert sender, to Telegram (L11, L26). Full design:
`docs/design/v0.md`. Diagrams (components, state machine, sequences,
operator flow): `docs/architecture/workflow.md`.

## Stack

CLI: Python 3.14 + uv (L01). Runtime: Docker container `factory` running
`t3 serve`, Claude Code, Codex, gsd-core (pinned) (L10). Agents: T3 threads,
Claude implements, Codex verifies. Review: GitHub draft PRs. Alerts: Telegram.
See decision_log.md for why.

## Main pieces

Built so far, all under `src/code_factory/`:

- `__init__`: console entry point.
- `cli`: argparse, dependency building, output, JSON log setup.
- `operations`: typed operator commands (init, add, status, show, approve,
  reject, answer, retry, hold, resume, cancel, stop, start, drain, undrain, unpause, report, tick
  --dry-run); the layer a future Telegram bot shares.
- `status`: the fixed status vocabulary and its two status sets; a leaf that
  imports only `enum` (L22).
- `pipeline`: load the stage pipeline (shipped default or the `factory.yaml`
  override) and parse the task's pinned copy; validation is delegated to
  `pipeline_rules`.
- `pipeline_rules`: the pure L18 rule checks behind `check_pipeline`; imports
  only `models` and `reports`.
- `reports`: typed report models built from each stage's `produces` schema.
- `lifecycle`: pure transition and dispatch policy that interprets each task's
  pinned pipeline; imports only `models` and `status` (ARCH-01 widened by L22).
- `task_store`: task dirs, atomic writes, journal, tick lock, run dirs, artifacts,
  feedback, STOP, DRAIN and `last_tick_at`; written only through runner commands (L03).
- `tick`: the orchestrator. Guards (STOP, config, gsd pin), reconcile every run
  in flight, follow PRs at the final gate, decide and dispatch; the only module
  that applies lifecycle events to the store (L24).
- `health`: pure stall, timeout, backoff and cost rules over parameters; used by
  `tick` and the watchdog (L18). Imports neither `lifecycle` nor the store.
- `alerts`: the typed `Alert`, text clip, the `alerts.jsonl` dedupe ledger and
  `deliver()` (send, then record, bounded retries); imports `models` and `ports`
  only (L26).
- `watchdog_checks`: the pure closed set of nine checks over a snapshot, findings
  `{check, task, observed, threshold, source}` and the task events that need a
  human; no store, client, process or tick.
- `watchdog`: the `code-factory watchdog` shell. Reads the store through a
  reader-only view, probes t3 and disk, runs `tick` once for a `run_tick`
  finding, alerts what survived; writes `alerts.jsonl` and `alerts_destination.json`
  (L43).
- `scoring`, `stats`: pure derived views over the journal facts and the pinned
  pipeline (run scores, task outcome, per-stage failure rates); `code-factory
  stats` reads them and writes nothing (L28, D-16). `code-factory export <id>`
  saves a finished task's brief, spec, artifacts, verdict and scores as a replay
  fixture under `<tasks_dir>/fixtures/<id>/`, the only place it writes (L28, D-17).
- `debt_feeder`: inside `tick` on an idle conveyor (and while at most `max_waiting_at_first_stage` tasks wait at the first gate, L37), reads the tech-debt backlog at
  the fetched base and creates one `debt` task per backlog path, forever.
- `daemon`: `code-factory daemon` runs `tick`, `watchdog` and, only when
  `factory.yaml` has a `manager:` section, `manager run` as timed
  subprocesses on the intervals in `factory.yaml` (a file that fails to load at
  start falls back to the default intervals, L43); imports `process` only.
- `manager`: pure manager rules (L49): candidates, verdict validation and forced
  escalation, turn cap, soul assembly, per-verdict agreement; table-tested.
- `manager_store`: file I/O under `<tasks_dir>/manager/` (decision log, run records,
  verdicts, desk thread id) and the soul readers; the decision log has one writer.
- `manager_run`: `ManagerRunner`, behind `code-factory manager run`: starts, polls and
  settles one session thread per decision and applies verdicts only through `operations`.
- `manager_desk`: creates the one persistent desk thread (`code-factory manager desk`)
  the human talks to about decisions and soul drafts.
- `dashboard`, `dashboard_server`: at the end of each tick a pure render of every
  task's position writes `<tasks_dir>/dashboard.html` (a failure is logged, never
  task state); `code-factory dashboard` serves only that file read-only on 7332,
  started by the entrypoint beside the daemon with no token (L30). The page refreshes its table in place (L36),
  hides finished tasks by default and keeps the view in the URL, flags a stale render
  and asks for a reload when the page code changes (L40).
- `usage`: `CompositeUsage`, one `UsageSource` reader per agent provider; a
  provider with no reader is cost-unknown and never refuses the tick (L25).
- `render`: stage messages and the PR body from templates, artifact yaml blocks
  and the report contract appended to every agent message.
- `stages`: one executor per stage kind through a closed registry (`agent`,
  `command`, `rebase`, `publish_pr`), each with `prepare`, `start`, `poll`,
  `cancel`, `workdir`. Executors do I/O through ports and never write task state
  or import `task_store`. `stages/branches` names the runner-chosen branches and
  refuses destructive git on any other branch (L24 amendment, WR-05).
- `models`: typed shapes for `task.yaml`, `factory.yaml`, `journal.jsonl` and the
  pipeline spec, plus the adapter-facing results (`ThreadState`, `PrRef`, rebase
  outcomes); no rules.
- `process`: subprocess runner, secret redaction and `secret_values`; holds no
  vendor knowledge.
- `ports`: the vendor-neutral `AgentIDE` (incl. `ping`), `CodeHost`,
  `SourceControl` (incl. `list_files_at_ref` and `read_file_at_ref`),
  `UsageSource` and `Notifier` protocols and their errors (L23, L24, L26).
- `clients/git`: fetch, rebase, push and cleanup through the `git` CLI
  (the `SourceControl` port).
- `clients/t3`: project and thread operations through the `t3` CLI.
- `clients/github`: draft PRs and PR state through the `gh` CLI.
- `clients/telegram`: alerts through the Telegram Bot API.
- `clients/claude_usage`: Claude transcripts in the container as deduplicated
  token usage, zero-token records dropped; the reader for the Claude provider,
  priced with `factory.yaml` `prices` (L24, L25).
- `clients/gsd`: the installed gsd version, compared with the `gsd_version` pin.

Write path: `cli` -> `operations` (or `tick`) -> `lifecycle.transition` -> atomic
`task.yaml` -> one `journal.jsonl` line. `tick` saves a run's lease before it
calls the IDE (intent first), so a crash is reconciled by the next tick. Stage ids appear only in the pipeline
yaml; no module names a default stage id, and no module other than `status`
and `lifecycle` names a status. Rest of the proposed layout:
`docs/design/v0.md` §Modules.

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
