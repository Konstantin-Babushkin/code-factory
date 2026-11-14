---
phase: quick-261113-auk
plan: 01
subsystem: alerts
tags: [redaction, telegram, watchdog, security]
requires: []
provides:
  - "code_factory.redaction (REDACTED, redact), pure module"
  - "render_alert(alert, secrets) / deliver(..., *, secrets) redact subject and evidence before collapse and clip"
  - "WatchdogCollaborators.secrets filled from secret_values(environ)"
affects: [alerts, watchdog, cli, process]
key-files:
  created: [src/code_factory/redaction.py]
  modified:
    - src/code_factory/process.py
    - src/code_factory/alerts.py
    - src/code_factory/watchdog.py
    - src/code_factory/cli.py
    - pyproject.toml
    - tests/test_alerts.py
    - tests/test_watchdog.py
    - tests/factories.py
    - docs/tech_debt/INDEX.md
decisions:
  - "alerts imports redact from the new pure redaction module, not from process (keeps ARCH-02 and watchdog-composes-nothing)"
status: complete
commits: 1
plan_head_before: 8011a7d
plan_head_after: 71b12a131fdcc382a113d5323e08252b25b74f27
actuals:
  tokens: 9000
  tasks: 3
  commits: 1
completed: 2026-11-13
---

# Phase quick-261113-auk Plan 01: Redact env secrets from alert text Summary

Alert subject and evidence now have env secret values replaced with `***` before whitespace collapse and the 300-char clip, so no secret or clipped prefix reaches Telegram; the watchdog gets the secret values from cli as data.

## Commit

- 71b12a1 `fix(alerts): redact env secrets from alert text before sending` (single commit, includes `.code-factory/T-0020/`, nothing under `.planning/`)

## RED evidence

- Task 1: 4 new tests in tests/test_alerts.py failed with `TypeError` on the new `secrets` argument (4 failed, 16 passed) before the change.
- Task 2: 2 new tests in tests/test_watchdog.py failed with `AttributeError` (no `secrets` on collaborators / `factories.watchdog_collaborators` rejecting `secrets`) before the change.

## Verification

- `make verify`: `2444 passed, 6 deselected in 355.38s`, exit=0 (baseline 2438 + 6 new tests).
- Acceptance 1: one-liner printed `T-1 ***` / `leak *** end` (ACCEPT1_OK).
- Acceptance 2: `5 passed`. Acceptance 3: lint-imports BROKEN count 0 (14 kept). Acceptance 4: pyproject has `code_factory.redaction`. Acceptance 5 and 6: both 1.

## Deviations from Plan

**1. [Rule 3 - Blocking] Import ordering in process.py**
- ruff (isort) rejected the single-line `from code_factory.redaction import REDACTED as REDACTED, redact as redact`; applied `ruff check --fix`, which split it into two `from ... import ... as ...` lines. Same re-export semantics.

Otherwise the plan was executed as written. The only deleted path in the commit is the intentional `git mv` of the debt item active/ -> resolved/.

## Known Stubs

None.

## Tech debt

None filed. Resolved: docs/tech_debt/resolved/2026-11-11-alert-text-is-unredacted-agent-output.md.

## Threat Flags

None.

## Self-Check: PASSED

Commit 71b12a1 exists on HEAD; redaction.py and the resolved debt file exist; no tracked files left modified.
