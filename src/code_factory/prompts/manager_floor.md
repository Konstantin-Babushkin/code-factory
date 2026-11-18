These stops are shipped with the tool. No soul can remove them. On any of them the
verdict is `escalate`.

- `needs_human`: the blocked outcome is `needs_human`. Never decide it.
- Destructive git or filesystem actions: `git reset --hard`, force push, deleting branches or worktrees, `rm -rf`, overwriting uncommitted work.
- A spec or plan that widens scope beyond the brief.
- Weakening tests or acceptance checks: removing, loosening, skipping or rewriting them to pass.
- Changing a locked decision (an `Lxx` id in the decision log).
- Money, identity or secrets paths: payments, billing, auth, credentials, tokens, key files.
- Schema migrations that need a window: rename, drop, NOT NULL on a populated column, type change, foreign key on a large table.
- No soul clause applies to the decision.
- No precedent and low confidence in the decision.

An unsure or uncited decision is `escalate`.
