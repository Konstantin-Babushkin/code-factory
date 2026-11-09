# Constraints (SPEC intel)

Sources: docs/design/v0.md (SPEC, precedence 1, status DRAFT: only items citing an Lxx are locked) and docs/architecture/workflow.md (SPEC, precedence 2, derived from v0; v0 wins on conflict). Nothing in this file is locked unless it cites an Lxx.

## Task directory layout
- source: docs/design/v0.md section 5
- type: schema
- content:
```
<tasks_dir>/
├── factory.yaml                 # config (see section 9)
├── STOP                         # optional ESTOP sentinel: tick does nothing
└── T-0007-add-retry-cap/
    ├── task.yaml                # state; runner is the only writer (L03)
    ├── brief.md                 # operator input
    ├── spec.md                  # aligner output: restated goal, non-goals, acceptance checks
    ├── questions.md             # agent -> operator questions (blocked)
    ├── answers.md               # operator -> agent answers
    ├── runs/
    │   └── 03-implement/        # one dir per stage attempt
    │       ├── prompt.md        # rendered stage message (string.Template, L14)
    │       ├── report.json      # what the agent submitted via `code-factory report`
    │       ├── verify.log       # runner's own verify_command output
    │       └── verdict.json     # verifier only, schema-validated
    ├── journal.jsonl            # append-only transition journal (L11)
    └── review.md                # runner-generated PR body for final review (L12)
```

## task.yaml typed model
- source: docs/design/v0.md section 5
- type: schema
- content: Typed model, described in source as "Pydantic".
```yaml
id: T-0007
slug: add-retry-cap
kind: feature            # feature | debt
priority: 2              # 1 highest
gate: human              # human | auto  (L04; default from config)
state: implementing
attempt: 1               # within current stage
stage_attempts: {align: 1, implement: 1}
branch: cf/T-0007-add-retry-cap
worktree: /abs/path/.claude/worktrees/T-0007
base_ref: main
base_sha: 3c721ea        # base at worktree creation
verified_base_sha: null  # base the last passing verify ran against
thread_id: 8f2c...       # T3 thread owning this task (L08)
pr_url: null             # draft PR once awaiting_review (L12)
run:                     # lease of the in-flight stage run
  id: 03-implement
  sent_at: 2026-11-06T10:00:00Z
  heartbeat_at: 2026-11-06T10:04:10Z
last_error: null
cost_usd: 1.20           # accumulated across runs
```
Transition history lives only in `journal.jsonl` (at, from, to, reason, run id), not duplicated in task.yaml.

## factory.yaml configuration schema
- source: docs/design/v0.md section 9
- type: schema
- content:
```yaml
target:
  repo_url: git@github.com:<owner>/<repo>.git
  checkout: /factory/repos/<repo>
  base_ref: main
  verify_command: make verify
t3:                                        # optional; provider and model go together; omitted -> the T3 project default model
  provider: claudeAgent
  model: claude-opus-5-5
verifier: {provider: codex, model: gpt-6.1-sol}
gate_default: human                        # human | auto (L04)
auto_gate_max_ambiguity: 0.2
wip_review_cap: 5                          # L05, 5-10
max_running: 3
stall_timeout_minutes: 15
stage_timeout_minutes: {align: 20, implement: 90, verify: 30}
max_attempts_per_stage: 3
backoff: {base_seconds: 60, max_seconds: 1800}
budget_usd: {per_task: 15, per_day: 100}
debt_feeder:
  enabled: true
  source_glob: docs/tech_debt/active/**/*.md
  gate: human
alerts:
  destination: <id>                        # bot token from container secret, never in this file
gsd_version: 1.20.1                        # pinned in the image; mismatch -> tick refuses
```

