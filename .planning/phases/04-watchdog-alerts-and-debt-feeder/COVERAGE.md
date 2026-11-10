# API Coverage — Phase 4 (watchdog, alerts, debt feeder)

> Full coverage by default. Opt-outs are explicit, reasoned decisions.
> Phase 4 adds no new external service. It reuses three existing clients: the Telegram Bot API (Phase 2 client, now called by `alerts.deliver`), the t3 CLI (one new read call for the watchdog probe) and the git CLI (two new read calls for the debt feeder).

## Telegram Bot API (`clients/telegram.py`)

| capability | decision | reason |
|---|---|---|
| sendMessage (plain text to the configured chat) | INTEGRATE | |
| parse_mode formatting (Markdown or HTML) | OPT-OUT | not needed: plain text avoids escaping agent text such as last_error and questions |
| editMessageText / deleteMessage | OPT-OUT | explicitly out of scope: no recovery or update messages (D-05) |
| sendDocument / sendPhoto / media | OPT-OUT | not needed: alerts are one-screen text, details stay in `code-factory show` (D-05) |
| getUpdates / setWebhook / callback queries | OPT-OUT | explicitly out of scope: two-way bot is TG-01, deferred to v2 |
| getMe (token check) | OPT-OUT | not needed yet: live token check stays in debt 2026-11-06-gh-telegram-live-smoke-deferred and the plan 04-05 operator check |
| multiple chats or channels | OPT-OUT | explicitly out of scope: one destination per store; a new channel is a new Notifier (D-02) |

## t3 CLI (`clients/t3.py`, AgentIDE port)

| capability | decision | reason |
|---|---|---|
| thread list --project (reachability ping) | INTEGRATE | |
| thread show (thread_missing probe, existing call) | INTEGRATE | |
| project add / thread start / thread send (existing calls) | OPT-OUT | not needed by this phase: tick keeps using them unchanged since Phase 2 and 3 |
| a dedicated server status or health command | OPT-OUT | not needed: unverified in t3 0.1.7; thread list is the recorded call (04-02 assumption, smoke test) |
| scheduled tasks | OPT-OUT | explicitly out of scope: rejected as the scheduler, may wake an LLM turn (D-13) |

## git CLI (`clients/git.py`, SourceControl port)

| capability | decision | reason |
|---|---|---|
| ls-tree -r -z --name-only at a ref (list backlog files) | INTEGRATE | |
| show ref:path (read one backlog file) | INTEGRATE | |
| fetch base (existing call) | INTEGRATE | |
| cat-file --batch (read many files in one call) | OPT-OUT | not needed yet: tracked as debt 2026-11-10-feeder-reads-every-item-each-idle-tick |
