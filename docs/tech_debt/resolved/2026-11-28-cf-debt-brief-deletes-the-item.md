# cf-debt tells a fed task to delete the debt item, not to move it to resolved/

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: fix(t3): cf-debt brief moves a closed item to resolved/ instead of deleting it
Date: 2026-11-28
Source: night debt audit 2 (2026-11-28)
Related files:
- t3/workflows/cf.ts:366
- AGENTS.md (section "Capturing ideas and debt")
- docs/architecture/decision_log.md:1126

## Context
The brief that `debtOnce` gives every fed cf run (cf.ts:366) says: "Remove the file in the same change once it is
resolved." AGENTS.md says the opposite: on a fix, flip `Status: resolved`, add the commit sha and `git mv` the item into
`docs/tech_debt/resolved/` in the same commit (wontfix moves too, L32). The agents follow the brief. `git log
--diff-filter=D -- docs/tech_debt/active` shows #142 and #135 deleted
`2026-11-27-engine-t3-test-claims-flow-catches-failed-effect.md` and `2026-11-27-cf-add-unvalidated-repo-and-unreadable-brief.md`;
neither is in `docs/tech_debt/resolved/`.

## Why it matters
`resolved/` is the history of what was fixed and in which commit (L35: the directories are the index). Every fed
task now erases its item instead, so the record of resolved debt silently stops growing, and duplicate checks against
`resolved/` (as in night audits) miss items that were already fixed.

## Next step
Change the brief text at cf.ts:366 to the AGENTS.md rule (Status: resolved, `Resolved in:` commit, `git mv` into
`docs/tech_debt/resolved/` in the same change). The brief is built inside the `feed` step, so cf-debt@1 needs no version
bump. Optionally restore the two deleted items into `resolved/` from their last commit with `Status: resolved`.
Gate: `make verify`.
