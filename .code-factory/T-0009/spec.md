# T-0009 spec — task threads carry live status in T3 (L29)

Source of truth: `docs/architecture/decision_log.md` L29 (amends L23 title rule,
replaces the L24 TICK-04 "thread not archived" note). This spec fixes the
details L29 leaves open. Where it says "decision", the choice is made here and
the implementer follows it; ASSUMPTION marks a fact the implementer must verify
against the live T3 0.1.9 server before relying on it.

## Goal

On every task transition the runner updates the task's T3 thread through T3's
MCP endpoint: rename to `NNNN <stage> · <work>`, settle when no human is
needed, mark unread when a human is needed, archive when the task ends. It uses
a self-minted MCP OAuth token. Every one of these calls is best-effort: it never
fails a tick and never writes `task.yaml`.

## Design

### 1. Titles (pure, `src/code_factory/thread_status.py`, new module)

- `task_number(task_id: str) -> str`: `"T-0009"` -> `"0009"`, `"T-12345"` -> `"12345"`.
- `thread_title(task_id, label, work, *, is_failed) -> str`:
  - `"<number> <label> · <work>"`; with `is_failed=True`: `"<number> <label> ✗ · <work>"`.
  - `label` is the task's stage name, or for a finished task its status value
    (`done`, `cancelled`).
  - `work` is the task's `title`, whitespace collapsed to single spaces.
  - Whole title clipped to 99 characters; when clipped, the last kept char is `…`
    (total length exactly 99).
  - Examples:
    - `thread_title("T-0003", "run_checks", "client error branch tests", is_failed=False)`
      == `"0003 run_checks · client error branch tests"`
    - same with `is_failed=True` == `"0003 run_checks ✗ · client error branch tests"`
    - `thread_title("T-0003", "done", "x", is_failed=False)` == `"0003 done · x"`
- On a failed transition the label is the stage that failed (the `from` stage),
  so the operator sees which stage broke, e.g. run_checks failing back to
  implement shows `0003 run_checks ✗ · …`. The next transition renames again.
  "Failed transition" means `lifecycle.failure_kind(event, from_stage_spec)` is not None.

### 2. Organize decision (pure function, table-tested)

`thread_action(before: Task, after: Task, event: lifecycle.Event, from_stage: StageSpec | None) -> ThreadUpdate`
returns `ThreadUpdate(title: str, organize: Organize | None)` where `Organize`
is a StrEnum `SETTLE | MARK_UNREAD | ARCHIVE`. First matching row wins:

| # | condition on `after` / event | organize |
|---|---|---|
| 1 | `after.status` in `done`, `cancelled` | ARCHIVE |
| 2 | `lifecycle.needs_human(after)` is not None (`waiting` gate, `blocked`, `failed`) | MARK_UNREAD |
| 3 | event is `StageDone(outcome=ok)` or `Approve`, and `after.status` in `queued`, `running` | SETTLE |
| 4 | anything else (start, retry after failure, hold, resume, …) | None |

Title is always built (rule 1). The function does no I/O. The table test has one
row per line above plus: failed StageDone going back via `on_fail` (row 4, title
has `✗`), `RunFailed` ending in `failed` (row 2, `✗`), `Cancel` (row 1, label
`cancelled`), gate reached after discuss ok (row 2, not settle).

### 3. MCP client (`src/code_factory/clients/t3.py`)

All URLs, JSON-RPC envelopes, tool names, OAuth payloads and header names stay
in this module (may be split into `clients/t3_mcp.py` if t3.py grows too large;
still under `clients/`). stdlib `urllib` only (L15).

New typed methods on `T3Client` and the `AgentIDE` port (and the fake in
`tests/fakes.py`):

- `rename_thread(thread_id: str, title: str) -> None` -> MCP `tools/call`
  `t3_thread_update` with `{"action": "rename", "threadId": ..., "title": ...}`.
