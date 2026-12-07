# code-factory on T3 workflows (cf)

Status: running side by side with the Python runner (L51). Code: `t3/`. Operator guide:
`docs/guides/t3-workflows.md`.

## Why

cf already runs every agent turn as a T3 thread (`clients/t3.py`), so the T3 server is a hard
dependency today. T3 0.1.12 ships a durable workflow engine (Effect workflows, SQLite journal,
replay after restart) with agent steps in worktrees, human questions, PR waits, triggers and a
shared store. That covers the generic half of cf — daemon, tick, lifecycle reducer, task store,
thread adapter, about 6k of cf's 15.5k LOC — leaving cf's policy as one workflow file.

Options considered (2026-11-26):

| Option | For | Against |
|---|---|---|
| Keep the Python runner | proven, 50 logged decisions | keeps ~6k LOC of orchestration T3 now does; polling tick |
| **Port the pipeline to a T3 workflow** (chosen) | durable replay, event-driven waits, T3 UI for runs and questions, one file of policy | TypeScript under T3's replay rules; T3 feature is "Labs"; one server process per DB |
| Drive T3 workflows from Python (Python decides, TS executes steps) | keeps Python policy code | two engines and two state stores for one pipeline |

## Pipeline

```
slot → discuss ⟲ spec gate → plan ⟲ plan gate → implement
  → cycle [rebase → verify (+e2e) ⟲ fix → review ⟲ fix → acceptance ⟲ fix]
  → draft PR → human gate: merge | changes (ask or GitHub "changes requested") | close
onEnd: release slots, remove reviewer/acceptance worktrees; implementer tree only after merge
```

Mapping from the Python runner:

| Python runner | cf@2 |
|---|---|
| daemon + tick + jobguard (2-min poll) | T3 engine, event-driven waits, `every` triggers |
| lifecycle reducer + `task.yaml`/journal | run journal; run states running/waiting/paused/… |
| `clients/t3.py`, adopt/nudge | `agent()` (step-keyed thread ids, 2 correction prompts for typed output) |
| `max_running`, WIP review cap (L37-style) | per-repo slots in the store, released at the human gate; cf@9 also at the spec gate, the plan gate and the failed-step ask, and cf@11 also at the ask of a failed code step, unless `holdSlotWhenBlocked` (L75, L84) |
| human / auto gates (ambiguity ≤ 0.2) | `ask()` / pure check on the spec's `ambiguity` + `questions` |
| verifier must differ from implementer | same rule, checked at start |
| rebase with conflict handoff | `rebase-*` step, conflicts → implementer thread |
| `run_checks` / `run_e2e` (L48) | `verify-*` / `e2e-*` steps run by the pipeline, never trusted to the agent |
| `publish_pr` + PR polling | `publish-pr` step (idempotent) + 2-hourly poll for merged/closed/changes requested |
| usage-limit pause (L44) | `cf/pause` store switch, checked before every agent step; limit-looking failures set it |
| debt feeder | `cf-debt` hourly workflow, one run per item, keyed so it starts once; ranked Severity > Effort > date > path (`debt.prefer: effort` swaps the first two); best-ranked first, one run per free slot up to `debt.maxQueued` fed runs in work (a run at the PR review gate is not counted, L78); an item whose run ended but is still listed is reported as `stalled:` in the result, never restarted (L73) |
| watchdog alerts | `cf-watch` every 5 min: new questions at once, reminders and a morning digest inside `workHours`, stopped / paused runs, a stopped `cf-watcher` tick other than `no open shift` (once per reason per day), usage pause, workflow load failure, low disk, lagging image; Telegram or store log (L51 "Alerts") |
| PR sync (L81) | `cf-pr-sync@1` every 5 min: one `sync` step withdraws the `human-<k>` question of a live cf run whose PR is merged or closed on GitHub (`t3 workflow withdraw`), so the run takes its existing `merged on GitHub` / `PR closed on GitHub` path at once instead of after the gate's 2 h timeout; open or unreadable PRs are left alone, at most `prSyncMaxReads` PR reads a tick |
| Batch merge (L82) | `cf-merge-batch@1`, started by `cf merge-batch`: plan (PRs, files, workflows; refuses before a merge), then per chunk each PR with `[skip ci]` through `gh pr merge --subject --body`, a `gh workflow run` of each workflow whose paths match the chunk's files, a poll of the dispatched runs, the repo's `postMerge.command`. A merge that fails stops it (merged PRs reported NOT deployed); a failed deploy or live test sets the hold, reverts nothing. Body `lib/merge-batch.ts`, pure `lib/merge-batch-plan.ts`. |
| watcher (L63, L64) | `cf-watcher@2` every 20 min: the tick wakes one T3 thread per shift (`t3 thread start` once, under the start lease shared with cf-tg (L69), then `t3 thread send "wake: tick at <iso>"`; id at `cf/watcher/thread/<shift>/<date>`), sends nothing while that thread is in a turn, and never runs an agent step; the agent in the thread plays `.ai_skills/watcher` and the human chats with it there |
| watcher chat (L68) | `cf-tg@1` every minute: one `cycle` step of at most 50 s long-polls the operator's Telegram bot (`getUpdates`), queues messages from `telegramOperatorId` in `chatId` (state `cf/tg/state`), sends them one at a time to the shift's watcher thread as `[telegram] <text>`, repeats `typing` every 4 s, and mirrors the turn's final reply (or a short error line) back as a reply to the message; log at `cf/watcher/log/<shift>/<date>/telegram`; off until `telegramChatTokenFile`, `chatId` and `telegramOperatorId` are set |
| dashboard | T3 app → Workflows |
| `code-factory add/approve/reject` | `t3/bin/cf` (`add`, `ls`, `show`, `answer`, `pause`, `hold`, `unhold`) |
| USD budgets (L24, L25) | cf@3 `budgetUsd: { perTask, perDay }` (L55), both null by default: `<n>/budget?` step before each agent step, `stop-task` stops the run, `pause-day` sets `cf/pause` until local midnight; pure `budgetVerdict`, `spendOf` (`lib/budget.ts`); `lib/spend.ts` reads the transcripts; `cf spend` |
| YOLO mode (L47): no human gates, runner merges on green checks | cf@3 `yolo: true` (L54): gates `auto`, ready → checks wait → merge / fix round / human fallback, `postMerge` live test, revert PR + `cf/hold/<repo>` on failure; pure `checksVerdict` |

