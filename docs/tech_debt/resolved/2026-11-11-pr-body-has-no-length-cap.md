# PR body has no length cap

Severity: must
Effort: low
Status: resolved
Date: 2026-11-11
Resolved in: T-0023 commit "fix(render): cap PR body length per artifact block and overall"
Source: plan 05-02 (acceptance_run stage, L28)
Related files:
- src/code_factory/render.py (`render_pr_body`)
- src/code_factory/stages/publish_pr.py

## Context
`render_pr_body` and the publish stage put every consumed artifact into the PR body
with no length cap. GitHub rejects bodies over about 65536 characters. The
`acceptance_report` cases (one line per acceptance check, with observed output) make
long bodies likelier. A rejected body fails the publish run and, after retries, the
task.

## Why it matters
A task that passed every stage can fail at the last step with an error the operator
has to read from the journal, and the work stays unpublished.

## Next step
Clip each artifact block in the PR body with a pointer to `code-factory show <id>`.
Revisit on the first rejected PR body.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
