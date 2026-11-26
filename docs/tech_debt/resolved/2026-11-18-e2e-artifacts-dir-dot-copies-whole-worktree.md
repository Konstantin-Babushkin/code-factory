# e2e_artifacts_dir set to "." would copy the whole worktree including .git

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-18
Source: final whole-branch review of the e2e gate (L48), branch agent/e2e-gate
Related files:
- src/code_factory/models.py:245 (`TargetConfig.e2e_artifacts_dir`)
- src/code_factory/stages/command.py:231

## Context
`RepoPath` accepts `"."`, so `e2e_artifacts_dir: "."` passes config validation. The resolved path is inside the worktree, so the guard lets it through and `copytree` copies the whole worktree, `.git` included, into the run folder.

## Why it matters
A config typo fills the task store with a copy of the repository and its history on every e2e run.

## Next step
Reject `.` and any path that resolves to the worktree root or inside `.git` in a `TargetConfig` validator (not in the shared `RepoPath`); add a config test.
