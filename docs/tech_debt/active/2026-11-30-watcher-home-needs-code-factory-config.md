# cf-watcher needs `config/repos/code-factory.json` in every instance, even one that never runs code-factory tasks

Severity: must
Effort: high
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: active
Date: 2026-11-30
Source: cf watcher day shift 2026-11-30 (instance `miracare` set up)
Related files:
- t3/workflows/lib/watcher-tick.ts:79
- t3/workflows/lib/policy.ts:938

## Context
The tick finds the watcher's home as the repo config named `code-factory` and fails with "config/repos/code-factory.json has no project" without it;
the start brief tells the thread to `git fetch origin main` and `git show origin/main:.ai_skills/watcher/SKILL.md` in that checkout. A new instance for
another project (`miracare`, 2026-11-30) has neither, and its gh token had no access to code-factory (the repo was made public to work around it).

## Why it matters
Watcher home and cf repo are one config, so an instance must register code-factory as a cf repo (`cf add` and `cf-debt` can then reach it) just to
get a watcher.

## Next step
Decide (operator, Lxx amending L64): the skill ships with the deployed tree (`~/.t3/workflows`) and the watcher thread runs in the instance's own
project, or a separate `watcher.json` `home` field. Then a fake-host test for an instance without code-factory.
