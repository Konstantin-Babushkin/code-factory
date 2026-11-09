# Phase 3: Full Tick - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-11-09
**Phase:** 3-Full Tick
**Areas discussed:** Run identity & crash windows, Report & completion flow, Rebase conflict & final gate, Cost/budgets & spikes

---

## Run identity & crash windows

| Question | Options | Selected |
|----------|---------|----------|
| Crash between `send` and saving the lease | Intent first / Send first / Idempotent send key | Intent first (operator asked for "simplest and easy to maintain") |
| Run identity in lifecycle | Lease key / T3 run id | Lease key `<stage>:<attempt>` |
| Backoff wait after a failed run | Back to queued + `not_before` / Stay running without lease | Back to queued |
| How `command` stages run (verify may take 10 min) | Inline in tick / Detached file-based | Detached file-based (after operator noted 10 min verify) |

**Notes:** Operator asked which option is simplest to maintain, and whether inline execution is acceptable for a 10-minute verify; inline was rejected because it holds the tick lock and trips `tick_silent`.

---

## Report & completion flow

| Question | Options | Selected |
|----------|---------|----------|
| What `report` does while tick may run | Artifact only / Apply transition under tick lock | Artifact only |
| Source of blocked-task question text | Base `questions` field + thread fallback / Thread message only / Per-stage field | Base field + thread (asked for plain explanation first) |
| Idle thread, no report | Nudge once then fail / Fail immediately | Nudge once then fail |
| Artifacts in prompts | Fields inline + files by path / Everything inline | Fields inline, files by path |

---

## Rebase conflict & final gate

| Question | Options | Selected |
|----------|---------|----------|
| Rebase conflict | Blocked first / Rebase executor drives the agent / Separate resolve stage | Rebase executor drives the agent (operator overrode the recommendation) |
| Re-verify after rebase | Rebase before verify / Second verify after rebase / Leave as is | Rebase before verify |
| PR changes requested feedback | Pointer to the PR / Fetch review text | Pointer to the PR |
| PR body | Section per artifact / Fields only | Free text: concise what / why / real proof, customizable template (recorded as D-12) |

---

## Cost, budgets & spikes

| Question | Options | Selected |
|----------|---------|----------|
| `cost_usd` source | Research spike then fallback / Agent reports cost / Defer all budgets | Free text: price per 1M tokens from config, editable by user or agent; token source left to the researcher with runs-cap fallback |
| Usage-limit pause | Defer, count as failure / Detect now | Defer, count as failure |
| Red-base check | Defer to idea / Add stage + outcome mapping | Defer to idea |
| gsd unknowns | Defensive prompts + SC7 run / Spike first | Initially defensive prompts + SC7; operator then withdrew the defensive prompts: prompts stay normal and concise, SC7 run is the probe |

---

## Claude's Discretion

`health` module shape and thresholds, backoff formula, module layout under `stages/`, ESTOP and operator command wiring, error classification, SC7 target repo, verifier-session design (L08 conflict to be surfaced by the planner).

## Deferred Ideas

Red-base check, usage-limit detection, cost budgets without a token source, fetching PR review comments, Codex verifier.