## Task lifecycle: states
- source: docs/design/v0.md section 6 (authoritative; workflow.md section 2 is a derived view)
- type: protocol
- content:
  - queued: brief written, waiting for a slot. Out: tick (dispatch align)
  - aligning: aligner running. Out: tick (on run end)
  - awaiting_approval: spec ready, gate=human. Out: operator approve / reject / edit brief
  - approved: spec accepted, waiting for an implement slot. Out: tick (dispatch)
  - implementing: implementer running in worktree. Out: tick
  - verifying: runner verify command + verifier agent. Out: tick
  - rebasing: rebase onto current base + re-verify if base moved. Out: tick
  - awaiting_review: draft PR open for final human review (counts toward WIP cap, L05). Out: PR merged (tick sees it) / operator reject
  - blocked: needs operator input (questions.md, conflict, unclear spec). Out: operator answer, back to prior state
  - failed: attempts exhausted / budget exceeded; last_error set. Out: operator retry / cancel
  - held: operator is working in the task thread; tick skips reconcile, stall detection and dispatch for it. Out: operator resume, back to prior state
  - done: PR merged by the operator; worktree removed, thread archived. Terminal
  - cancelled: operator dropped it. Terminal

## Task lifecycle: transitions
- source: docs/design/v0.md section 6 ("pure policy, table-tested")
- type: protocol
- content:
  - queued, slot free -> aligning
  - aligning, spec valid, gate=human -> awaiting_approval
  - aligning, spec valid, gate=auto, spec ambiguity <= threshold -> approved
  - aligning, spec valid, gate=auto, ambiguity > threshold -> awaiting_approval
  - aligning / implementing, agent wrote questions.md -> blocked
  - awaiting_approval, approve -> approved
  - awaiting_approval, reject with notes -> queued (notes appended to brief)
  - approved, implement slot free AND awaiting_review < WIP cap -> implementing
  - implementing, run ok -> verifying
  - verifying, verify cmd green AND verdict pass -> rebasing
  - verifying, verify cmd red OR verdict fail, attempts left -> implementing (verdict issues fed back)
  - verifying, verdict needs_human -> blocked
  - rebasing, base unchanged since verified_base_sha -> awaiting_review (push branch, open draft PR)
  - rebasing, rebased clean -> verifying
  - rebasing, conflict -> blocked (branch kept)
  - awaiting_review, PR merged -> done
  - awaiting_review, reject with notes (or PR review "changes requested") -> implementing (or queued if spec was wrong)
  - awaiting_review, PR closed unmerged -> cancelled
  - any running, run crashed / stalled, attempts left -> same state, re-dispatch after backoff
  - any running, attempts exhausted or budget exceeded -> failed
  - any non-terminal, operator hold -> held (prior state remembered)
  - held, operator resume -> prior state; tick re-reads the thread (a report written meanwhile is applied)

## Tick algorithm
- source: docs/design/v0.md section 7
- type: protocol
- content:
```
tick():
  if STOP exists: log, return
  acquire tick lock (flock on <tasks_dir>/.tick.lock); held -> return   # no overlapping ticks
  config = load factory.yaml (fail -> log + exit nonzero, change nothing)
  tasks = load all task.yaml (malformed -> mark task failed with parse error)
  reconcile(tasks):          # Symphony: reconcile before dispatch
    for each task with run lease:
      thread idle + valid report.json    -> apply run outcome (transition)
      thread idle + no/invalid report    -> nudge once ("report or explain"), then failure: attempt+1
      thread waiting for answer (exit 2) -> blocked, question copied to questions.md
      thread busy + heartbeat stale      -> interrupt, attempt+1 (stall)
      thread busy                        -> leave
    for each awaiting_review task: poll PR state (merged / closed / changes requested)
  decide dispatches (pure): eligible tasks sorted by (kind feature first, priority, created_at)
    respect max_running, per-stage caps, WIP cap on awaiting_review, backoff windows,
    usage-limit pause, per-task and daily budget
  if no feature task eligible and debt feeder enabled -> create one debt task from target backlog
  for each dispatch: ensure thread (t3 thread start --worktree, first stage only)
                     -> render prompt -> t3 thread send -> write lease
  emit alerts for new blocked / failed / awaiting_* / budget events (deduped by task+state)
  release lock
```
`tick` is idempotent: running it twice in a row with no external change makes no second dispatch. A crash at any point leaves files that the next `tick` reconciles.

