# cf-tg can mirror a wake turn's reply as the answer to an operator message

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: fix(cf-tg): find the answering turn by the sent message in the thread (T-0226)
Date: 2026-11-29
Source: T-0223 (cf-tg, L68), review of the cycle
Related files:
- t3/workflows/lib/chat-cycle.ts (`deliver`: `baselineRunId` is read by `showThread`, then `sendThread` runs)
- t3/workflows/lib/tg.ts (`turnVerdict`: the answering turn is the first run after the baseline)

## Context
The reply to an operator message is the thread's last assistant message once the thread is idle and its `latestRunId` differs from the one seen before the send. If a cf-watcher wake starts
a turn between that `t3 thread show` and the `t3 thread send`, the baseline is the run before the wake: the wake turn ends, the run id differs, and its reply (a shift-pass summary) is
sent to the operator as the answer, while the operator's own message runs as the next turn and its reply is never mirrored.

## Why it matters
A wrong answer in the chat for one message, with the real one dropped. The window is the few hundred milliseconds between two CLI calls, hit only when a 20-minute wake lands in it.

## Next step
Revisit when seen, or when `t3 thread send` can return the run it started (then use that id as the baseline instead of the show before it). Until then a smaller window needs no more than reading the thread again right after the send.
