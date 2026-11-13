# Detached command run is a process-group leader, not a session leader

Severity: nice
Effort: high
Status: wontfix
Closed: 2026-11-12, no effect inside the factory container (no controlling terminal); the interpreter limit is outside our control
Date: 2026-11-09
Source: plan 03-04 (command stage executor)
Related files:
- src/code_factory/process.py (`spawn_detached`)

## Context
The plan asked for `os.posix_spawnp(..., setsid=True)`. The bundled Python 3.14.7 build raises `NotImplementedError: setsid unavailable on this platform`, so `spawn_detached` uses `setpgroup=0`. The child leads its own process group (enough for `kill_group` and for Ctrl-C isolation) but stays in the tick's session.

## Why it matters
If a tick ever runs from a terminal session that is hung up, the verify run is not shielded by a new session. Inside the factory container there is no controlling terminal, so no effect today.

## Next step
Revisit when the interpreter build supports `setsid` in `posix_spawn`, or if a verify run is killed by a terminal hangup.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
