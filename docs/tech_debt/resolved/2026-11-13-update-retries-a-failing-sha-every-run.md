# Host update retries a failing origin sha on every timer run

Severity: must
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: T-0031, commit "fix(infra): skip an origin sha that already rolled back"
Date: 2026-11-13
Source: T-0019 implement (verifier observation); the spec's non-goal "no backoff for a sha that already failed"
Related files:
- infra/factory/update.sh

## Context
When the build or health check at an `origin/main` sha fails, `update.sh` rolls back
and exits non-zero. The next timer run, 5 minutes later (L31 as amended), sees the
same sha and starts again: `code-factory drain`, a wait of up to 60 minutes,
a build, a rollback. The spec chose no backoff when the interval was 30 minutes.

## Why it matters
While main holds a commit that fails to build or tick, the conveyor spends most of
its time draining. It dispatches new work only in the short windows
between runs, until someone fixes main. `runner_stale` alerts after 2 hours, but
nothing slows the cycle.

## Next step
Record the sha that rolled back in a file in the git common dir (next to the lock),
and skip with `skip: <sha> failed before` until `origin/main` moves. This needs the
operator to accept a change to the spec non-goal. Revisit at the first repeated
`rollback:` line in the update log.
