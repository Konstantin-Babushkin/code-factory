# T-0012 plan

Spec: .code-factory/T-0012/spec.md. Probe: .code-factory/T-0012/probe_targets.py (already committed, do not edit).
One commit: `fix(pipeline): reject forward on_fail/on_reject and on_reject without a gate`.

## Step 1 — forward-target rule (src/code_factory/pipeline.py)
In `cross_stage_problems`, replace `stage_names = {...}` with
`stage_index = {s.name: i for i, s in enumerate(pipeline.stages)}` (first occurrence
wins is fine: use `setdefault` in a loop or a comprehension over reversed list so a
duplicate name keeps its first index; duplicates are already reported).
Replace the target loop body:
```
if target is None: continue
if target not in stage_index: messages.append(f"{label} names unknown stage {target}")
elif stage_index[target] > index: messages.append(f"{label} names later stage {target}")
```
Extract into `target_messages(label, target, index, stage_index) -> list[str]` if the
loop gets long (one operation per function).
Check: `uv run -q python .code-factory/T-0012/probe_targets.py forward_on_fail`
prints `stage run_checks: on_fail names later stage human_review` then `END`.

## Step 2 — on_reject needs a gate (src/code_factory/pipeline.py)
In `local_messages`, next to the gate_field rules, add:
```
if stage.gate is GateMode.NONE and stage.on_reject is not None:
    messages.append(f"on_reject {stage.on_reject} is only valid with gate human or auto")
```
Check: probe `on_reject_gate_none` prints
`stage implement: on_reject discuss is only valid with gate human or auto` then `END`;
probe `valid_targets` and `default` print only `END`.

## Step 3 — rule table rows (tests/test_pipeline.py)
- Import is already there for `GateMode`.
- Fix the existing row `on_reject names an unknown stage`:
  `two_stages(ship=ship_stage(on_reject="ghost", gate=GateMode.HUMAN))`.
- Add to `RULE_ROWS` (after the on_reject unknown row):
  - `two_stages(think=think_stage(on_fail="ship"))`, stage `"think"`, fragment
    `"later stage ship"`, id `on_fail names a later stage`.
  - `two_stages(ship=ship_stage(on_reject="think"))` (gate none), stage `"ship"`,
    fragment `"only valid with gate human or auto"`, id `on_reject on a gate none stage`.
- Add a passing test `test_self_and_earlier_targets_pass`:
  `two_stages(think=think_stage(on_fail="think"), ship=ship_stage(gate=GateMode.HUMAN, on_reject="think"))`
  and a second pipeline with `ship_stage(gate=GateMode.HUMAN, on_reject="ship")`, plus
  an auto-gate stage with on_reject (`think_stage(gate=GateMode.AUTO, gate_field="score", on_reject="think")`;
  `idea_of(FieldType.FLOAT)` declares `score`) → `check_pipeline(...) == []` each.
  Parametrize over the three pipelines.
- `test_all_problems_of_one_pipeline_are_reported_together` uses `on_fail="ghost"` — unknown
  target, unaffected.
Check: `uv run pytest tests/test_pipeline.py -v 2>&1 | grep -cE '\[(on_fail names a later stage|on_reject on a gate none stage)\] PASSED'` → `2`.

## Step 4 — debt item
- Edit docs/tech_debt/active/2026-11-09-pipeline-checks-accept-forward-targets.md:
  `Status: resolved`, add line `Resolved in: commit "<the commit subject above>"` under
  Status (repo convention: subject, since the sha is not known inside the commit).
- `git mv` it to docs/tech_debt/resolved/.
- docs/tech_debt/INDEX.md: delete line 31 under `## Active`; add
  `- [must] [Pipeline loader accepts forward on_fail and meaningless on_reject](resolved/2026-11-09-pipeline-checks-accept-forward-targets.md)`
  as the first line under `## Resolved`.
Check: acceptance check 6 prints `1` then `GONE`.

## Step 5 — gate
`make verify` → exit 0. If another test builds a checked pipeline with a forward
target or gate-none on_reject, fix that fixture (not the rule) and name it in
review_notes. Known safe: tests/factories.py `make_pipeline` does not run checks;
test_lifecycle_command override uses backward `on_fail: implement`.
Then commit everything (code, tests, debt move) as one commit.

## Coverage of spec checks
1 → step 1; 2,3,4 → step 2; 5 → step 3; 6 → step 4; 7 → step 5.
