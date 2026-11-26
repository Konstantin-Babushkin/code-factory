# Codex verifier deferred; verify stage uses Claude only

Severity: must
Effort: high
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-06
Source: M0 container spike — operator deferred Codex login in the `factory` container
Related files:
- infra/factory/compose.yaml (codex-state volume, unused until login)
- Makefile (`factory.codex-login`)
- docs/design/v0.md §8 (verifier = different provider), §15 O9
- src/code_factory/clients/t3.py:425 (verifier thread --provider/--model)
- src/code_factory/cli.py (default_collaborators: Claude usage reader only)

## Context
The design (§8) makes the verifier a different provider than the implementer
(Claude implements, Codex verifies), based on the 2026-11-06 spike. Codex is
installed in the image but not logged in. Since L24 the verifier runs in its own
thread started by `t3 thread start --provider=<id> --model=<slug>`, so the open
O9 question is whether that command starts a working Codex verifier thread; the
Codex provider id and model slug are unverified.

## Why it matters
Interim verifier is a fresh Claude session on a different model
(e.g. claude-sonnet-5-5 verifying claude-opus-5-5 work). Same vendor, similar
blind spots: practitioners report self-verification bias as a top failure mode.
The runner's own `verify_command` re-run stays the hard gate either way.

## Parked
2026-11-14, T-0038: operator skipped Codex for now; the Claude verifier on a
different model stays. That run found: `codex login status` in the container says
`Not logged in`; `make factory.codex-login` uses `docker compose exec`, so it runs
on the host, not inside the container; only the Claude usage reader is
registered, so a Codex verifier run would log `run cost unknown` and add $0 to
`budget_usd.per_task` (and `prices` has no GPT entry).

## Next step
1. Operator runs `make factory.codex-login` on the host (ChatGPT device auth,
   persisted in the `codex-state` volume).
2. Probe `t3 thread start --provider=<codex id> --model=<slug>` in the container
   and record the working provider id and model.
3. Add a Codex usage reader and a `prices` entry, so verifier cost counts toward
   the task budget.
4. Switch `verifier:` in the store `factory.yaml` to Codex.

Trigger: before the first unattended overnight run (M4).
