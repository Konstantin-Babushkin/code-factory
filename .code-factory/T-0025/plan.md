# T-0025 plan: revoke an old T3 token session found late by its client label

Spec: `.code-factory/T-0025/spec.md`. One module + its tests + debt bookkeeping. One commit.

## Step 1 — store the client label with the token
File: `src/code_factory/clients/t3.py`
- `_StoredToken`: add `client_name: str | None = None` (after `client_id`). This is the only
  line with that exact text (acceptance check 5).
- `_Minted`: add `client_name: str`.
- `_mint`: return `_Minted(..., client_name=name, session_id=self._session_id_of(name))`.
- `_token`: the new `_StoredToken(...)` also gets `client_name=minted.client_name`.
Check: `uv run pytest tests/test_t3_mcp.py -q` still green (existing tests untouched).

## Step 2 — late lookup before revoke
File: `src/code_factory/clients/t3.py`
- In `_token`, replace `self._revoke(stored.session_id)` with
  `self._revoke(self._old_session_id(stored))`.
- New method next to `_session_id_of`:
  ```python
  def _old_session_id(self, stored: _StoredToken) -> str | None:
      if stored.session_id is not None or stored.client_name is None:
          return stored.session_id
      found = self._session_id_of(stored.client_name)
      if found is not None:
          logger.info("t3 token old session found by label", extra={"session_id": found})
      return found
  ```
- `_revoke` unchanged: `None` still logs `t3 token old session not revoked`.
- Order stays: new token saved first, then lookup + revoke; nothing here raises
  (`_session_id_of` already swallows `AgentIDEError`/`ValueError`).

## Step 3 — tests
File: `tests/test_t3_mcp.py`
- `Rig.store_token`: add kwarg `client_name: str | None = None`; write the key into the JSON
  only when not `None` (so the legacy default file stays without the field).
- `make_rig`: add kwarg `extra_sessions: Sequence[tuple[str, str]] = ()` — each
  `(session_id, label)` appended to the session list as a copy of `sessions[1]` with those
  values. Add `from collections.abc import Sequence` if needed.
- New constant `OLD_CLIENT_NAME = "code-factory-old"`.
- New tests (exact names):
  1. `test_an_old_token_without_a_session_id_is_looked_up_by_label_and_revoked` —
     `make_rig(..., extra_sessions=[(OLD_SESSION, OLD_CLIENT_NAME)])`,
     `store_token(expires_in=timedelta(days=1), session_id=None, client_name=OLD_CLIENT_NAME)`,
     `caplog.set_level(logging.INFO)`, `rename_thread` with `serve([*MINT, INIT, RENAME_OK])`.
     Assert `["auth","session","revoke",OLD_SESSION] in rig.cli.calls()`; no record
     `t3 token old session not revoked`; a record `t3 token old session found by label`.
  2. `test_an_old_token_whose_session_is_still_not_found_is_not_revoked_and_warns` — same
     store, no extra sessions. Assert no call containing `"revoke"`; warning record
     `t3 token old session not revoked` present; `rig.stored()["access_token"] == NEW_TOKEN`.
  3. `test_the_minted_client_name_is_stored` — fresh rig, no stored token, rename →
     `rig.stored()["client_name"] == CLIENT_NAME`.
- Existing `test_an_old_token_without_a_session_id_is_not_revoked_and_warns` stays as is
  (legacy file has no `client_name`).
Check: the four `-k` commands from the spec each end with `1 passed`.

## Step 4 — resolve the debt item (same commit)
- Edit `docs/tech_debt/active/2026-11-12-t3-old-token-session-not-revoked.md`:
  `Status: resolved`, add `Resolved in: <sha>` line after `Date:` (sha of the fix commit; amend
  after first commit or fill via a follow-up amend before push — keep one commit).
- `git mv` it to `docs/tech_debt/resolved/`.
- `docs/tech_debt/INDEX.md`: remove the active row (line ~72), add under `## Resolved`:
  `- [must] [An old T3 MCP token session can stay valid after a re-mint](resolved/2026-11-12-t3-old-token-session-not-revoked.md)`.
Check: spec checks 6 and 7.

## Step 5 — gate + commit
- `make verify` → exit 0.
- Commit: `fix(t3): revoke an old token session found late by its client label` with the
  attribution trailer.

## Acceptance check coverage
| Spec check | Step |
|---|---|
| 1–4 pytest -k | 3 |
| 5 grep client_name | 1 |
| 6–7 debt moved / INDEX | 4 |
| 8 make verify | 5 |
