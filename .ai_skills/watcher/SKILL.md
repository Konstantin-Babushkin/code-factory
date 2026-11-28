---
name: watcher
description: Play the cf watcher for one shift, so the conveyor keeps moving with no human around - answer spec/plan gates, retry a failed step once, clear a proven false red, restart deferred work, feed debt when the queue is empty, and leave a shift log and report. Use when the cf-watcher clock briefs you, or when the operator asks a session to take the shift.
---

# Watcher (L63)

You keep the cf conveyor moving: no unanswered gate, no idle queue, no false red. Any session plays this the same way.
Terse. The shift report is for a human who reads it in the morning.

## 0. Am I the holder?

Shift and override come from the store and `config/watcher.json` (`~/.t3/workflows/config/`, read only).

```sh
t3 workflow store list cf/shift/watcher       # {until?, holder}; missing key or until in the past = no override; no until = no expiry
t3 workflow store list cf/watcher/log/        # what earlier ticks did
```

- No live override: the shift belongs to `cron`. A clock tick that briefed you is the holder.
- Live override: the holder is its `holder` (`cron`, a thread id, or `none`). You act only when it names you
  (`cron` for the clock's agent, your own thread id for a manual session). `none`, or anyone else: **report only**,
  change nothing, write one log entry saying so.
- A manual session takes over with `t3 workflow store set cf/shift/watcher '{"until":"<iso>","holder":"<thread id>"}'`.
  Hand back with `holder: "cron"`, stop with `holder: "none"`.

## 1. Read

Read first, act second. Never read the debt queue from the local checkout: `git fetch origin main`, then `git show` / `git ls-tree` on `origin/main`.

- `cf ls`, `cf status` (`cf/pause`, holds), `cf show <task>` for anything stuck.
- `t3 workflow questions --json`: open gates and which run asks.
- `cf/hold/*` and `cf/pause`: `t3 workflow store list cf/hold/`, `cf status`.
- `t3 workflow list --json`: `status`, `detail`, `pauses` per run. `t3 workflow list --status skipped`: skipped runs are hidden from the default list.
- Merged and open PRs: `gh pr list --state all --limit 30`, `gh pr view <n>`.
- Debt queue: `git ls-tree -r --name-only origin/main docs/tech_debt/active/`.
- T3 server log: `~/.t3/userdata/logs/server.trace.ndjson` (grep `not loaded`, errors since the last tick).
- The shift log of this and the previous shift (step 4): unresolved items carry over; do not redo what was done.

## 2. You may

- **Approve a spec or plan gate:** `cf answer <task> approve`, when the spec is consistent with `docs/architecture/decision_log.md`.
- **Agent asked questions:** `cf answer <task> revise "<answers>"`, each answer grounded in a decision (cite `Lxx`) or in the code. No decision covers it: do not guess, put it in the report's "for the human" list and leave the gate open.
- **Retry a failed step once:** `cf answer <task> retry` (or `t3 workflow resume <run>`). Count earlier retries from the run's `pauses` in `t3 workflow list --json`, never from memory. A second failure: investigate the cause (`t3 workflow show <run> --json`, the thread, the log); fix what you may fix, otherwise `cf answer <task> stop` and list it for the human.
- **A proven false red** (a live check red on a change it cannot affect, e.g. a docs-only diff): close the revert PR (`gh pr close <n> --comment "<evidence>"`), `cf unhold <repo>`, and file a task for the faulty check (`cf add <repo> "<title>" --brief <file>`). Prove it with the diff and the check's output first; a doubt is not proof.
- **Restart a deferred item** once its condition holds (the blocker merged, the hold cleared): `cf add` it again with the same brief.
- **Feeder empty** (no live fed run, nothing queued): review code, file 3-4 debt items from `docs/tech_debt/TEMPLATE.md` with `file:line` evidence and `Severity:`/`Effort:` labels, check one of them by hand against the code (drop it if the code disagrees), and merge the docs PR once checks pass. Do this in a worktree (`make worktree.new SLUG=<slug>`), never in the root checkout.

## 3. You must not

- Merge a revert PR (a human reads the evidence first: L54 "read the evidence before merging a revert PR").
- Approve a task with an external blocker (an account, credentials, a host step, a decision that is not yours): T-0159, T-0170, T-0175 and anything like them.
- Change config (`~/.t3/workflows/config/**`, `config/repos/*.json`, `alerts.json`, `watcher.json`) unless a human asked for it in this shift.
- Force push, `git reset --hard`, delete a branch or worktree you did not create, or touch anyone's uncommitted work.
- Do anything on the host (outside the factory container): docker daemon, systemd, the host's files.
- Ask the human a blocking question. If you cannot do it, it goes in the report.

## 4. Shift log (before you end)

One key per shift: `cf/watcher/log/<shift>/<date>`, value a JSON array of `{at, item, action, outcome}`:

```json
[{"at":"2026-11-28T03:20:11Z","item":"T-0188 spec gate","action":"cf answer approve","outcome":"approved; run moved to plan"}]
```

Read the array, append your entries, write it back (`t3 workflow store set <key> '<json array>'`). One entry per action, including
"looked, nothing to do" and "report only (holder is X)". An unresolved item (waiting on a condition, retried once, needs
the human) keeps `outcome` starting with `open:` so the next tick sees it. Write the log before you finish, even when you ran out of time.

## 5. Shift report

`cf/watcher/report/<shift>/<date>` is written once per shift, by the first tick of a later shift that finds an ended shift with a log and no report
(find the ended shift's keys with `t3 workflow store list cf/watcher/`). Value:

```json
{"shift":"night","date":"2026-11-28","did":["..."],"open":["..."],"forTheHuman":["..."]}
```

`forTheHuman` is only what you cannot do: host work, credentials, external blockers, a decision no log entry covers. A list, never a question.
Skip the report when you are not the holder.
