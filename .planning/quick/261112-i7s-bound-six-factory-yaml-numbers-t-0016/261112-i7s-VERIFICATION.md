---
status: passed
---
# 261112-i7s verification

- Spec checks 1-6: each bad value gives `invalid config: <field>: Input should be greater than ...`, exit=1.
- Checks 7-8: edge values, null budgets and defaults give `pipeline ok (default)`, exit=0.
- Check 9: the debt file is under resolved/ with `Status: resolved` (count 1).
- Check 10: make verify gives 2321 passed, exit=0.
