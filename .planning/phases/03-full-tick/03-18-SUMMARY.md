---
phase: 03-full-tick
plan: 18
subsystem: cost-accounting
tags: [usage, per-provider, cost, L25, gap-closure]
requires:
  - phase: 03-full-tick
    provides: "ClaudeUsageReader zero-token drop (03-17), per-run cost in tick (03-11), verifier provider block (03-12/L24)"
provides:
  - "code_factory.usage: CompositeUsage (reader per provider, default provider), UsageUnknown, run_provider, DefaultReaderMissing"
  - "StageDone, RunFailed, BudgetExceeded accept cost_usd None (unknown run cost leaves task.cost_usd unchanged)"
  - "tick prices each run with the reader of its provider; an unread provider logs 'run cost unknown' and journals cost_usd null"
  - "cli.default_collaborators composes CompositeUsage with ClaudeUsageReader under claudeAgent (also the default provider)"
affects: [03-19, 03-20]
actuals:
  tokens: 5200
  tasks: 2
  commits: 2
key-files:
  created:
    - src/code_factory/usage.py
    - tests/test_usage.py
  modified:
    - src/code_factory/lifecycle.py
    - src/code_factory/tick.py
    - src/code_factory/cli.py
    - pyproject.toml
    - tests/test_lifecycle.py
    - tests/fakes.py
    - tests/factories.py
    - tests/tick_harness.py
    - tests/test_e2e_pipeline.py
    - tests/test_tick_tracer.py
    - tests/test_tick_budget.py
key-decisions:
  - "ports.UsageSource stays the per-provider interface; the composite is a separate frozen dataclass in code_factory.usage, tick depends on it (not on a client)"
  - "Unknown cost is None end to end: event -> journal null; budget arithmetic goes through tick.known_cost (0.0 for None) so the rule lives in one helper"
  - "Day spend sums each distinct reader once (dedupe by object identity)"
  - "D-13 unchanged: an unpriced model with real tokens from a registered reader still refuses the tick"
requirements-completed: []
duration: 40min
completed: 2026-11-10
status: complete
---

# Phase 03 Plan 18: Per-provider usage Summary

Each run's token usage is now read by the reader registered for the run's provider (verifier provider on a verifier stage, t3 provider otherwise, default `claudeAgent` when factory.yaml has no `t3:` block); a provider with no reader is logged and journaled as unknown cost and never refuses the tick.

## Tasks

| Task | Name | Commit | Files |
| ---- | ---- | ------ | ----- |
| 1 | CompositeUsage, run_provider and a nullable event cost | 8173e93 | usage.py, lifecycle.py, pyproject.toml, test_usage.py, test_lifecycle.py |
| 2 | Tick prices each run with its provider's reader; cli composes the readers | 924670a | tick.py, cli.py, fakes.py, factories.py, tick_harness.py, test_e2e_pipeline.py, test_tick_tracer.py, test_tick_budget.py |

## What changed

- `CompositeUsage(readers, default_provider)`: `reader_for`, `usage_for(provider, cwd, since)` returning `list[TokenUsage] | UsageUnknown`, `usage_since` over distinct readers. A default provider without a reader raises `DefaultReaderMissing` at construction.
- `run_provider(stage, config)`: verifier stage -> `config.verifier` provider, any other stage -> `config.t3` provider, `None` when the block is missing.
- lifecycle: `cost_usd: float | None = 0.0` on the three events; `_with_cost` keeps the task cost for None. Three new table rows.
- tick: `Collaborators.usage` is a `CompositeUsage`; `_run_cost` returns `float | None` and logs WARNING `run cost unknown` (task_id, stage, attempt, run_id, reason "no usage reader for provider X"). `known_cost` is the single place that turns None into 0.0 for budget checks and rounded log values. Events receive the raw value, so the terminal journal line carries `cost_usd: null`.
- cli: `CLAUDE_PROVIDER = "claudeAgent"`, composite built in `default_collaborators`.
- pyproject: `code_factory.usage` in the ARCH-02 and core-imports contracts. All 9 contracts kept.
- tests: `fakes.claude_composite` / `CLAUDE_PROVIDER`; `Rig.readers` override. New tests: unread codex verifier (journal null, task cost unchanged, WARNING fields), Claude tokens in a codex cwd not charged and the fake never asked for that cwd, failed unread run recorded, real `ClaudeUsageReader` over a `<synthetic>` zero-usage transcript with no prices runs and costs 0 (03-VERIFICATION gap 2 end to end), default collaborators wiring.

## Assumptions (surface for the operator)

- ASSUMPTION: a factory.yaml without `t3:` runs on the T3 project default model, which the factory cannot name; those runs use the composite default provider (`claudeAgent`) because the container's T3 is Claude-authenticated (v0 O8). Same as today's behavior. Plan 03-20 records it in L25.
- ASSUMPTION: command and rebase stages are priced with the `t3:` provider (their workdir is the task worktree where the task thread's agent spends).
- Consequence (T-03-18-02, accepted): `per_task` and `per_day` budgets cannot cap spend of a provider with no reader; its runs cost "unknown". Plan 03-20 records it.
- Not changed: `implement.md` tells the implementer to run `/gsd-quick --validate` (Claude-only); plan 03-20 files it as debt.

## Deviations from Plan

None - plan executed exactly as written. Journal assertions in the new unread-provider test read the "stage done ok" entry rather than the last entry, because the same tick dispatches the next stage (test setup only).

## Verification

`make verify`: `1596 passed, 5 deselected in 135.11s (0:02:15)`, exit 0 (ruff, format, mypy strict, import-linter 9 kept / 0 broken, marker scan, pytest). Both commits also passed the pre-commit hook running `make verify`.

## Debt / ideas filed

None filed in this plan (03-20 owns the L25 entry and the debt items named above).

## Known Stubs

None.

## Threat Flags

None. T-03-18-01 (WARNING + journal null), T-03-18-03 (own-provider reader only, tested) and T-03-18-04 (contracts) are mitigated as planned.

## Self-Check: PASSED

- 8173e93 and 924670a found in git log.
- `class CompositeUsage`, `class UsageUnknown`, `def run_provider` in `src/code_factory/usage.py`; `CompositeUsage(` in cli.py; `run cost unknown` and `run_provider(` in tick.py; `code_factory.usage` twice in pyproject.toml.
