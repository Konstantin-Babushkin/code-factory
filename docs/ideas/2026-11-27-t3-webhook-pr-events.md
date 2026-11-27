# PR events from a T3 webhook instead of polling

Date: 2026-11-27
Source: "T3 Code broke me" video (threads triggered by webhooks, events held and replayed up to 24h)
Related files:
- t3/workflows/lib/pipeline.ts (`waitForChecks` in the YOLO merge, human gate waits)
- t3/workflows/cf-watch.ts (5 minute tick)
- t3/workflows/lib/ports/ (GitHub port)

## Context
cf learns about PR checks, reviews and merges by asking GitHub through the GitHub port on a timer.
The video shows T3 forwarding webhook events (for example a PR opened) to an environment, with
optional hold-and-replay. ASSUMPTION: unverified that our T3 version exposes this to workflows.

## Why it matters
Faster reaction to review and merge, fewer GitHub API calls. The event can only wake a wait
(signal a channel); the GitHub read stays the source of truth, so a lost event costs latency,
never correctness.

## Next step
Check `t3` CLI/help for webhook support; if present, spike a PR event that signals the human-gate
wait, keeping the timeout poll as the fallback.
