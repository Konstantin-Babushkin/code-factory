# AGENTS.md and the overview still name cf@2 as the deployed pipeline

Severity: nice
Effort: low
Status: active
Date: 2026-11-27
Source: night debt audit 2026-11-27
Related files:
- AGENTS.md:24
- AGENTS.md:103
- docs/architecture/overview.md:5
- docs/design/t3-workflows.md:1
- t3/workflows/cf.ts:1
- t3/workflows/cf.ts:277
- t3/workflows/cf.ts:280

## Context
cf.ts registers cf@6 and cf@7 (cf.ts:1, 277, 280), and cf@2 to cf@5 have been removed (cf.ts:3). Several docs still
call cf@2 the current pipeline:

- AGENTS.md:24 says "The `factory` Docker container runs only `t3 serve` with cf@2 deployed".
- AGENTS.md:103 says "only cf@2 steps and `cf` ... change it".
- docs/architecture/overview.md:5 says "the pipeline is the T3 workflow cf@2".
- docs/design/t3-workflows.md:1 is titled "(cf@6)" and does not mention cf@7.

The same AGENTS.md already says cf@7 at line 30.

## Why it matters
AGENTS.md loads into every agent session. Its project-invariants section names a workflow version that no longer
exists, and it contradicts its own pipeline section. Agents ground claims on this file.

## Next step
Replace the cf@2 mentions in AGENTS.md:24 and AGENTS.md:103 with version-free wording ("the cf workflow (live
versions in `t3/workflows/cf.ts`)"), so they do not go stale on the next bump. Do the same in the superseded banner
of overview.md:5 and the title of design/t3-workflows.md. Leave the history rows that name old versions on purpose
alone (design/t3-workflows.md:57-58, the guide's per-version sections). Gate: `make verify`.
