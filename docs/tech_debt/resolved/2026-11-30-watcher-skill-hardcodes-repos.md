# The watcher skill names its repos (`code-factory`, `enji-guard-radar`) instead of reading them from config

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: T-0247
Date: 2026-11-30
Source: cf watcher day shift 2026-11-30 (operator stopped radar, added miracare)
Related files:
- .ai_skills/watcher/SKILL.md:53
- .ai_skills/watcher/SKILL.md:68
- .ai_skills/watcher/SKILL.md:78

## Context
The feeder rule (L65) and the read list hard-code `code-factory` and `enji-guard-radar` and their paths. On 2026-11-30 the operator stopped radar
development (its `debt.enabled` is now false) and created a new instance for another project; the skill still tells every watcher to feed radar.

## Why it matters
A watcher that follows the skill files debt PRs for a stopped project, and a watcher in another instance has no rule for its own repo.

## Next step
Make the feeder cover the repos in this instance's `~/.t3/workflows/config/repos/*.json` whose `debt.enabled` is true; drop the named list.
Amend L65 in the decision log.
