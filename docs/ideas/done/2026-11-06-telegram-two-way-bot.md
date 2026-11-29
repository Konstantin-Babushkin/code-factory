# Telegram free-text chat with the watcher

Date: 2026-11-06 (reshaped 2026-11-29)
Ready: yes
<!-- Ready: only the human sets `yes` (L65): the watcher then turns the idea into one task when the repo's queue is empty and never edits this file. -->
Source: operator, design discussion on operator intervention (L11); reshaped 2026-11-29: no buttons, free text only
Related files:
- t3/workflows/cf-watcher.ts, t3/workflows/lib/watcher-thread.ts, t3/workflows/lib/policy.ts
- t3/workflows/cf-watch.ts, t3/workflows/lib/watch.ts (`telegramTokenFile`, `chatId`, notify)
- .ai_skills/watcher/SKILL.md

## Context
Telegram is one-way today: cf-watch sends alerts, the operator acts through the CLI or T3.
The operator wants to answer from the phone in plain words and have the watcher agent act
on it, the same way chatting in the shift thread works now.

## Why it matters
The gates and blocked questions are where tasks wait longest. A reply from the phone
closes that loop without a desk.

## Shape (operator decisions)
- Free text only. No inline buttons, no command syntax. The agent interprets the text and
  acts within the watcher skill's limits (section 3), via `cf answer` etc.; task state keeps
  one writer.
- Runtime (operator decision 2026-11-29, option A): a `cf-tg` T3 workflow on `every("1 minute")`;
  each tick does one `getUpdates` with `timeout=50`, so the poll is near-continuous with no
  daemon. ASSUMPTION to verify first against T3: a workflow step may block ~50s and ticks
  don't overlap. If T3 can't, stop and report; the fallback (a separate long-poll process)
  needs operator approval.
- Inbound: long polling `getUpdates` (no inbound port). Accept
  only messages whose `chat.id` is the configured `chatId` and whose `from.id` is the
  operator's user id; others are dropped and logged. Dedicated bot token (one `getUpdates`
  consumer per token), token file mode 0600. The update
  offset is persisted, so a restart neither replays nor loses a message.
- Target: the current shift thread (`cf/watcher/thread/<shift>/<date>`). No open shift →
  start or wake the day's watcher thread anyway; an operator message always reaches an agent.
  A busy thread: queue the message and deliver it after the turn ends, in order.
- Receipt feedback: right after accepting a message, send `sendChatAction("typing")` and
  repeat it about every 4s (Telegram drops it after ~5s) until the reply is sent, so the
  operator sees the message landed while the agent works or the message waits behind a
  busy turn.
- Outbound: the bridge mirrors the agent's final reply to that message back to the chat,
  replying to the operator's message. A failed or timed-out turn sends a short error line
  instead, so every message gets exactly one answer. Delivery does not depend on the agent
  remembering a send step.
- Reply style: the message is marked as coming from Telegram, and the watcher skill gets a
  rule that the reply to a Telegram message is concise and answers the question asked:
  a few lines, plain text, no shift-log recap, no headers or tables. Links to the
  run/PR only when they're the answer.
- Log every inbound message and reply (ids, thread, outcome; text hashed, not raw) to the
  watcher shift log with source `telegram`.

## Next step
Set `Ready: yes` to have it turned into a cf task.

## Done
2026-11-29: built as `cf-tg` (L68, T-0223). The runtime assumption held in part: a step may block, but ticks overlap when a step outlasts the interval, so a cycle is capped at 50 s.
