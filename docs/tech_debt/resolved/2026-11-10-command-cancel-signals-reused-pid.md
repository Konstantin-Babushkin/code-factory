# Command cancel can signal a reused pid

Severity: must
Effort: low
Status: resolved
Resolved in: this commit (fix(command): verify the pid before cancel signals it)
Date: 2026-11-10
Source: Phase 3 code review 03-REVIEW.md WR-07, left unfixed by the operator in the gap closure
Related files:
- src/code_factory/stages/command.py:120-125 (`cancel`)
- src/code_factory/process.py:116-123 (`kill_group`)
- docs/tech_debt/active/2026-11-09-detached-spawn-has-no-new-session.md (related)

## Context
`cancel` reads `pid` from the run dir and calls `os.killpg(pid, SIGTERM)` with no check that the process is still the wrapper and no check for `exit_code`, which means the command already finished. Tick calls `cancel` on budget exhaustion and on stall. In the container, pid reuse over days is realistic and the recycled group could be `t3 serve`. A narrower case: `start()` writes `command.started`, spawns, then writes the pid file; a crash in between leaves an uncancellable orphan running in the worktree next to the retry.

## Why it matters
A cancel can kill an unrelated process group, or leave a runaway command that writes into the worktree of the next attempt.

## Next step
Skip the kill when `exit_code` exists. Record the process start time (`/proc/<pid>/stat` field 22) next to the pid and compare it before `killpg`. Write the pid file from inside the wrapper (`echo $$ > pid.tmp && mv`) so no window exists.
