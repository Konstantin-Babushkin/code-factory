# t3 fixtures

Outputs of the `t3` CLI (v0.1.7); the `mcp/` rows come from the t3 0.1.9 server
(OAuth and MCP endpoints, recorded on a throwaway thread of the spike project).
Ids, tokens and codes are replaced with fixed placeholders and
message text is trimmed to one line. A `derived` file was edited by hand or
built from the t3 source, never produced by a real run: replace it with a
recorded one when the command can be run (see docs/tech_debt/active).

| File | Status | Producing command |
|------|--------|-------------------|
| thread_list.json | recorded 2026-11-09 | `docker exec factory t3 thread list --project=/factory/repos/spike --json` |
| thread_show_idle.json | recorded 2026-11-09 | `docker exec factory t3 thread show <listed threadId> --json --messages=1` |
| thread_show_busy.json | derived | thread_show_idle.json with status `running` and a non-null `activeRunId` |
| thread_show_waiting.json | derived | thread_show_idle.json with status `waiting` and `pendingRequestCount` 1 |
| thread_show_failed.json | derived | thread_show_idle.json with status `failed` |
| thread_show_preparing.json | derived | thread_show_idle.json with status `preparing` and null `branch` and `worktreePath` |
| err_thread_gone.txt | recorded 2026-11-09 | `docker exec factory t3 thread show nope --json` (stderr, exit 1) |
| err_server_down.txt | recorded 2026-11-06 | stderr text when no T3 server runs for the data dir (exit 1) |
| thread_start.json | derived | built from the t3 0.1.7 source: `t3 thread start <checkout> - --title=T --json` |
| thread_send.json | derived | built from the t3 0.1.7 source: `t3 thread send <id> - --json` |
| (project add twice) | recorded 2026-11-09 | `docker exec factory t3 project add <path>` run twice: exit 1, `ProjectAlreadyExistsError` on **stdout**, empty stderr |
| err_send_not_found.txt | recorded 2026-11-09 | `echo hi \| docker exec -i factory t3 thread send nope - --json` (stderr, exit 1) |
| err_project_missing.txt | recorded 2026-11-09 | `docker exec factory t3 thread list --project=/nonexistent --json` (stderr, exit 1) |
| mcp/register_request.json | recorded 2026-11-12 | `POST http://127.0.0.1:7331/oauth/mcp/register` (JSON body) |
| mcp/register_response.json | recorded 2026-11-12 | same call: HTTP 201, `client_id` replaced |
| mcp/pairing_create.json | recorded 2026-11-12 | `t3 auth pairing create --json --label=cf-record-t0009` (stdout; `id` and `credential` replaced) |
| mcp/decision_request.json | recorded 2026-11-12 | `POST /oauth/mcp/decision` with `{authorization, decision: {_tag: pairing-code, access: full-access, code}}` |
| mcp/decision_response.json | recorded 2026-11-12 | same call: HTTP 200 `{redirectTo}`; the authorization code is a query parameter of `redirectTo` |
| mcp/token_request.txt | recorded 2026-11-12 | `POST /oauth/mcp/token`, form-encoded (`application/x-www-form-urlencoded`; JSON gets HTTP 415) with a PKCE S256 verifier |
| mcp/token_response.json | recorded 2026-11-12 | same call: HTTP 200 `{access_token, token_type, expires_in, scope}`; there is no session id |
| mcp/initialize_request.json | recorded 2026-11-12 | `POST /mcp` `initialize` with headers `Authorization: Bearer <token>` and `Accept: application/json, text/event-stream` |
| mcp/initialize_response.json | recorded 2026-11-12 | same call: HTTP 200, plain JSON (not SSE) |
| mcp/initialize_response_headers.json | recorded 2026-11-12 | same call: response headers; `mcp-session-id` is required on every later `/mcp` call |
| mcp/missing_session_error.json | recorded 2026-11-12 | `POST /mcp` `tools/list` with no `Mcp-Session-Id` header: HTTP 400 |
| mcp/tools_list_response.json | recorded 2026-11-12 | `POST /mcp` `tools/list` with the session header, trimmed to `t3_thread_update` and `t3_thread_organize` |
| mcp/rename_request.json | recorded 2026-11-12 | `POST /mcp` `tools/call` `t3_thread_update` `{action: rename, threadId, title}` |
| mcp/rename_response.json | recorded 2026-11-12 | same call: HTTP 200, `result.structuredContent` carries `threadId`, `title`, `commandId`, `sequence` |
| mcp/settle_request.json | recorded 2026-11-12 | `POST /mcp` `tools/call` `t3_thread_organize` `{action: settle, threadId}` |
| mcp/settle_response.json | recorded 2026-11-12 | same call: HTTP 200, `result.structuredContent` is `{sequence}` |
| mcp/mark_unread_request.json | recorded 2026-11-12 | `POST /mcp` `tools/call` `t3_thread_organize` `{action: mark_unread, threadId}` |
| mcp/mark_unread_response.json | recorded 2026-11-12 | same call: HTTP 200, `{sequence}` |
| mcp/archive_request.json | recorded 2026-11-12 | `POST /mcp` `tools/call` `t3_thread_organize` `{action: archive, threadId}` |
| mcp/archive_response.json | recorded 2026-11-12 | same call: HTTP 200, `{sequence}` |
| mcp/archive_unknown_thread_error.json | recorded 2026-11-12 | `tools/call` `t3_thread_organize` archive on an unknown thread id: HTTP 200 with `result.isError` true and a `thread_not_found` failure in `content[0].text` |
| mcp/invalid_action_error.json | recorded 2026-11-12 | `tools/call` `t3_thread_organize` with an action outside the enum: HTTP 200 with a JSON-RPC `error` (code -32602), not a `result` |
| mcp/unauthorized_401.json | recorded 2026-11-12 | `POST /mcp` with the token after `t3 auth session revoke <session id>`: HTTP 401, header `www-authenticate: Bearer resource_metadata=..., error=invalid_token` |
| mcp/session_list.json | recorded 2026-11-12 | `t3 auth session list --json`, trimmed to the operator session and the one this recording created (found by `client.label` = the registered `client_name`) |

Notes on the mcp/ recording (t3 0.1.9):

- A stale `Mcp-Session-Id` gets HTTP 404 with an empty body. A call with no session
  header gets HTTP 400 (`missing_session_error.json`).
- Thread-level failures are HTTP 200 with `result.isError` true; the text of
  `content[0]` is a JSON object with `_tag`, `code` and `message`.
