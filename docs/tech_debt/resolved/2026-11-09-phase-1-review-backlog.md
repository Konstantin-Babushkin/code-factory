# Phase 1 code review backlog (WR-03, 07, 08, 11 and info items)

Severity: must
Effort: high
Status: resolved
Resolved in: T-0053, commits "fix(operations): give a title without ascii letters the slug \"task\"" .. "docs(debt): split phase 1 review design items into their own files"
Date: 2026-11-09
Source: phase 1 code review (`.planning/phases/01-lifecycle-rewrite/01-REVIEW.md`); claims are from reading code, not reproduced except where noted in 01-VERIFICATION.md
Related files:
- src/code_factory/lifecycle.py (`_slot_reason`: WR-03; auto gate `gate_value <= max_ambiguity`: WR-11; `_advance`: IN-01)
- src/code_factory/pipeline.py (`hasattr(BaseModel, name)` and `parse_pinned` re-running `check_pipeline`: WR-07)
- src/code_factory/operations.py (title slug error: WR-08)
- src/code_factory/cli.py (`main` does not catch a bare `ValidationError`: IN-06)
- src/code_factory/models.py (`ResumeStatusError`, `StagePresenceError` carry "(L16 D-04)" and "(L22)": IN-07)
- tests/test_architecture.py (`is_status_enum_access`: IN-02)
- src/code_factory/task_store.py (`write_text_atomic` via `mkstemp`: IN-05)

## Context
Resolved in T-0053: WR-03, WR-07 and WR-11 moved to `2026-11-16-wip-cap-blocks-rework.md`, `2026-11-16-pinned-pipeline-revalidation.md` and `2026-11-16-auto-gate-direction.md`; WR-08, IN-01, IN-02, IN-05, IN-06 and IN-07 fixed.

Review findings not covered by their own debt file, re-checked against the code
on 2026-11-12. Still open:

- WR-03: the WIP cap blocks every queued task at the capped stage, including rework
  bounced back by `on_fail` / `on_reject`; L22 says stages already past it continue.
- WR-07: pinned-pipeline load re-runs the full `check_pipeline`, whose field-name rule
  uses `hasattr(BaseModel, name)`, so a pydantic upgrade can make in-flight tasks
  unreadable.
- WR-08: a non-ASCII title ("Исправить баг") fails with "needs at least one letter or digit".
- WR-11: the auto gate applies `<=` to any `gate_field`, so a higher-is-better field is
  silently inverted.
- IN-01: `_advance` keeps a stale `last_error` through to `done`.
- IN-02: `from code_factory.status import Status as S` bypasses the status guard.
- IN-05: atomic writes reset `task.yaml` / `factory.yaml` to mode 0600.
- IN-06: bad `init` / `add` input surfaces as a traceback.
- IN-07: operator-visible error messages carry decision ids.

Closed on 2026-11-12: WR-05 (prompts no longer call a literal `code-factory report
<stage>`; the `report` command exists), WR-06 (reject notes now go to the target
stage's feedback file), IN-04 (duplicate of `2026-11-10-config-numbers-unbounded`),
IN-03 (cosmetic dunder calls in reports.py, won't fix). WR-04, WR-09 and WR-10 are
tracked or resolved in their own files.

## Why it matters
WR-03 stalls rework behind human reviews; WR-07 can make in-flight tasks unreadable
after a dependency upgrade; WR-11 inverts a custom gate. The rest are hygiene.

## Next step
Split WR-03, WR-07 and WR-11 into their own items (each needs a small design choice)
when one is picked up; the info items and WR-08 fit one low-effort hygiene task.
