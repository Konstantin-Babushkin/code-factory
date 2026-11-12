# T-0012 spec: pipeline loader rejects forward on_fail/on_reject and on_reject on gate none

## Goal
`check_pipeline` (src/code_factory/pipeline.py, `cross_stage_problems`) today checks
`on_fail`/`on_reject` only for existence. Add two load-time rules (L18: a bad
override is a load error, not a runtime failure):

1. **No forward target.** For `on_fail` and `on_reject`, the target stage's index
   must be <= the current stage's index. Self-target and earlier targets stay valid.
   Message (exact): `{label} names later stage {target}`, e.g.
   `on_fail names later stage human_review`. Only checked when the target exists;
   an unknown target keeps only the existing `names unknown stage` message.
2. **No on_reject on `gate: none`.** A stage with `gate: none` and `on_reject` set
   is a problem. Message (exact): `on_reject {target} is only valid with gate human or auto`
   (same shape as the existing `gate_field ... is only valid with gate auto`).
   `gate: auto` keeps `on_reject`: an auto gate whose value is not clear waits for a
   human, who can reject (lifecycle.py `_stage_done_ok` AUTO branch, `_reject`).
   Rule 2 may live in `local_messages` (single-stage rule) or next to rule 1.

Both rules apply on every path that calls `check_pipeline`: `build_pipeline`
(`lifecycle check`, `resolve_pipeline`, `default_pipeline`) and `parse_pinned`.

Tests: add rows to `RULE_ROWS` in tests/test_pipeline.py with ids exactly
`on_fail names a later stage` and `on_reject on a gate none stage` (each yields one
problem naming its stage). Add a passing case for self/backward targets and an auto
gate with on_reject. The existing row `on_reject names an unknown stage` uses
`ship_stage` with gate none; it now would produce two problems, so give that row's
ship stage `gate=GateMode.HUMAN` (fixture fix, the asserted rule is unchanged).

Debt: in the same commit, set `Status: resolved` + the fix sha on
docs/tech_debt/active/2026-11-09-pipeline-checks-accept-forward-targets.md,
`git mv` it to docs/tech_debt/resolved/, move its row in docs/tech_debt/INDEX.md.

## Non-goals
- No change to runtime routing in lifecycle.py / tick.py.
- No rule against a self-targeting on_reject (it equals the default; harmless).
- No rule on on_fail + gate combinations; no check that the target re-produces
  the consumed artifacts beyond the index rule.
- No migration of already pinned task pipelines (default pipeline has only backward targets).
- No decision-log entry: this enforces L18, adds no new choice.

## Acceptance checks
Probe script: .code-factory/T-0012/probe_targets.py (patches the default pipeline per case, prints each problem, then END).
Run from the repo root.

1. `uv run -q python .code-factory/T-0012/probe_targets.py forward_on_fail | diff - <(printf 'stage run_checks: on_fail names later stage human_review\nEND\n') && echo SAME` -> expected: `SAME`
2. `uv run -q python .code-factory/T-0012/probe_targets.py on_reject_gate_none | diff - <(printf 'stage implement: on_reject discuss is only valid with gate human or auto\nEND\n') && echo SAME` -> expected: `SAME`
3. `uv run -q python .code-factory/T-0012/probe_targets.py valid_targets | diff - <(printf 'END\n') && echo SAME` -> expected: `SAME` (self/backward targets, auto gate with on_reject accepted)
4. `uv run -q python .code-factory/T-0012/probe_targets.py default | diff - <(printf 'END\n') && echo SAME` -> expected: `SAME` (shipped default still loads)
5. `uv run pytest tests/test_pipeline.py -v 2>&1 | grep -cE '\[(on_fail names a later stage|on_reject on a gate none stage)\] PASSED'` -> expected: `2`
6. `grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-09-pipeline-checks-accept-forward-targets.md; test ! -e docs/tech_debt/active/2026-11-09-pipeline-checks-accept-forward-targets.md && echo GONE` -> expected: `1` then `GONE`
7. `make verify` -> expected: exit 0, pytest summary line with `passed` and no `failed`.

## Open questions
None.