- `organize_thread(thread_id: str, action: Organize) -> None` -> MCP `tools/call`
  `t3_thread_organize` with `{"action": "settle" | "mark_unread" | "archive", "threadId": ...}`.

Transport: POST `<server_url>/mcp`, `Authorization: Bearer <token>`, JSON-RPC 2.0.
ASSUMPTION: the server accepts a stateless `tools/call` (or needs an
`initialize` + `Mcp-Session-Id` header first) — the implementer records the real
exchange and does whatever the recording shows; the client hides it either way.
Error mapping: connection error/timeout -> `AgentIDEUnavailable`; HTTP 401 ->
a token-rejected error that triggers one re-mint and one retry of the call;
JSON-RPC error or tool result with `isError: true` -> `AgentIDEError` with the
redacted message (clipped); thread not found -> `ThreadNotFound`. Tokens are
always redacted from errors and logs.

### 4. Token (`clients/t3.py`, store helper may sit beside it)

- File: `<tasks_dir>/t3_mcp_token.json`, created with mode `0o600` (write to a
  temp file with 0o600, then `os.replace`). In the container `tasks_dir` is on
  the `factory-data` volume. Content (pydantic model): `access_token`,
  `expires_at` (aware datetime), `session_id` (str | None), `client_id`,
  `mint_failed_at` (aware datetime | None), `last_error` (str | None),
  `mint_attempts` (int).
- Mint (headless, as in the L29 spike): `POST /oauth/mcp/register` (client
  registration) -> `t3 auth pairing create` (default scopes, subprocess via the
  existing `_run`) -> `POST /oauth/mcp/decision` with
  `{_tag: "pairing-code", access: "full-access", …}` -> `POST /oauth/mcp/token`
  with the authorization code and a PKCE S256 verifier.
- Use the stored token while `now < expires_at - 3 days`. Otherwise, or on a 401,
  mint a new one, save it, then revoke the old session (`t3 auth session revoke
  <session_id>`). ASSUMPTION: the session id is obtainable from the token
  response or `t3 auth session list`; if neither exposes it, revoke is skipped
  with a warning log and a tech-debt file is filed.
- A failed mint: save `mint_failed_at` (first failure of the episode, kept on
  repeats), `last_error`, `mint_attempts += 1`; log a warning; thread metadata is
  skipped for that tick. Retry the mint at most once per hour while failing
  (bounded, no tight loop). A successful mint clears all three fields.
- One Telegram alert per failure episode: a new watchdog check `t3_token`
  (`WatchdogChecks.t3_token: AlertCheck`, on by default) reads the token file and
  yields a Finding when `mint_failed_at` is set, with key
  `t3_token:<mint_failed_at iso>` so the alert ledger sends it once. The tick
  itself sends no Telegram message.

### 5. Tick hook (`src/code_factory/tick.py`)

- In `_commit`, after `store.save_transition(...)`, call one method
  `_update_thread(task, new, event, stage)` that: finds the thread id
  (`new.thread_id or task.thread_id`; none -> do nothing), builds the
  `ThreadUpdate`, calls `rename_thread`, then the organize call.
- Every exception from these calls (`AgentIDEError` and subclasses, token
  errors, `OSError` on the token file) is caught and logged
  (`"thread status update failed"` with task_id, thread_id, action, reason).
  Rename/settle/mark_unread: no retry. The method never writes `task.yaml` or
  the journal.
- Archive retry: before calling archive, add the thread id to
  `<tasks_dir>/t3_archive_pending.json` (`{thread_id: {task_id, attempts, last_error}}`);
  on success or `ThreadNotFound` remove it. At the start of each tick (after the
  lock), retry every pending archive; on failure `attempts += 1` and
  `last_error` saved; after 10 attempts drop it with a warning log
  `"thread archive abandoned"`. This makes a crash between transition and
  archive replay-safe.
- Remove the `"thread not archived: t3 0.1.7 has no thread archive"` log in
  `_clean_up` and its assertion in `tests/test_tick_gates.py` (replace with an
  assertion that the merged-PR path archives the thread on the fake).
