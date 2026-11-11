# Codex verifier deferred; verify stage uses Claude only

Severity: must
Effort: high
Status: active
Date: 2026-11-06
Source: M0 container spike — operator deferred Codex login in the `factory` container
Related files:
- infra/factory/compose.yaml (codex-state volume, unused until login)
- Makefile (`factory.codex-login`)
- docs/design/v0.md §8 (verifier = different provider), §15 O9

## Context
The design (§8) makes the verifier a different provider than the implementer
(Claude implements, Codex verifies), based on the 2026-11-06 spike. Codex is
installed in the image but not logged in; O9 (Codex reachable via delegate_task
from a task thread) is unverified.

## Why it matters
Interim verifier is a fresh Claude session on a different model
(e.g. claude-sonnet-5-5 verifying claude-opus-5-5 work). Same vendor, similar
blind spots: practitioners report self-verification bias as a top failure mode.
The runner's own `verify_command` re-run stays the hard gate either way.

## Next step
Run `make factory.codex-login` (ChatGPT device auth, persisted in the
`codex-state` volume), then spike O9 and switch `verifier` in `factory.yaml`
to Codex. Trigger: before the first unattended overnight run (M4).
