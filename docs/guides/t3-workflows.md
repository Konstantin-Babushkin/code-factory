# cf on T3 workflows — operator guide

Source: `t3/` in this repo; `make t3.deploy` (inside the factory container) installs it into
`~/.t3/workflows/` (persistent volume). The T3 server watches that folder and reloads `cf.ts` on
save; subfolders are ignored by its loader, and it re-evaluates a workflow file only when its bytes
change. `cf.ts` therefore imports `lib/policy.ts` dynamically with the file's mtime in the URL
(bypassing the module cache), and `make t3.deploy` appends a `// lib <hash>` line to the deployed
`cf.ts` so a lib-only change still changes its bytes. A deploy hot-reloads lib too: no restart. Design and status: `docs/design/t3-workflows.md`.

| Path | What |
|---|---|
| `cf.ts` | `cf@2` pipeline, `cf-watch` (alerts), `cf-debt` (debt feeder) |
| `config/repos/<repo>.json` | per-repo settings; copied into each run's payload at `cf add` |
| `config/alerts.json` | Telegram token **file** path + chat id (null = alerts only logged to the store) |
| `prompts/*.md` | stage prompts, `{{var}}` placeholders; pinned per run at start (`prompts` step) |
| `bin/cf` | CLI (below), from `t3/bin/cf.py` |

## Daily use

```sh
export PATH="$HOME/.t3/workflows/bin:$PATH"
cf add enji-guard-radar "Title" --brief brief.md [--set 'specGate="human"'] [--id T-0200]
cf ls [--all]            # live tasks
cf show T-0102           # steps, result
cf answer T-0102 merge | changes "what to fix" | close "why"   # human gate
cf answer T-0102 approve | revise "answers"                     # spec/plan gates
cf answer T-0102 retry | stop                                   # failed agent step
cf pause 60 "reason" | cf unpause | cf status                    # global pause switch, store dump
```

Questions also show in the T3 app → Workflows → Needs you. Every agent step is an ordinary thread.

## Pipeline (cf@2)

slot → discuss (spec: goal, acceptance, ambiguity, questions, e2e) → spec gate → plan (if
`planGate` ≠ none) → plan gate → implement → cycle → draft PR → human gate.

- **Gates:** `human` always asks; `auto` asks only when ambiguity > `autoGateMaxAmbiguity` or the
  agent has questions; after a human answer a clear revision passes.
- **Cycle:** rebase on `origin/<base>` (conflicts → implementer) → `verifyCommand` (clean tree,
  commits ahead, exit 0) → `e2eCommand` if set (no rerun) → review in its own worktree with the
  reviewer model (must differ from implementer) → acceptance agent checks each spec criterion
  (if `acceptance`). Any failure → fix in the implementer thread → next attempt. Limits:
  `maxVerifyFixes` per round, `maxReviewRounds` rounds; past them the run stops.
- **Human gate:** ask every 2 h; between asks the PR is polled: merged → done, closed → stopped,
  a new GitHub "changes requested" review → treated like `changes`. `changes` → fix → full cycle →
  force-with-lease push. `merge` → ready + merge (`mergeMethod`).
- **Slots:** `maxRunning` runs per repo hold a slot while computing; a run at the human gate gives
  it back and counts toward `wipReviewCap` (new tasks wait while the cap is reached). Slots of runs
  that ended are dropped automatically.
- **Pause:** every agent step checks `cf/pause` and sleeps until it expires. A failed agent step
  whose reason looks like a usage/rate limit sets a 60 min pause and retries (ASSUMPTION: the
  reason text contains "usage limit", "rate limit", 429, "overloaded" or "quota"). Any other
  failure asks retry/stop.
- **End:** slots released; reviewer/acceptance worktrees removed; the implementer worktree and
  branch are removed only when the run completed (merged).

## Alerts and debt

