# cf@2 has no USD spend limit per task or per day (L24)

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Date: 2026-11-26
Resolved in: T-0110: Optional USD spend limits per task and per day (off by default) (L55)
Source: v1 runner removal (L52); not ported to cf@2 (L51 "Not ported yet")
Related files (v1, at cacac3dac5adbba4f6778e0a14eb7d65443c8785; read with `git show cacac3dac5adbba4f6778e0a14eb7d65443c8785:<path>`):
- src/code_factory/health.py (`run_cost_usd`, `is_over_task_budget`, `is_over_day_budget`)
- src/code_factory/clients/claude_usage.py (token usage read from `~/.claude/projects`, L25)
- src/code_factory/models.py (`BudgetConfig`, `budget_usd`, prices seeded by init, L50)
- src/code_factory/tick.py:418 (day budget stops dispatch), src/code_factory/watchdog_checks.py:263 (`budget_breach`)
- t3/workflows/cf.ts (pause switch and usage-limit pause only)

## Context
v1 priced each agent run from its token usage and failed a task over `budget_usd.task` or held dispatch over `budget_usd.day`, with a watchdog alert. cf@2 has only the global pause switch (`cf pause`) and the usage-limit pause (L44).

## Why it matters
With subscription OAuth tokens a runaway task hits the usage limit, which cf@2 handles. With API-key billing nothing stops a loop of agent turns from spending money.

## Next step
Revisit when a provider is billed per token or a run burns a usage window. Either port a per-run cap from T3 thread usage into `lib/policy.ts`, or close this per idea 2026-11-10-drop-cost-tracking with a logged decision.
