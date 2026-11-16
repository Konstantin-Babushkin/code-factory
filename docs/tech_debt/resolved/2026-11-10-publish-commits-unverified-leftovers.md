# Publish commits unverified leftovers and steers spec and plan files into the PR

Severity: must
Effort: high
Status: resolved
Resolved in: T-0041 commit "fix(publish): push only the verified head and git-exclude .code-factory scratch"
Date: 2026-11-10
Source: Phase 3 code review 03-REVIEW.md WR-06, left unfixed by the operator in the gap closure
Related files:
- src/code_factory/clients/git.py:118-132 (`commit_leftovers`, `git add -A`)
- src/code_factory/stages/publish_pr.py:36
- src/code_factory/prompts/discuss.md:23-24
- src/code_factory/prompts/plan.md:25-26

## Context
`commit_leftovers` runs `git add -A` and the publish stage pushes the result. It runs after `run_checks` and `ai_review`, so the PR can hold a commit nobody verified, including untracked `.env` files, caches and logs. The discuss and plan prompts tell the agent to write the spec and plan "in the task directory", which the agent cannot see; report validation rejects paths outside the worktree, so the agent writes `spec.md` or `plan.md` inside the worktree and the leftovers commit puts them in the target repo's PR.

## Why it matters
Unverified content and agent scratch files reach a human reviewer's PR, and a secret file could be pushed.

## Next step
Fail or warn at publish when leftovers exist, or commit them before `run_checks`. Name a scratch dir in the prompts (a file under `.cf/` in the worktree) and exclude it through the worktree's `info/exclude`. When the SC7 smoke runs, check its PR for `spec.md` and `plan.md`.

Seen again 2026-11-10 (SC7 smoke): a leftovers commit (705b14c) put `.planning/T-0001/SPEC.md` and `PLAN.md` on the task branch, and the first ai_review failed on it. The retry converged only because the implementer reset the branch and deleted the worktree's `.planning/` itself. The PR that was finally opened held only `HELLO.md`.

Seen again 2026-11-10 (SC7 smoke run 2, target seeded with .planning/): the leftovers commit 40b1e30 swept `.code-factory/T-0001/{spec,plan}.md` and `.planning/quick/261110-5vq-*/{PLAN,SUMMARY,VERIFICATION}.md` onto the task branch; the first ai_review failed and the implementer again reset the branch and deleted the files by hand. 2 of 2 smoke runs hit it, so every task pays an extra implement and ai_review cycle and relies on the agent rewriting git history.