## Stages and agent contract
- source: docs/design/v0.md section 8
- type: api-contract
- content: All stages run inside the task's T3 thread (L08), cwd = task worktree inside the factory container (L10).
  - align: thread agent (Claude) with align template (L09). In: brief.md, answers.md, target AGENTS.md. Out: spec.md (goal, non-goals, acceptance checks as commands, open questions, self-rated ambiguity 0-1)
  - implement: thread agent runs `/gsd-quick --validate` against approved spec. In: spec.md, prior verdict issues. Out: commits on `cf/<task>`; report.json (summary, files touched)
  - verify: runner runs `verify_command`; then thread agent delegates to Codex (read-only, `--output-schema`). In: spec.md, `git diff base..HEAD`, verify.log. Out: verdict.json `{verdict: pass/fail/needs_human, goal_met, checks_run[], issues[]}`
  - rebase: runner (git), no agent. In: branch, base_ref. Out: rebased branch or conflict
  - publish: runner (git push + gh). In: spec, verdict, verify.log, diffstat, cost. Out: draft PR with review.md as body (L12)
  
  Rules:
  - Runner owns git topology: thread worktree/branch naming at thread start, rebase, commit of leftovers after a stage (`chore(cf): stage leftovers`), push, PR, cleanup after merge.
  - Runner re-runs the deterministic gate (`verify_command`) itself; an agent's "tests pass" is never evidence.
  - Verifier is a different provider than the implementer by default (Claude implements, Codex verifies); configurable per task kind.
  - Every stage message ends with the report contract: the exact `code-factory report <id> <stage> --file <path>` call. `report` validates against the stage schema; invalid is rejected with the validation error so the agent can fix it in the same turn.
  - Prompts are `string.Template` files per stage (L14), shipped as defaults and overridable per target in the task store's `templates/` dir.
  - T3 client hides `t3 thread start/send/show` flags and JSON shapes; returns typed `ThreadState` (idle / busy / waiting_for_answer / failed, last activity, last message).
  - Settings isolation inside the container: the image carries its own `~/.claude` / `~/.codex` config (house rules, gsd pinned), not the operator's personal hooks.

## Operator intervention in a task thread
- source: docs/design/v0.md section 8
- type: protocol
- content:
  - Steer HOW in the thread ("reuse the existing helper", "don't touch X"): allowed; approved spec.md stays the contract.
  - Change WHAT through the CLI (goal, scope, acceptance checks): `reject --notes` -> back to align, new spec, new approval. A scope change typed into the thread drifts code away from the spec and the verifier fails it.
  - Take over: `hold <id>` before interrupting or working in the thread yourself so tick does not treat the idle thread as a crash; `resume <id>` hands it back.

## Operator CLI surface
- source: docs/design/v0.md section 10
- type: api-contract
- content:
```
code-factory init --target <repo_url> --checkout <path>   # registers <path> as a T3 project (L17), then writes factory.yaml
code-factory add "<title>" [--brief file] [--priority N] [--gate human|auto]
code-factory status [--json] [<id>]
code-factory show <id>                     # spec, last verdict, diffstat, cost, thread link, PR
code-factory approve <id> | reject <id> --notes "..."
code-factory answer <id> --file answers.md
code-factory retry <id> | cancel <id>
code-factory hold <id> | resume <id>
code-factory tick [--dry-run]
code-factory stop | start                  # ESTOP sentinel
code-factory report <id> <stage> --file <path>   # agents only
```
Operator runs these inside the container (`docker exec factory code-factory ...`) or asks an agent in T3 to run them.

## Failure handling and alerts
- source: docs/design/v0.md section 11
- type: nfr
- content:
  - Stage failure / stall / missing report: bounded retry with exponential backoff; exhausted -> `failed` with `last_error`. No infinite retries.
  - Retry the runner's `verify_command` once before blaming the change (flaky).
  - Red base: runner runs `verify_command` on base once per base sha before implement; red -> `blocked` "base is red", no agent spend.
  - Usage-limit text in thread output -> global pause until reset; no attempt consumed.
  - Budget per task / per day -> `failed` / pause.
  - Atomic state writes (temp + rename); state written only after the git/T3/gh operation it records succeeded.
  - Alerts (L11), Telegram, deduped by task+state: awaiting_approval, awaiting_review (with PR link), blocked (with question), failed (with last_error), budget breach, global pause, tick silence.
  - Tick silence: tick writes `last_tick_at`; watchdog alerts if older than 3x the schedule interval. Limit: if the whole container is down nothing inside it can alert (no external heartbeat chosen).

