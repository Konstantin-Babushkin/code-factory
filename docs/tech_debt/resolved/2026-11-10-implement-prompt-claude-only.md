# implement.md runs /gsd-quick, which only Claude can run

Severity: must
Effort: high
Status: wontfix
Closed: 2026-11-12, merged into 2026-11-10-gsd-quick-needs-target-roadmap (same prompt line)
Date: 2026-11-10
Source: Plan 03-18 and the 03-20 operator fix list item 5 (the operator did not decide; ASSUMPTION: nothing changes in this phase)
Related files:
- src/code_factory/prompts/implement.md:23 (`/gsd-quick --validate`)
- .planning/REQUIREMENTS.md STAGE-02 (names the same command)

## Context
The implement prompt tells the implementer to run `/gsd-quick --validate`, a slash command only a Claude agent can run. STAGE-02 names the same command. L25 reads token usage per provider, but a `t3:` block with another provider would still be told to run it.

## Why it matters
The first non-Claude implementer fails the implement stage on an instruction it cannot follow, and every attempt is spent before anyone sees why.

## Next step
Revisit when the first non-Claude implementer is configured (trigger). Then give the prompt a provider-neutral instruction, or one prompt per provider, and amend STAGE-02.
