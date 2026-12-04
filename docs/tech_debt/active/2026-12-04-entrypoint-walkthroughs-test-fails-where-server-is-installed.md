# Entrypoint "server not installed" test fails inside the factory container

Severity: must
Effort: low
Status: active
Date: 2026-12-04
Source: cf@10 walkthrough task (L81): `make verify` run inside the container
Related files:
- tests/test_infra_entrypoint_walkthroughs.py:15
- tests/test_infra_entrypoint_deploy.py

## Context
`test_without_the_server_installed_the_start_logs_off` expects the entrypoint to log `off (factory-walkthroughs not installed)`,
but the test's PATH still reaches `/usr/local/bin/factory-walkthroughs`, which the container image installs, so the entrypoint logs
`started on :8765` and the assertion fails. It fails the same on a clean `main` checkout inside the container (checked 2026-12-04).

## Why it matters
`make verify` cannot pass in the factory container, the one place cf agents run it, so the gate is red for every task there
until someone ignores this failure by hand.

## Next step
Make `run_entrypoint` build a PATH without the container's `/usr/local/bin` copy (as the other cases already put a stub first), then rerun `make verify` in the container.