- Thread metadata applies to the task's main thread only. Verifier/acceptance
  session threads are not renamed, settled or archived (non-goal).

### 6. Thread lookup and creation titles (amends L23)

- `ThreadSpec` gains `task_id: str`; its validator requires the title's first
  word to equal `task_number(task_id)` (replaces the branch-first rule; update
  `ThreadTitleError` accordingly).
- Main thread start title: `thread_title(task.id, <stage>, task.title, is_failed=False)`.
  Session thread start title: `"<number> <stage> session · <task title>"`
  (clipped to 99 like above).
- `find_thread(checkout, branch, task_id)` (port, client, fake, callers):
  1. Items whose title's first word == task number -> `show` each, return the
     first whose `branch == branch` (session threads share the number, so the
     branch confirms the match).
  2. Legacy: items whose title's first word == branch -> return it (threads
     made before this change, e.g. in-flight tasks).
  3. Existing fallback: `show` the rest, match on branch; keep the
     `ThreadLookupUncertain` behaviour from T-0005.
- `docs/architecture/decision_log.md`: add a one-line note under L23 pointing to
  L29 for the title rule (no new Lxx).

### 7. Tests and fixtures

- `tests/test_thread_status.py`: `task_number`, `thread_title` (examples above,
  clip to 99, whitespace), `thread_action` table test.
- `tests/test_t3_mcp.py`: client over `tests/http_stub.py` (or an equivalent
  local stub): rename/organize payloads; 401 -> re-mint -> retry once; second
  401 -> error; JSON-RPC error; `isError` result; connection refused; token
  reuse before `expires_at - 3d`, re-mint inside the 3-day window, revoke of the
  old session called, mint failure fields saved, mint retried at most hourly,
  token file mode is `0o600`, token never appears in error text.
- `tests/test_t3_mcp_contract.py`: parses recorded payloads in
  `tests/fixtures/t3/mcp/` with the client's own models: register response,
  pairing create output, decision request/response, token response, MCP
  `tools/call` request and response for rename, settle, mark_unread, archive,
  and one error response (at least 6 recorded files). Each fixture gets a row in
  `tests/fixtures/t3/README.md` of the form
  `| mcp/<file> | recorded <YYYY-MM-DD> | <producing command> |` (same table
  as today's rows); the producing command follows the spike procedure from L29 (against a throwaway thread; tokens and ids
  replaced with placeholders).
- `tests/test_tick_thread_status.py`: through the existing tick rig and fakes:
  each transition kind calls the expected rename + organize on the fake;
  `test_mcp_failure_*` tests where the fake raises on rename / organize /
  archive / token mint: the tick report has no error, the task.yaml bytes equal
  what the transition alone wrote (no extra write), the journal has no extra
  entry, and a warning log is emitted; failed archive is retried on the next
  tick and removed from the pending file on success; abandoned after 10.
- `tests/test_t3_client.py` / `tests/test_ports_contract.py`: `find_thread`
  matches `0009 implement · some work` (number first word, branch confirmed by
  show), ignores a same-number session thread on another branch, still finds a
  legacy branch-first title. Name the main test
  `test_find_thread_matches_task_number_title`.
- watchdog: `t3_token` check yields one Finding per episode key and none when
  `mint_failed_at` is unset.

## Non-goals

- No status messages via `thread send`, no Telegram progress lines (L29 "Not used").
- No unsettle, pin, snooze; no regenerate_title.
- Session (verifier/acceptance) threads keep their own lifecycle; they are not
  renamed after start, settled or archived.
- No backfill: existing threads of finished tasks are not archived retroactively.
- No new dependency; no change to how agent stages send prompts.
- No new CLI command for the token (operator never handles it, L27).

## Rollback

Thread metadata is additive and best-effort: reverting the commit restores the
old behaviour. Deleting `t3_mcp_token.json` forces a fresh mint; deleting
`t3_archive_pending.json` drops pending archives. Neither file is task state.
