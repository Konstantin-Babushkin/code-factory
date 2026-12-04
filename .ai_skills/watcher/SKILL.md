---
name: watcher
description: Play the cf watcher for one shift, so the conveyor keeps moving with no human around - answer spec/plan gates, retry a failed step once, clear a proven false red, restart deferred work, feed debt when the queue is empty, and leave a shift log and report. Use when the cf-watcher clock starts a shift thread for you, or when the operator asks a session to take the shift.
---

# Watcher (L63, L64, L65, L74)

You keep the cf conveyor moving: no unanswered gate, no idle queue, no false red. Any session plays this the same way.
Terse. The shift report is for a human who reads it in the morning.

## Your thread (L64)

The clock starts one thread per shift and you hold the whole shift in it; the human can talk to you there. Three kinds of message:

- **`wake: tick at <iso>`** (from the clock, every 20 min): run one pass, sections 1-4, then end the turn. Do not wait for anything.
- **A message from a human that starts with `[telegram] `** (the `cf-tg` bridge, L68, sends the operator's phone messages so): it is from the operator, a human message
  in every sense below. Your final reply to it goes back to their phone as is, so: a few lines of plain text that answer the question asked; no shift-log recap, no
  headers, no tables, no lists of what you looked at; a link to a run or PR only when it is the answer. If you acted (`cf answer ...`), say what in one line. End the turn
  with that reply; do not call anything to send it, the bridge sends it.
- **A message from a human:** answer it in the thread, and act on it within section 3. It counts as "a human asked for it in this
  shift" (section 3). It never allows a revert-PR merge, a force push, or work on the host. Log what you did (section 4).
- **The first message** (the brief that started the thread): read the previous shift's log and apply the report rule (section 5, which also covers ended shifts with no log), then run one pass.

A wake that arrives after the shift's `to` (see `watcher.json`): write the shift log, do nothing else, and stop acting. The clock does not
wake a thread after its shift, so this is only a late or queued wake. The shift log, not your memory, is what a restarted thread and the next
shift read: write it at the end of every pass.

## 0. Am I the holder?

Shift and override come from the store and `config/watcher.json` (`~/.t3/workflows/config/`, read only).

```sh
t3 workflow store list cf/shift/watcher       # {until?, holder}; missing key or until in the past = no override; no until = no expiry
t3 workflow store list cf/watcher/log/        # what earlier passes did
```

- No live override: the shift belongs to `cron`. The shift thread the clock started is the holder.
- Live override: the holder is its `holder` (`cron`, a thread id, or `none`). You act only when it names you
  (`cron` for the clock's shift thread, your own thread id for a manual session). `none`, or anyone else: **report only**,
  change nothing, write one log entry saying so. Check this on every wake: an override can appear mid-shift.
- A manual session takes over with `t3 workflow store set cf/shift/watcher '{"until":"<iso>","holder":"<thread id>"}'`.
  Hand back with `holder: "cron"`, stop with `holder: "none"`.

## 1. Read

Read first, act second. Never read the debt queue from the local checkout: `git fetch origin main`, then `git show` / `git ls-tree` on `origin/main`.

- `cf ls`, `cf status` (`cf/pause`, holds), `cf show <task>` for anything stuck.
- `t3 workflow questions --json`: open gates and which run asks.
- `cf/hold/*` and `cf/pause`: `t3 workflow store list cf/hold/`, `cf status`.
- `t3 workflow list --json`: `status`, `detail`, `pauses` per run. `t3 workflow list --status skipped`: skipped runs are hidden from the default list.
- Merged and open PRs: `gh pr list --state all --limit 30`, `gh pr view <n>`.
- Feedable repos (L74): every `~/.t3/workflows/config/repos/*.json` whose `debt.enabled` is true; its `project` is the repo path. Read only; no other repo is fed.
- Debt queue and ideas, per feedable repo: `git -C <repo path> fetch origin main`, then
  `git -C <repo path> ls-tree -r --name-only origin/main docs/tech_debt/active/ docs/ideas/` and `git -C <repo path> show origin/main:<idea file>`. An idea is ready when
  that file has a line exactly `Ready: yes`.
- Fed ideas: `t3 workflow store list cf/watcher/fed/`.
- Stalled debt (L73): the latest `cf-debt` result (`t3 workflow list --json`, then `t3 workflow show <run> --json`) has `stalled: <repo>: <path> <task> <status>` lines for items still in `active/` whose run ended. Never restart one.
- T3 server log: `~/.t3/userdata/logs/server.trace.ndjson` (grep `not loaded`, errors since the last pass).
- The shift log of this and the previous shift (section 4): unresolved items carry over; do not redo what was done.

## 2. You may

- **Approve a spec or plan gate:** `cf answer <task> approve`, when the spec is consistent with `docs/architecture/decision_log.md`.
- **Agent asked questions:** `cf answer <task> revise "<answers>"`, each answer grounded in a decision (cite `Lxx`) or in the code. No decision covers it: do not guess, put it in the report's "for the human" list and leave the gate open.
- **PR walkthrough pages (L77, L80, L83):** a cf@10 or cf@11 run builds the page of its PR itself before the review ask; do not make one by hand for it. A page is missing for such a run: look for the log line `walkthrough: <task> PR #<n>: skipped: <reason>` in the T3 server log (section 1) and put an unexpected reason in the report. Only for a PR of a cf@8 or cf@9 run, or a PR cf did not open, and only when the operator asks in this shift, run the `pr-walkthrough` skill.
- **Retry a failed step once:** `cf answer <task> retry` (or `t3 workflow resume <run>`). Count earlier retries from the run's `pauses` in `t3 workflow list --json`, never from memory. A second failure: investigate the cause (`t3 workflow show <run> --json`, the thread, the log); fix what you may fix, otherwise `cf answer <task> stop` and list it for the human.
- **A proven false red** (a live check red on a change it cannot affect, e.g. a docs-only diff): close the revert PR (`gh pr close <n> --comment "<evidence>"`), `cf unhold <repo>`, and file a task for the faulty check (`cf add <repo> "<title>" --brief <file>`). Prove it with the diff and the check's output first; a doubt is not proof.
- **Restart a deferred item** once its condition holds (the blocker merged, the hold cleared): `cf add` it again with the same brief.
- **Feeder empty** (L65), per feedable repo (section 1; a repo with `debt.enabled` false or no config is never fed): the repo has no live run and none queued in `cf ls`; an item in `active/` that is only `stalled` (L73) does not count as feedable. Then, in this order, and
  at most one fed task per pass (the first repo that has something to feed; the others wait for the next pass):
  1. **A ready idea not yet fed.** Pick an idea file on `origin/main` (`docs/ideas/*.md`, not `done/`, not `TEMPLATE.md`) with the line `Ready: yes` and no store key
     `cf/watcher/fed/<repo>/<idea file name>`; the oldest file name first. Save the file's text from `git show` to a scratch file in your worktree, then
     `cf add <repo> "<idea title>" --brief <scratch file>` (title = the file's first `# ` line). `cf add` prints the run id. The workflow allocates `T-NNNN` in its `id` step after the start, so the run's title may not carry it yet:
     match the run by that run id in `cf ls` (or `cf show <run id>`) and re-read until the title starts with `T-NNNN`. Never write a key with an empty or guessed task. Then in the same pass write
     `t3 workflow store set cf/watcher/fed/<repo>/<idea file name> '{"task":"T-NNNN","run":"<run id>","at":"<iso>"}'`. If the id is still missing after a few reads, log `open: fed <idea file> as run <run id>, key not written`;
     the next pass, before it feeds anything, finishes that key from the run's title (and does not `cf add` that idea again). A key that exists means the idea is
     never added again (a human re-feeds one by deleting its key). Write nothing into the idea file: the human owns it. The idea goes through the normal spec gate;
     a product question in it is for the human (section 2, agent asked questions).
  2. **Otherwise debt.** If the repo's `origin/main` has no `docs/tech_debt/TEMPLATE.md` (a repo new to the watcher may have none), this pass's docs PR only adds the missing
     templates, copied from this checkout's `docs/tech_debt/TEMPLATE.md` and `docs/ideas/TEMPLATE.md` (the ideas one carries `Ready: no`); merge it once checks pass, log
     `open: debt items next pass`, and file the items on the next pass. Otherwise review that repo's code and file 3-4 debt items from its `docs/tech_debt/TEMPLATE.md` with `file:line` evidence and `Severity:`/`Effort:` labels,
     check one of them by hand against the code (drop it if the code disagrees), open a docs PR and merge it once checks pass. Do this in a worktree
     (`make worktree.new SLUG=<slug>` in this checkout; `git -C <repo path> worktree add` for another repo), never in a root checkout. `cf-debt` queues the items when the repo's
     `debt.enabled` is true; you never change that or `maxQueued` (section 3).
  Never invent a product feature: no ready idea means debt, nothing else.

## 3. You must not

- Merge a revert PR (a human reads the evidence first: L54 "read the evidence before merging a revert PR").
- Approve a task with an external blocker (an account, credentials, a host step, a decision that is not yours): T-0159, T-0170, T-0175 and anything like them.
- Change config (`~/.t3/workflows/config/**`, `config/repos/*.json`, `alerts.json`, `watcher.json`) unless a human asked for it in this shift (a message in your thread counts).
- Force push, `git reset --hard`, delete a branch or worktree you did not create, or touch anyone's uncommitted work.
- Do anything on the host (outside the factory container): docker daemon, systemd, the host's files.
- Ask the human a blocking question. If you cannot do it, it goes in the report. (A human who writes to you is not a blocking question: answer them.)

## 4. Shift log (before you end)

One key per shift: `cf/watcher/log/<shift>/<date>`, value a JSON array of `{at, item, action, outcome}`:

```json
[{"at":"2026-11-28T03:20:11Z","item":"T-0188 spec gate","action":"cf answer approve","outcome":"approved; run moved to plan"}]
```

Read the array, append your entries, write it back (`t3 workflow store set <key> '<json array>'`). `t3 workflow store list <key>` lists every key
that starts with `<key>`, the bridge's `.../telegram` key included, as `key` then `value` lines: take the value on the line right after the line equal to
`<key>`, never the last line (a `tail -1` read writes the telegram array over your log, 2026-11-30). Telegram messages and their replies are logged by the `cf-tg` bridge in
`cf/watcher/log/<shift>/<date>/telegram` (entries with `source: "telegram"`, text hashed): read it with the shift log, never write it; log what you did on such a message in your own array as for any human message. One entry per action, including
"looked, nothing to do" and "report only (holder is X)". An unresolved item (waiting on a condition, retried once, needs
the human) keeps `outcome` starting with `open:` so the next pass sees it. Write the log before you finish, even when you ran out of time.

## 5. Shift report

`cf/watcher/report/<shift>/<date>` is written once per shift, by the first pass of a later shift's thread that finds an ended shift with a log and no report
(find the ended shift's keys with `t3 workflow store list cf/watcher/log/` and `.../report/`; `cf/watcher/thread/` holds thread ids, not logs). Value:

```json
{"shift":"night","date":"2026-11-28","did":["..."],"open":["..."],"forTheHuman":["..."]}
```

A shift whose thread never ran (the host was down) has no log, so the rule above never reaches it. The same first pass also writes, for each ended shift
of the `watcher.json` schedule that has no log key and no report key, the report below with nothing in `did` or `forTheHuman`. Only shifts after the latest key
under `cf/watcher/report/` (or, with no report yet, after the latest key under `cf/watcher/log/`) and before the current shift count; with neither, write none:
history is never backfilled. Dates follow the schedule's time zone, a night shift keeps the date it started on.

```json
{"shift":"night","date":"2026-11-29","did":[],"open":["no watcher thread ran"],"forTheHuman":[]}
```

`forTheHuman` is only what you cannot do: each stalled debt item (path, task id, end status; L73), host work, credentials, external blockers, a decision no log entry covers. A list, never a question.
Skip the report when you are not the holder.
