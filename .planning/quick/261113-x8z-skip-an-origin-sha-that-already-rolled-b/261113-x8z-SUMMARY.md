---
quick_id: 261113-x8z
task: T-0031
status: complete
commit: 30a7ab6
---

# Summary: skip an origin sha that already rolled back (T-0031)

- `infra/factory/update.sh`: `rollback()` writes the sha to `<git common dir>/factory-update.failed`
  (on write failure it logs an error and the rollback goes on); a run whose origin/main sha matches the
  file logs `skip: <sha> failed before; delete <path> to retry` before draining; a healthy update removes it.
- `tests/test_infra_update.py`: 5 new tests (19 total, all pass).
- Guide "Read its log", L31 amendment, debt item moved to resolved.
- `make verify`: 2603 passed, rc=0. Verifier: passed, 5/5 must-haves.
- Deviation: the debt item's `Resolved in:` names the commit subject (a commit cannot carry its own sha).
