# `show` reads fixed artifact names

Severity: must
Effort: high
Status: resolved
Resolved in: T-0049, commit "fix(show): list the pinned pipeline's artifacts, questions and answers"
Date: 2026-11-09
Source: Phase 1 planning
Related files:
- src/code_factory/task_store.py (SPEC_FILE, VERDICT_FILE, read_latest_verdict, TaskArtifacts)

## Context
`show` still reads `spec.md` and `runs/*/verdict.json`. These names belong to the
old fixed lifecycle; L18 says no core module may treat an artifact name as
special, because a project can delete or rename the stage that produces it.

Seen again 2026-11-10: 03-REVIEW WR-10: Phase 3 writes `artifacts/spec.json` and `artifacts/verdict.json`, so `show` always prints `spec: none` and `verdict: none`; `read_latest_verdict` also sorts run dirs lexicographically, so `99-x` ranks above `100-x`.

Seen live 2026-11-11 (dogfood trial T-0001, pinned runner e2b5bb5): `show` printed `spec: none` at the discuss gate and prints neither the plan nor a blocked task's questions, so the operator read them with `cat` inside the container. The dogfood guide and the 300-char Telegram alert both rely on `show` as the complete view. The revisit trigger below has fired.

## Why it matters
An overridden pipeline without a `discuss` or `ai_review` stage makes `show`
print an empty spec and verdict, and a renamed artifact is silently ignored.

## Next step
Revisit when Phase 3 stores reported artifacts per stage: `show` then lists the
artifacts of the task's pinned pipeline instead of fixed file names.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