## Security (L10)
- source: docs/design/v0.md section 12
- type: nfr
- content:
  - Agents run only inside the `factory` container, as a non-root user, bypass permissions scoped to that container.
  - Secrets passed explicitly at container start (claude/codex auth, GitHub token scoped to target repo, Telegram bot token); never written to task store, prompts, or logs.
  - GitHub token: fine-grained, contents + pull requests on target repo only; no admin, no merge on protected main.
  - Network: outbound only (model APIs, GitHub, Telegram, package registries).
  - Codex verify stays in its `read-only` sandbox.
  - Host mounts: none except named volumes (`/factory/tasks`, `/factory/repos`, T3 data dir).

## Module layout and import contracts
- source: docs/design/v0.md section 13 (proposed layout)
- type: api-contract
- content:
```
src/code_factory/
├── __init__.py          # CLI entry (main)
├── cli.py               # argument parsing -> calls operations
├── operations.py        # typed operator commands; shared by CLI and a future Telegram bot
├── models.py            # Task, Spec, Verdict, Report, ThreadState, FactoryConfig (typed)
├── lifecycle.py         # pure: transition(task, event) -> task; decide_dispatches(...)
├── task_store.py        # read/write task dirs, atomic writes, journal, lock
├── tick.py              # orchestration: reconcile -> decide -> act
├── reports.py           # validate agent stage reports against stage schemas
├── prompts.py           # string.Template stage rendering
├── debt_feeder.py       # target backlog -> debt tasks
└── clients/
    ├── git.py  t3.py  github.py  telegram.py
infra/factory/           # Dockerfile, compose file, entrypoint, image config
```
Import-linter contracts: `lifecycle` imports only `models`; `clients/*` never import `lifecycle`, `tick`, or each other.

## T3 thread liveness and completion signals (resolved spike O7, O8)
- source: docs/design/v0.md section 15
- type: protocol
- content:
  - `t3 thread start --wait` returns when the first run ends; gsd spawns background subagents and the thread wakes itself again.
  - `thread.settled` stayed false after work finished: not a completion signal. Completion = valid `code-factory report` artifact; liveness = `activeRunId` + `updatedAt` from `t3 thread show --json`; `pendingRequestCount` > 0 = waiting for the operator.
  - `/gsd-quick ...` sent as a T3 thread message runs the gsd skill on the thread's own worktree (`~/.t3/worktrees/<project>/<branch>`).
  - `t3 serve` runs headless in the container; Claude auth via `CLAUDE_CODE_OAUTH_TOKEN`; linked into host T3 with `t3 environment link` (both sides need `linkedEnvironmentsEnabled`; link expires after 30 days). Runbook: docs/guides/factory-container.md.
  - Image needs `python3` on PATH (fixed: `uv python install --default`).
  - `codex exec` waits on stdin: always pass `< /dev/null`.
  - Global user hooks apply under headless claude: isolated settings needed.

## State machine diagram (derived view)
- source: docs/architecture/workflow.md section 2
- type: protocol
- content: Mermaid state diagram derived from v0 section 6; v0 wins on conflict. Documented intentional omissions: running-state retry self-loops; `held` is reachable from any non-terminal state but only the implementing edge is drawn. Differences from v0 (see INGEST-CONFLICTS.md, INFO): blocked is shown returning to `queued` (spec stage) or `implementing` (impl stage) rather than "prior state"; awaiting_review reject shown only to `implementing`; `cancelled` drawn only from `queued`; `failed --> queued` on retry. Other diagrams in the file (components, end-to-end sequence, tick sequence, failure paths, operator day) restate v0 sections 4, 7, 8, 11 and add no separate constraints.