## Checked live (2026-11-26, enji-guard-radar)

| Run | What it proved |
|---|---|
| spike, S-0001 → radar PR #63 | implement → pipeline `make verify` → Opus review → draft PR → checks wait, 15 min, no pauses |
| cf@1, T-0101 → radar PR #64, merged | rebase, reviewer in its own worktree, human `changes` round (fix → full cycle → force-with-lease push), `merge` (ready + squash), onEnd removed 3 worktrees + branches |
| cf@2, T-0102 | id from the store, slot, manual pause (run slept, resumed), discuss + plan with auto gates, implement, review, acceptance, draft PR (see guide for result) |
| probes | slot contention (run waits, cancel frees it), cleanup for stopped vs completed, cf-watch alert (logged mode), cf-debt feed pass |

Not exercised yet: a real provider usage limit (ASSUMPTION: its failure reason matches
`/usage limit|rate limit|429|overloaded|quota/`), Telegram delivery, an `e2eCommand`, a GitHub
"changes requested" review, a rebase conflict.

## Plan

1. ~~Core pipeline parity~~ (cf@1). 2. ~~Front of the pipeline~~: discuss/plan gates, e2e,
acceptance, prompts as files. 3. ~~Intake and queue~~: `cf` CLI, store ids, slots.
4. ~~Operations~~: pause switch, cf-watch, cf-debt, PR feedback loop. 5. **Cutover** (below).

## Cutover (operator)

1. Rebuild the image (this change pins `T3_VERSION=0.1.12`; the T3 DB is migrated and 0.1.9
   will not open it). In the container, `workflowsEnabled: true` must be in
   `~/.t3/userdata/settings.json` (Labs; set once, on the volume).
2. `make t3.deploy` in the container; add `config/repos/<repo>.json` from
   `t3/workflows/config.example/repos/example.json`.
3. Drain the Python runner: `touch $CODE_FACTORY_TASKS_DIR/DRAIN`; when nothing is in flight, stop
   the daemon. Remove `factory-daemon`/`factory-dashboard` from the entrypoint in a later change.
