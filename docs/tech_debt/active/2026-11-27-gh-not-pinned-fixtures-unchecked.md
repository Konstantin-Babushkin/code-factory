# `gh` is not pinned, so its recorded fixtures can drift unnoticed

Severity: nice
Effort: low
Status: active
Date: 2026-11-27
Source: T-0154 (cf-ports task 6, L59; cf-ports finding 6)
Related files:
- infra/factory/Dockerfile
- t3/tests/fixtures/gh/2.106.0/README.md
- t3/workflows/lib/ports/github.ts

## Context
The GitHub port parses `gh` output recorded with `gh` 2.106.0 (`t3/tests/fixtures/gh/2.106.0/`). `gh` comes from apt in `infra/factory/Dockerfile` with no version, unlike `t3`, `claude` and `codex`, so the factory's `gh` can move past the recorded version with an image rebuild and no test notices. The design plan (section 4) wants a test that fixture versions equal the pins.

## Why it matters
A changed `gh` JSON field or error text (`no pull requests found`, `no checks reported`) is read by the adapter as a failure or a misclassification, and the pipeline then pauses at publish-pr or reads wrong checks, found only by a live run.

## Next step
Pin `gh` in the Dockerfile (`GH_VERSION`, installed from the GitHub release or a pinned apt version), add the test that the newest `t3/tests/fixtures/gh/<version>/` directory equals that pin, and re-record on each bump. Needs an image rebuild by the operator.
