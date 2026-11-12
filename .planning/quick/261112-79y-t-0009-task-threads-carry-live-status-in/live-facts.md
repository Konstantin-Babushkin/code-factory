# Live T3 0.1.9 facts recorded in Task 1 (fixtures: tests/fixtures/t3/mcp/, README rows)

(a) /mcp needs `initialize` first. Without Mcp-Session-Id: HTTP 400 JSON-RPC error -32600
"MCP-Session-Id header is required; send initialize to start a session". `initialize` reply is
plain JSON (content-type application/json), response header `mcp-session-id: <uuid>`,
`mcp-protocol-version: 2025-06-18`. No notifications/initialized needed. Stale/unknown session id
-> HTTP 404 empty body -> re-initialize. Revoked token with valid session -> 401 (token checked first).

(b) Token response has NO session id. Source: `t3 auth session list --json` -> list of
{sessionId, subject ("mcp-client"), scopes, issuedAt, expiresAt, client:{label, ipAddress,
userAgent, deviceType}}. client.label == client_name sent at register. Register with a unique
client_name and find the session by that label (never "latest"). `t3 auth session revoke <id>`
prints "Revoked session <id>." exit 0. List can lag a few seconds after revoke.

(c) Base http://127.0.0.1:7331 (discovery: /.well-known/oauth-authorization-server).
- Register: POST /oauth/mcp/register JSON {client_name, redirect_uris:[str],
  token_endpoint_auth_method:"none"} -> 201 {client_id(~130 chars), client_name, redirect_uris,
  grant_types:["authorization_code"], response_types:["code"], token_endpoint_auth_method:"none"}
- Pairing: `t3 auth pairing create --json --label=<x>` (default scopes) -> stdout {id, credential
  (12 chars), label, scopes:[16], expiresAt}; TTL 5 min.
- Decision: POST /oauth/mcp/decision JSON {authorization:{response_type:"code", client_id,
  redirect_uri, code_challenge, code_challenge_method:"S256", state, resource:"<base>/mcp"},
  decision:{_tag:"pairing-code", access:"full-access", code:<credential>}} -> 200
  {redirectTo:"<redirect_uri>?code=<authcode>&state=<state>&iss=<urlenc base>"}; parse `code`.
- Token: POST /oauth/mcp/token FORM-ENCODED (JSON -> 415): grant_type=authorization_code, code,
  redirect_uri, client_id, code_verifier, resource -> 200 {access_token(~411 chars),
  token_type:"Bearer", expires_in:2592000, scope:"..."}.
- tools/call: POST /mcp, headers Authorization: Bearer, Accept: application/json, text/event-stream,
  Mcp-Session-Id; body {"jsonrpc":"2.0","id":N,"method":"tools/call","params":{"name":tool,
  "arguments":{...}}}.
  - rename: t3_thread_update {action:"rename", threadId, title} -> 200 result:{content:[{type:"text",
    text:"<json>"}], structuredContent:{threadId, action, commandId, sequence, title, ...},
    isError:false}
  - organize: t3_thread_organize {action: settle|mark_unread|archive, threadId} -> 200
    result:{content:[{type:"text",text:"{\"sequence\":N}"}], structuredContent:{sequence:N},
    isError:false}
  - ALWAYS pass threadId (omitting targets the caller's own thread). Ids in `mcp:<uuid>` form.
- Tool error: 200 result:{content:[{type:"text",text:"{\"_tag\":\"OrchestratorMcpFailure\",
  \"code\":\"thread_not_found\",\"message\":\"The thread was not found.\"}"}], isError:true}
  (rename on unknown id: "Thread mcp:… was not found."); existing THREAD_GONE_MARKERS "was not found" match.
- JSON-RPC error (bad params): 200 {"jsonrpc":"2.0","id":N,"error":{"code":-32602,"message":"..."}}
- 401 after revoke: HTTP 401 application/json, www-authenticate: Bearer resource_metadata=...,
  error="invalid_token"; body {"error":"invalid_mcp_credential","message":"A valid T3 Code MCP
  credential is required."}

# Task 2 public API (commits ed7c31e, ed5a8ea)
- models: MetadataFailure(failed_at, last_error, attempts) frozen dataclass; ThreadOutboxEntry(task_id, thread_id, title, organize: Organize|None, attempts=0, last_error=None).
- ports: ThreadMetadataUnavailable(AgentIDEError); AgentIDE.rename_thread(thread_id, title), organize_thread(thread_id, action: Organize), metadata_failure() -> MetadataFailure|None.
- T3Client: from_environ(environ, *, token_file=None, ...); rename/organize may raise ThreadMetadataUnavailable, ThreadNotFound, AgentIDEUnavailable, AgentIDEError.
- TaskStore: THREAD_OUTBOX_DIR="thread_outbox"; queue_thread_update(entry) (archive sticky, new title kept); thread_updates() sorted, unreadable skipped+logged; save_thread_update(entry); drop_thread_update(task_id).
- cli: T3_TOKEN_FILE="t3_mcp_token.json"; default_collaborators(environ, tasks_dir); default_watchdog_collaborators uses token_file.
- FakeAgentIDE: renamed: list[(thread_id,title)], organized: list[(thread_id, Organize)], metadata_error (raised after recording, by rename+organize), archive_error (only ARCHIVE), failure (returned by metadata_failure()).
- tests/http_stub.Reply has headers field.
- Revoke: session_id found via `t3 auth session list --json` by label after mint; if not found session_id None and later revoke skipped with warning "t3 token old session not revoked" -> Task 3 step 8 should file the debt item ONLY if that path is reachable in practice (it is a fallback; live facts show the label lookup works, so file debt only if you judge it needed and say why).
