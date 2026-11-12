---
phase: quick-261112-8un
plan: 01
status: complete
commit: f4ddce5
---

# 261112-8un: pipeline target checks (T-0012)

- `check_pipeline` reports `<label> names later stage <t>` for a forward on_fail/on_reject, and
  `on_reject <t> is only valid with gate human or auto` on a gate: none stage.
- RULE_ROWS gained two rows; a parametrized passing test covers self/earlier targets and auto gate.
- Debt item moved to docs/tech_debt/resolved/.
- make verify: 2273 passed, 6 deselected, exit 0. Verification: passed.