4. Telegram from cf-watch needs a token **file** readable by `t3 serve` — this widens L26 D-14
   (token only in the daemon's env). Decide before enabling.

## Not ported

| Python runner feature | Status |
|---|---|
| USD budgets per task/day, cost from `~/.claude` (L24) | ported as cf@3 `budgetUsd`, off by default (L55): `<n>/budget?` step, transcripts priced per cache tier; Claude only |
| GSD version pin, `/gsd-quick --validate` in the implement prompt | not ported; prompts are plain |
| manager agent (L49) | not ported |
| YOLO auto-merge (L47) | ported as cf@3 `yolo: true` (L54) |
| watchdog T3-token / runner-stale checks | moot: cf@2 mints no token and has no daemon (disk and image-lag checks are in cf-watch) |
| base-owned paths (L39), stats/export | not ported |

## Rollback

Delete `~/.t3/workflows/cf.ts` (no new runs start; live runs keep the last loaded version until
the server restarts) and keep using the Python runner. Reverting this change also reverts the T3
pin — do not rebuild with 0.1.9 against the migrated DB; restore the pre-upgrade backup instead.

## The engine port (cf-ports task 3, L59)

The body written in task 3 (cf@6) was cf@4's pipeline (steps, names, order, result types) minus the dead cf@2/cf@3 branches, moved
from `cf.ts` into `lib/pipeline.ts`. The file reads no T3 global and imports nothing at run time:

- **Engine port** (`lib/ports/engine.ts`, types only): `step`, `stepTry`, `agentTry`, `ask`, `wait`,
  `sleep`, `title`, `tags`, `stop`, store entries, `signalAll`, `runs`,
  `promise` (a promise-returning dependency inside a step). `T3.pullRequests` is not on the engine: the real adapter
  hands it as `PullRequestEffects` (`act`, `waitForChecks`) to the GitHub port, its only user. Results are plain values (no `Option`);
  an `Eff<A>` is what a flow `yield*`s, so the body is a generator the engine drives.
- **Real adapter** (`lib/ports/engine-t3.ts`): takes `T3`, `Effect`, `Option`, `Schema` as arguments;
  `cf.ts` is the only file that reads them, builds the adapter and registers `workflow("cf", { version: 8 ...` and version 9 (L72, L75).
- **Dependencies** (`PipelineDeps`): policy and budget modules as arguments (a static import would be
  served stale from the T3 module cache), the clock, prompts, `git`/`github`/`spend` as promise-returning
  typed groups. The git composites are `lib/repo-ops.ts` over the git, shell and GitHub ports; `github` is the
  GitHub port itself (`lib/ports/github.ts`: promise methods for `gh` reads and create, flow methods for the
  `T3.pullRequests` actions; `mergeInOneStep` (L62) and `revert` run in journaled steps named by the pipeline, because
  only a step can catch a refused `act`, and return `conflict` / `failed` as values; ready and close run inside the
  caller's step and a refusal fails it). Later cf-ports tasks replace the remaining groups with ports.
- **cf@8 to cf@11** are the registered versions (L72, L75, L83, L84), one body switched on `version`: the body has the `red-check-<c>-<r>-<i>` step after
  verify (cf-ports task 3b, L60), the one-step merge (L62) and the runtime path (L61). cf@4 to cf@7 were removed once each had no
  unfinished run (`cf ls`); `cf add` and `cf-debt` start cf@11, which is cf@10 with every step that does external I/O run as `stepTry`: a failure ends in a retry/stop ask that gives the run's slot back (L84); cf@10 is cf@9 plus the walkthrough steps (L83); cf@9 adds the slot steps at the spec gate, the plan gate and the failed-step
  ask unless the repo config sets `holdSlotWhenBlocked` (L75); cf@8, cf@9 and cf@10 keep their steps until their runs end. A future version shares the store layout (`cf/slots/*` with the FIFO `cf/slots/<repo>/queue` of L85,
  `cf/hold/*`, `cf/pause`), so slots, hold and pause work across versions.
- **Walkthrough page (cf@10, L83):** before a `human-<k>` ask whose head commit has no page yet (the first ask, and the first after each change round that pushed), steps
  `walkthrough-check-<k>` (PR number, gitignore of `/.pr-walkthroughs/`), `walkthrough-<k>` (an agent, the repo config's `walkthrough` model else the implementer's, writes
  `<repo main>/.pr-walkthroughs/<n>.json` following the `pr-walkthrough` skill) and `walkthrough-render-<k>-<a>` (`render.py --data`; a rejection goes back to the agent once). The ask gets the page
  as the link `Walkthrough` (`http://localhost:$CF_WALKTHROUGH_PORT/<repo>/<n>.html`, else the path). Any failure is one log line `walkthrough: <task> PR #<n>: skipped: <reason>` (step
  `walkthrough-skip-<k>`) and the ask goes out without the link. A YOLO run that merges has no page; a YOLO run that stopped for a person has one.
  The agent's brief carries the run's last verify result (head, result, output tail; L87): the skill counts it as a `pass` proof when it passed at the PR head, so a repo whose CI does not run on PRs still gets a proof.
- **Tests**: scenarios on a fake engine (`t3/tests/fakes/`), a step-name snapshot, one scenario per
  YOLO bug of 2026-11-26. How to write one: `docs/guides/t3-workflows.md`.

