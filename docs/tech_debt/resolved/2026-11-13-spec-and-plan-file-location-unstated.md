# discuss and plan prompts point the spec file at the wrong directory

Severity: must
Effort: low
Status: resolved
Resolved in: T-0030 commit "fix(prompts): name the worktree path for spec and plan files"
Date: 2026-11-13
Source: gate pitch investigation (T-0020, T-0022 discuss threads)
Related files:
- src/code_factory/prompts/discuss.md:21
- src/code_factory/prompts/plan.md:25
- src/code_factory/operations.py (`checked_source`, "is outside the task worktree")

## Context
Both prompts say to write the file "in the task directory". Agents read that as the
task store dir (`/factory/dogfood-store/T-xxxx/...`), and the report command then
rejects it: path fields must be inside the task worktree. Each agent then picks its
own folder (`.code-factory/T-0020/`, `.cf/`), so spec files land in random places in
the branch.

## Why it matters
Each discuss/plan run spends a report attempt on the rejection. Spec files land in
the PR under different paths for each task.

## Next step
Name one worktree-relative path in both prompts (for example
`.code-factory/<task>/spec.md` and `plan.md`), with a render test that the path is in
the message.
