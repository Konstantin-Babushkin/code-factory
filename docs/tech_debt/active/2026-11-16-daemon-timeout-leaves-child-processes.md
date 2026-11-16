# Daemon job timeout leaves forked child processes running

Severity: blocker
Effort: high
Status: active
Date: 2026-11-16
Source: code audit of T-0001 through T-0053, operator requested logging before continuing
Related files:
- src/code_factory/process.py:106
- src/code_factory/daemon.py:42
- src/code_factory/cli.py:788
- tests/test_process.py:430

## Context
`run_attached` uses `subprocess.run(..., timeout=...)`. On timeout Python kills only the direct child. A shell job that forked `sleep 30` left that helper alive after `ProcessTimeoutError`; the audit reproduced it and killed the helper afterward. The daemon and watchdog use this function to time out `tick` and `watchdog`. The existing timeout test runs `exec sleep`, which replaces the direct child and cannot expose the orphan.

## Why it matters
A timed-out tick can leave Git, agent, or other helper work running while the daemon schedules another tick. Side effects can overlap retries, violating the replay-safety guarantee and potentially repeating paid or publishing operations.

## Partial fix
Commit "fix(process): kill the whole process group when a daemon job times out": `run_attached` starts the job in its own session and, on timeout, SIGKILLs the group and reaps it. Covers forked helpers in the job's group (regression test `test_run_attached_timeout_stops_a_forked_helper_before_returning`). Still open: a helper that calls `setsid`/`setpgid` leaves the group and survives; verified with a scratch script. In this codebase `run()` children (git, t3) start with `start_new_session=True` and `spawn_detached` children with `setpgroup=0`, so they are outside the tick's group and are orphaned if the tick is killed. Operator accepted the group-kill scope as the first step (2026-11-16); the blocker stays open.

## Next step
Contain helpers that leave the process group. Options weighed: child-subreaper plus `/proc` descendant sweep (stdlib, works unprivileged on a dev host), cgroup v2 scope per job (airtight, needs a delegated writable cgroup, unverified in the factory container), env-token sweep (weakest). Pick one and log it as a decision (Lxx) before implementing.
