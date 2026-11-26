# `make smoke` replaces the pinned runner in a running container

Severity: must
Effort: high
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-11
Source: plan 05-01 (pinned runner image, L28)
Related files:
- tests/test_smoke_tick.py (`build_wheel`, `install_build`)
- infra/factory/Dockerfile
- docs/guides/factory-container.md

## Context
`install_build` runs `uv tool install --force` inside the container and replaces the pinned runner until the container is recreated. The daemon's tick children then run the smoke build, and the journal `runner_sha` is `None` for it.

## Why it matters
A dogfood run measured against the pinned runner silently runs a working-tree build after one smoke run; the pin is the whole point of L28.

## Next step
Build a separate smoke image tag at the candidate sha, or install the smoke build in a scratch `UV_TOOL_DIR` and give the smoke's agents that PATH. Revisit before the first unattended overnight run. Until then the operator guide says to restore the pin with `up -d --force-recreate factory` and never smoke during a dogfood run.

<!-- On resolve: set Status: resolved, add `Resolved in: <commit sha>`,
     git mv into resolved/, move the INDEX row to Resolved — same commit as the fix. -->
