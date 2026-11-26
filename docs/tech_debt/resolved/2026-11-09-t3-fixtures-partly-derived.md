# t3 start, send and non-idle show fixtures are derived, not recorded

Severity: must
Effort: high
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-09
Source: plan 02-03 (T3Client find/start/send/show)
Related files:
- tests/fixtures/t3/README.md
- tests/fixtures/t3/thread_start.json
- tests/fixtures/t3/thread_send.json
- tests/fixtures/t3/thread_show_busy.json

## Context
`thread_start.json`, `thread_send.json` and the busy, waiting, failed and
preparing show fixtures are derived from the t3 0.1.7 bundle or hand-edited from
the recorded idle fixture, not produced by a real run. The send JSON shape and
its `delivery` values have never been run against a live server.

## Why it matters
The client parsers could disagree with the real output and every test would
still pass, because the tests only prove the code against the derived shapes.

## Next step
After the first `make smoke` run (plan 02-07) or any `t3 update`, re-record the
files with the commands in tests/fixtures/t3/README.md. The Phase 3 real run
(E2E-02) exercises send.