- `cf-watch` every 5 min, one `watch` step. Its result lists what it sent, retried or skipped.
  - **New question: at once, at any hour.** Run title, question, choices, an excerpt (≤ 600
    chars) and the PR link. Questions come from `t3 workflow questions --json`, cf runs only; if
    that command fails the pass sends no question alerts and says so. One question is one
    identity: PR-gate re-asks (`human-1`, `human-2`, …) for the same commit are the same
    question; a new commit, a revised spec (`spec-gate-2`) or a re-failed step is a new one.
  - **Reminders** for a question still open, every `reminderEvery`, only inside `workHours` in
    `timezone` (any IANA zone, DST included). The first pass inside working hours after one
    outside sends one digest of every open question, which counts as each one's reminder; other
    due reminders share one message. An answered question is never reminded; its state stays
    until its run ends (a PR-gate timeout briefly closes `human-K` before `human-K+1` opens).
  - **Once each, any hour:** a `cf` run stopped in the last 24 h (with its reason), a paused run
    (`detail`, once per run and detail), the usage pause `cf/pause` turning on or off, a
    workflow file that failed to load, `diskPath` below `diskMinFreeGb` (and again when back
    above), and an image that lags `origin/main` on `t3`, `infra` or `Makefile` for over 2 h
    (once per `origin/main` sha; needs `~/code-factory/t3/REVISION`, else the step result says
    the check was skipped). The step never runs `git fetch`: it compares with the local
    `origin/<base>` ref as it is (cf steps and `cf-debt` fetch it often, and a fetch every 5 min
    could take the ref lock from a cf rebase step), so lag shows up a little late.
  - **Load failures:** T3 0.1.12 has no API for them. T3 logs `A workflow definitions file was not
    loaded` as an event in `~/.t3/userdata/logs/server.trace.ndjson` (rotated into `.1`); the
    step scans those two files.
  - **Delivery.** A send counts when Telegram answers 2xx with `ok: true`; with no token file or
    chat it is only logged, which also counts. Only a counted send is written to the ledger, so a
    refused or failed one is sent again on the next pass. A thrown `fetch` never fails the step.
  - **Config** `config/alerts.json` (missing fields take these defaults): `telegramTokenFile`
    (`/run/secrets/telegram_token`) and `chatId` (the bot must be in that chat), `reminderEvery`
    `"30 minutes"`, `workHours` `"09:00-21:00"` (`"22:00-06:00"` crosses midnight; start
    inclusive, end exclusive), `timezone` `"Asia/Singapore"`, `diskMinFreeGb` `1`, `diskPath`
    `"/factory"`. `questionStaleHours` is gone. The token is read at send time and never
    journaled, logged or returned (L51 "Alerts", amends L26). Set `telegramTokenFile` to null for
    store-only alerts.
  - **Ledger** `t3 workflow store list cf/alerts/`: `q/<identity>` (question state), `run/<id>/…`,
    `pause`, `disk`, `image/<sha>`, `load/…`, `last-pass`. The old flat `cf/alerts/<run>/<status>/<slug>`
    and `cf/seen/*` rows are no longer read or written; delete them by hand
    (`t3 workflow store delete <key>`) when you like.
- `cf-debt` hourly: for repos with `debt.enabled`, starts one `cf` run per `*.md` under `debt.dir`
  at `origin/<base>` while fewer than `debt.maxQueued` fed runs are live. Best-ranked item first,
  like the Python feeder: `Severity:` (blocker, must, nice, missing), then `Effort:` (low, high,
  missing), then `Date:` (older first, missing last), then path. `debt.prefer: "effort"` swaps
  the first two keys (default `"severity"`). Run key `cf/<repo>/debt/<path>/` makes each item
  start at most once.

## Troubleshooting

- `t3 workflow show <run> --json` — failing step and error. Fix the cause, `t3 workflow resume <run>`.
- File did not load: Workflows page shows the error; or grep the server log for `not loaded`.
- Changing `cf.ts` while runs are live: bump `version` and keep the old body in a second file
  (`cf-v2.ts` defining `cf@2`) until `cf ls` shows none of its runs. Never rename, reorder or
  re-type steps of a live version. Prompts are pinned per run, so editing them is always safe.
- Every `WorkflowRuntime.reload` (any change in `~/.t3/workflows`, so every deploy) interrupts all
  in-flight `step`/agent activity and re-runs it from the start. Replay keeps this safe but wastes
  long steps (a verify ran 11 attempts while files were edited). Deploy when no long code step
  (verify/e2e) runs: `t3 workflow list`, status `running`.
- Since L52 the container entrypoint runs `make t3.deploy` from the image's commit on every start.
  After a T3 restart, repeat the deploy from a newer `main` if the image is older.
- T3 upgrade: `~/.local` (where `t3` is installed) is not on the persistent volume; the version is
  pinned in `infra/factory/Dockerfile` (`T3_VERSION`). Back up `~/.t3/userdata/statev2.sqlite`
  first: T3 migrations are one-way.
