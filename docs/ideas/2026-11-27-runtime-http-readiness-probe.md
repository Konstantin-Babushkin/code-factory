# HTTP readiness probe for the runtime check

Date: 2026-11-27
Source: L61 task 3 (cf@7 starts the product before the acceptance agent)
Related files:
- t3/workflows/lib/pipeline.ts
- t3/workflows/lib/policy.ts
- docs/guides/t3-workflows.md

## Context
`runtime.readiness` is `healthcheck` (the Compose healthcheck of the service under test, waited for by
`up --wait`) or `running` (no signal beyond "the container is up"). A repo with no healthcheck that has to
pick `running` gets an agent that finds out by itself whether the product answers.

## Why it matters
A product that is "running" but not yet serving makes the acceptance agent fail for a reason that is not the
task's. An HTTP probe (URL, expected status, timeout) after `up` would give such repos a real readiness
signal without editing their Compose files.

## Next step
Revisit when a repo on `readiness: "running"` sends back rounds because the product was not serving yet.
