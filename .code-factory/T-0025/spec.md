# T-0025 spec: revoke the old T3 MCP token session even when its id was not captured at mint

## Goal
When `T3Client._token` re-mints and the stored token has `session_id: null`, look the old
session up again by its client label right before the revoke and revoke it. Keep the
`t3 token old session not revoked` warning only when the id is still unknown.

## Design (src/code_factory/clients/t3.py)
1. `_StoredToken` gains `client_name: str | None = None` (the unique label from `self._client_name()`
   used at mint). Old token files without the field still load (default `None`; model already
   has `extra="ignore"`).
2. `_Minted` gains `client_name: str`; `_mint` fills it with `name`; `_token` saves it into the
   new `_StoredToken`.
3. Re-mint path in `_token` (after the new token is saved, as today): old session id =
   `stored.session_id`; if that is `None` and `stored.client_name` is not `None`, call
   `self._session_id_of(stored.client_name)` once. Pass the result to `_revoke`.
   - Found -> revoke as today (`t3 token old session revoked` info log), plus one info log
     `t3 token old session found by label` on this late-lookup branch.
   - Not found / list fails -> `_session_id_of` already warns; `_revoke(None)` keeps the
     `t3 token old session not revoked` warning. Never raises; the new token stays saved.
   - Legacy file (no `client_name`) -> no lookup, warning as today.
4. Nothing else changes: mint order, revoke failure handling, backoff, file mode.

Replay safety: the lookup is read-only (`auth session list`); a crash before revoke leaves
the old session alive exactly as today, no task state touched.

## Tests (tests/test_t3_mcp.py), exact names
- `test_an_old_token_without_a_session_id_is_looked_up_by_label_and_revoked`: stored token has
  `session_id: null`, `client_name: "code-factory-old"`; `auth session list` returns an entry
  with label `code-factory-old` and sessionId `session-old` (plus the new one); token inside
  the re-mint window; `rename_thread` -> CLI calls include
  `["auth","session","revoke","session-old"]`; no `t3 token old session not revoked` record.
- `test_an_old_token_whose_session_is_still_not_found_is_not_revoked_and_warns`: same but no
  list entry has label `code-factory-old` -> no revoke call; warning record
  `t3 token old session not revoked` present; stored `access_token` is the new token.
- `test_the_minted_client_name_is_stored`: fresh mint -> `stored()["client_name"] == CLIENT_NAME`.
- Existing `test_an_old_token_without_a_session_id_is_not_revoked_and_warns` (legacy file, no
  `client_name`) keeps passing unchanged in meaning.
The rig (`make_rig` / `store_token`) may be extended (e.g. extra session entries,
`client_name` kwarg) as needed.

## Debt bookkeeping
Same commit as the fix: set `Status: resolved`, add `Resolved in: <sha>`, `git mv`
`docs/tech_debt/active/2026-11-12-t3-old-token-session-not-revoked.md` into
`docs/tech_debt/resolved/`, move its row in `docs/tech_debt/INDEX.md` to Resolved.

## Non-goals
- Retrying the lookup on every tick that uses the token, or at mint time.
- Telegram alert for an unrevoked session.
- Looking sessions up by OAuth `client_id`, or sweeping/revoking other stale sessions.
- Changing `_revoke` failure handling or mint/backoff behavior.

## Acceptance checks
1. `uv run pytest tests/test_t3_mcp.py -q -k test_an_old_token_without_a_session_id_is_looked_up_by_label_and_revoked | tail -1 | grep -cE '^1 passed'` -> expected: `1`
2. `uv run pytest tests/test_t3_mcp.py -q -k test_an_old_token_whose_session_is_still_not_found_is_not_revoked_and_warns | tail -1 | grep -cE '^1 passed'` -> expected: `1`
3. `uv run pytest tests/test_t3_mcp.py -q -k test_the_minted_client_name_is_stored | tail -1 | grep -cE '^1 passed'` -> expected: `1`
4. `uv run pytest tests/test_t3_mcp.py -q -k test_an_old_token_without_a_session_id_is_not_revoked_and_warns | tail -1 | grep -cE '^1 passed'` -> expected: `1`
5. `grep -c 'client_name: str | None = None' src/code_factory/clients/t3.py` -> expected: `1`
6. `test -e docs/tech_debt/active/2026-11-12-t3-old-token-session-not-revoked.md; echo "active=$?"; grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-12-t3-old-token-session-not-revoked.md` -> expected: `active=1` then `1`
7. `grep -c 'resolved/2026-11-12-t3-old-token-session-not-revoked.md' docs/tech_debt/INDEX.md` -> expected: `1`
8. `make verify >/dev/null 2>&1; echo "exit=$?"` -> expected: `exit=0`

## Open questions
None.
