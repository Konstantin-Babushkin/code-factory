# T-0009 plan — task threads carry live status in T3 (L29)

Spec: `.code-factory/T-0009/spec.md` (approved). Decision: L29. Read both first.

## Planner choices (within the spec, no new Lxx)

1. **One outbox replaces `t3_archive_pending.json`.** The spec only hooks `Tick._commit`, but
   operator commands (`cancel`, `approve`, `gate`, `retry`, …) transition tasks in
   `Operations._steer`, and `operations` may not import clients (ARCH-03). So every
   transition (tick and operator) writes the wanted thread update to a per-task outbox
   file `<tasks_dir>/thread_outbox/<task_id>.json` (not `task.yaml`, not the journal), and
   the tick drains the outbox. This also makes a crash between transition and T3 call
   replay-safe. Rename / settle / mark_unread entries are tried once and removed (L29: no
   retry); an archive entry stays until it succeeds, max 10 attempts.
2. **All MCP/OAuth code stays in `clients/t3.py`.** The spec allowed `clients/t3_mcp.py`,
   but ARCH-03 ("clients are independent of each other") forbids `t3.py` importing it.
3. **Watchdog learns of a failed mint through the port**, not by reading the client's file:
   `AgentIDE.metadata_failure() -> MetadataFailure | None`. The watchdog already holds an
   `AgentIDE`; `watchdog.py` stays free of clients.
4. **`Organize`, `ThreadUpdate`, `MetadataFailure`, `ThreadOutboxEntry` live in `models.py`**
   (the port and the store need them); the pure functions live in the new
   `thread_status.py`.
5. **Operator transitions update the thread on the next tick**, not right away (the tick
   runs every few minutes). Note this in the L29 entry.

## Steps

Each step ends green on `make verify` before the next starts. One commit per step,
Conventional Commits.

### Step 1: pure titles and the per-transition decision

Files:
- `src/code_factory/models.py`: `class Organize(StrEnum)`: `SETTLE = "settle"`,
  `MARK_UNREAD = "mark_unread"`, `ARCHIVE = "archive"`. `@dataclass(frozen=True) class
  ThreadUpdate: title: str; organize: Organize | None`.
- `src/code_factory/thread_status.py` (new): `TITLE_LIMIT = 99`, `FAILED_MARK = "✗"`,
  `task_number(task_id) -> str` (strip `T-`), `thread_title(task_id, label, work, *,
  is_failed) -> str` (collapse whitespace with `" ".join(work.split())`; clip to 99 with a
  trailing `…`), `thread_update(before: Task, after: Task, event: lifecycle.Event,
  from_stage: StageSpec | None) -> ThreadUpdate`. Label: on failure (`lifecycle.failure_kind(event,
  from_stage) is not None`) `before.stage`; else `after.stage`, or `after.status.value`
  when the task is finished. Organize rows in order: finished -> ARCHIVE;
  `lifecycle.needs_human(after)` -> MARK_UNREAD; `StageDone(outcome=Outcome.OK)` or
  `Approve` with `after.status` in queued/running -> SETTLE; else None.
- `pyproject.toml`: add `code_factory.thread_status` to the ARCH-02 ("no subprocess or
  network") and the "core modules import neither clients nor process" source lists. No
  dependency change.
- `tests/test_thread_status.py` (new): `task_number` (`T-0009`, `T-12345`); `thread_title`
  with the three spec examples, `✗`, clip (length 99, ends `…`), short title not clipped,
  whitespace collapse; `@pytest.mark.parametrize` table for `thread_update` with the rows
  from spec section 2 (ok to next stage -> SETTLE; discuss ok to gate (`waiting`) ->
  MARK_UNREAD; run_checks fail via on_fail back to implement -> None with `✗` and label
  `run_checks`; RunFailed ending `failed` -> MARK_UNREAD with `✗`; merged PR -> `done`,
  ARCHIVE; Cancel -> label `cancelled`, ARCHIVE; Start/Hold/Resume -> None; Approve from
  gate to next stage -> SETTLE; blocked question -> MARK_UNREAD). Build tasks with
  `tests/factories.py` and real `lifecycle.transition` on the default pipeline so rows stay
  honest.

Check: `uv run pytest tests/test_thread_status.py -q` all pass; spec check 5 (the
`python -c` title command) prints the three expected lines.

### Step 2: titles start with the task number; find_thread matches it (amends L23)

Files:
- `src/code_factory/models.py`: `ThreadSpec` gains `task_id: str` (before the defaulted
  `agent`); `__post_init__` requires `title_number(self.title) == task_number(task_id)`
  (`title_number` = first word, i.e. rename `title_branch` to `title_first_word` and use
  it in both places); `ThreadTitleError(title, task_id)` message says the title must
  start with the task number. `task_number` must be importable from models without a
  cycle: define it in `models.py` and re-export/use it in `thread_status.py`.
- `src/code_factory/stages/agent.py`: `thread_spec` title = `thread_title(task.id,
  <first stage name>, task.title, is_failed=False)` — use the stage being started
  (`ctx.stage.name`; pass it into `thread_spec`); session thread title =
  `clip(f"{number} {ctx.stage.name} session · {task.title}")` via a small
  `session_title(task_id, stage, work)` in `thread_status.py`. Both pass `task_id`.
  Both `find_thread` calls pass `ctx.task.id`.
- `src/code_factory/ports.py`: `find_thread(self, checkout, branch, task_id) -> str | None`.
- `src/code_factory/clients/t3.py`: `find_thread(checkout, branch, task_id)`; `start_thread`
  passes `spec.task_id`; `_thread_on_branch(items, branch, number)`: pass 1 — items whose
  first word == number: `show` each, return the first with `branch == branch`
  (ThreadNotFound skipped, unreadable collected as today); pass 2 — first word == branch
  (legacy titles) -> return it; pass 3 — `show` the remaining items as today; keep
  `ThreadLookupUncertain`. Don't `show` the same item twice. Log line keeps
  `count`/`thread_id` and adds `task_id`.
- `tests/fakes.py`: `FakeAgentIDE.find_thread(checkout, branch, task_id)` (still keyed by
  branch).
- Callers/tests to update: `tests/test_t3_client.py`, `tests/test_ports_contract.py`,
  `tests/test_fakes.py`, `tests/test_stage_agent.py` (override at line ~63),
  `tests/test_stage_verifier.py` (~164), `tests/test_smoke_t3.py`, `tests/test_models.py`
  (ThreadSpec validation), any `ThreadSpec(` constructor (grep). Fixture
  `tests/fixtures/t3/thread_list.json` stays; add test-local list JSON with new titles.
- New tests in `tests/test_t3_client.py`: `test_find_thread_matches_task_number_title`
  (list has `0009 implement · some work`, show reports the task branch -> its id),
  `..._skips_a_same_number_session_thread_on_another_branch`,
  `..._still_finds_a_legacy_branch_first_title`.
- `docs/architecture/decision_log.md`: under L23's T3 client bullet add
  "(Amended by L29: the first word is the task number; `find_thread` matches it and
  confirms the branch.)"

Check: `uv run pytest tests -q -k test_find_thread_matches_task_number_title` passes
(spec check 4); `make verify` green.

### Step 3: record the OAuth and MCP payloads (fixtures for the contract test)

Run inside the `factory` container against the live `t3 serve` (t3 0.1.9), on a throwaway
thread in a throwaway project (e.g. `/factory/repos/spike`), exactly as the L29 spike:
1. `POST http://127.0.0.1:7331/oauth/mcp/register` (record request + response).
2. `t3 auth pairing create` with default scopes (record stdout, code replaced).
3. `POST /oauth/mcp/decision` with `{_tag: "pairing-code", access: "full-access", …}`
   (record request + response; the response/redirect carries the authorization code).
4. `POST /oauth/mcp/token` with code + PKCE verifier (record response).
5. `POST /mcp`: `initialize` if the server requires it (record whether a
   `Mcp-Session-Id` header comes back — this settles the spec ASSUMPTION), then
   `tools/call` `t3_thread_update` rename, `t3_thread_organize` settle, mark_unread,
   archive (record each response), and one error (e.g. archive an unknown thread id).
6. Find where the session id for `t3 auth session revoke` comes from (token response
   field, or `t3 auth session list --json`); record that output too; then revoke the
   spike session and confirm a 401 (record the 401 body).
Write each as `tests/fixtures/t3/mcp/<name>.json|.txt` with tokens, codes, client ids and
thread ids replaced by fixed placeholders (keep field names, types and nesting). Add one
row per file to `tests/fixtures/t3/README.md`, format
`| mcp/<file> | recorded 2026-11-12 | <command> |`. At least 6 recorded files. Unarchive
or leave the throwaway thread; never touch a task thread.

If any step fails or a shape differs from L29 (e.g. pairing codes cannot grant
full-access), stop and ask the operator — that invalidates L29's evidence.

Check: `grep -c '^| mcp/[^|]* | recorded ' tests/fixtures/t3/README.md` >= 6 (spec check 8).

### Step 4: MCP client and token in `clients/t3.py`

Files:
- `src/code_factory/models.py`: `@dataclass(frozen=True) class MetadataFailure:
  failed_at: datetime; last_error: str; attempts: int`.
- `src/code_factory/ports.py`: new error `ThreadMetadataUnavailable(AgentIDEError)` (no
  token / mint failed / mint backoff); `AgentIDE` gains `rename_thread(thread_id, title)
  -> None`, `organize_thread(thread_id, action: Organize) -> None`,
  `metadata_failure() -> MetadataFailure | None`.
- `src/code_factory/clients/t3.py`:
  - Constants: `MCP_PATH = "/mcp"`, `REGISTER_PATH`, `DECISION_PATH`, `TOKEN_PATH`,
    `REMINT_BEFORE = timedelta(days=3)`, `MINT_RETRY_EVERY = timedelta(hours=1)`,
    `TOKEN_FILE_MODE = 0o600`, tool names, `MCP_ERROR_CLIP = 200`.
  - Vendor models (`_VendorModel`) for every recorded shape from step 3: register
    reply, pairing output, decision reply, token reply, JSON-RPC reply (`result` with
    `content`/`isError`, or `error`).
  - `_StoredToken` pydantic model: `access_token`, `expires_at`, `session_id | None`,
    `client_id`, `mint_failed_at | None`, `last_attempt_at | None`, `last_error | None`,
    `mint_attempts: int = 0`. Read with `model_validate_json`; write to
    `<file>.tmp` opened with `os.open(..., O_WRONLY|O_CREAT|O_TRUNC, 0o600)` then
    `os.replace`; `os.chmod(file, 0o600)` after replace.
  - `T3Client.__init__` gains `token_file: Path | None = None` and `clock: Callable[[],
    datetime]` (default `datetime.now(UTC)`); `from_environ(environ, *, token_file=None,
    timeout_seconds=...)`.
  - `_token() -> str`: no `token_file` -> `ThreadMetadataUnavailable`. Stored token valid
    and `now < expires_at - REMINT_BEFORE` -> use it. Otherwise: if a failure is stored
    and `now - last_attempt_at < MINT_RETRY_EVERY` -> `ThreadMetadataUnavailable`
    (no network). Else `_mint()`: on success save the new token (failure fields cleared),
    then `_revoke(old.session_id)` if an old session exists (revoke failure: warning log
    only); on failure save `mint_failed_at` (kept if already set), `last_attempt_at=now`,
    `last_error` (redacted, clipped), `mint_attempts += 1`, warning log `"t3 token mint
    failed"`, raise `ThreadMetadataUnavailable`.
  - `_mint()`: register -> `self._run("auth pairing create", [...])` -> decision ->
    token exchange with PKCE S256 (`secrets.token_urlsafe(64)` verifier,
    `base64.urlsafe_b64encode(hashlib.sha256(v).digest()).rstrip(b"=")`). Exact paths,
    fields and headers follow the step 3 recordings.
  - `_revoke(session_id)`: `t3 auth session revoke <id>` via `_run`. If step 3 found no
    session id source: skip with warning `"t3 token old session not revoked"` and file
    the tech-debt item (step 8).
  - `_call_tool(operation, tool, arguments) -> None`: POST JSON-RPC to `/mcp` (initialize
    first if step 3 showed it is needed; keep the session header in memory for the
    client's lifetime). HTTP 401 -> drop the stored token, mint once, retry once; second
    401 -> `AgentIDEError(operation, "T3 refused the MCP token")`. URLError/timeout/OSError/
    HTTPException -> `AgentIDEUnavailable`. JSON-RPC `error` or `isError: true` ->
    `ThreadNotFound` when the text has a `THREAD_GONE_MARKERS` marker (confirm against the
    recorded error), else `AgentIDEError` with redacted, clipped text. Bad JSON ->
    `AgentIDEError(operation, "unexpected output shape")`. Token always in the redaction
    secrets.
  - `rename_thread` -> `_call_tool("thread rename", "t3_thread_update", {"action":
    "rename", "threadId": id, "title": title})`; `organize_thread` ->
    `_call_tool(f"thread {action}", "t3_thread_organize", {"action": action.value,
    "threadId": id})`; info log on success with thread_id and action.
  - `metadata_failure()`: read the token file; return `MetadataFailure` when
    `mint_failed_at` is set, else None (missing/unreadable file -> None, warning on
    unreadable).
- `src/code_factory/cli.py`: tick and watchdog build `T3Client.from_environ(environ,
  token_file=tasks_dir / T3_TOKEN_FILE)` (`T3_TOKEN_FILE = "t3_mcp_token.json"`,
  constant in cli). Init keeps no token file.
- `tests/fakes.py`: `FakeAgentIDE` gains `renamed: list[tuple[str, str]]`,
  `organized: list[tuple[str, Organize]]`, `metadata_error: AgentIDEError | None`,
  `archive_error: AgentIDEError | None`, `failure: MetadataFailure | None`.
- `tests/test_t3_mcp.py` (new), using `tests/http_stub.py` for HTTP and the `tests/stubs.py`
  t3 CLI stub for `auth pairing create` / `auth session revoke`; replies built from the
  step 3 fixtures. Cases: rename payload; settle/mark_unread/archive payloads; stored
  valid token reused (no register call); token inside the 3-day window re-minted and old
  session revoked; expired token re-minted; 401 -> re-mint -> retry succeeds; 401 twice
  -> AgentIDEError; JSON-RPC error; `isError` result; thread-gone -> ThreadNotFound;
  connection refused -> AgentIDEUnavailable; mint failure saves fields and raises
  ThreadMetadataUnavailable; second call within an hour makes no HTTP request; call
  after an hour retries; success clears failure fields; token file mode is `0o600`
  (`stat.S_IMODE`); token text never in any error string or log record;
  `metadata_failure()` None / set; no token_file -> ThreadMetadataUnavailable.
- `tests/test_t3_mcp_contract.py` (new): each recorded fixture parses with the client's
  vendor model (import the private models; this is the contract), and the request bodies
  the client builds have the same key sets as the recorded requests. Missing/renamed field
  -> test fails.
- `tests/test_ports_contract.py`: add rename/organize scenarios on fake and stubbed real
  client.

Check: `uv run pytest tests/test_t3_mcp.py tests/test_t3_mcp_contract.py -q` passes
(spec check 2); `make verify` green (vendor-leak guard, mypy strict).

### Step 5: thread outbox in the store

Files:
- `src/code_factory/models.py`: `class ThreadOutboxEntry(FrozenModel)`: `task_id`,
  `thread_id`, `title`, `organize: Organize | None`, `attempts: int = 0 (ge=0)`,
  `last_error: str | None = None`.
- `src/code_factory/task_store.py`: `THREAD_OUTBOX_DIR = "thread_outbox"`;
  `queue_thread_update(entry)` — atomic write (`write_text_atomic`) to
  `thread_outbox/<task_id>.json`; if an existing entry has `organize == ARCHIVE`, the new
  entry keeps ARCHIVE (archive is sticky); `thread_updates() -> list[ThreadOutboxEntry]`
  (unreadable file: warning log, skipped, left in place); `drop_thread_update(task_id)`;
  `save_thread_update(entry)` (rewrite with attempts/last_error). Make sure
  `load_tasks` already skips it (`TASK_DIR_PATTERN`); add a test that proves it.
- Tests in `tests/test_task_store.py`: write/read/drop, sticky archive, unreadable entry skipped,
  `load_tasks` unaffected.

Check: new tests pass; `make verify` green.

### Step 6: enqueue on every transition, drain in the tick

Files:
- `src/code_factory/tick.py`:
  - `_commit`: after `save_transition`, if `new.thread_id or task.thread_id` is set,
    `self.store.queue_thread_update(ThreadOutboxEntry(..., **thread_update(task, new,
    event, stage)))`. A store error here is logged and swallowed (never fails the
    transition that already landed).
  - `_flush_thread_updates()`: for each outbox entry: `ide.rename_thread`; then the
    organize call if set. Every `AgentIDEError` (incl. `ThreadMetadataUnavailable`) and
    `OSError` caught -> warning `"thread status update failed"` with `task_id`,
    `thread_id`, `action`, `reason`. Rename failed or settle/mark_unread done or failed ->
    `drop_thread_update`. Archive: success or `ThreadNotFound` -> drop, info log
    `"thread archived"`; failure -> `attempts += 1`, `last_error`, save; at 10 -> drop,
    warning `"thread archive abandoned"`. When an entry has ARCHIVE and the rename
    already succeeded on an earlier attempt, re-renaming is harmless (keep it simple).
  - Call `_flush_thread_updates()` at the end of `_run_locked` on every return path
    (including the STOP early return), wrapped so nothing it raises escapes the tick.
  - `_clean_up`: delete the `"thread not archived: t3 0.1.7 has no thread archive"` log.
- `src/code_factory/operations.py` `_steer`: after `save_transition`, queue the same
  entry (`thread_update(old, new, event, stage)`) when the task has a thread. Import is
  core -> core (`thread_status`), allowed.
- `tests/test_tick_gates.py`: replace the `"thread not archived"` assertion with: the
  merged-PR tick leaves `("<thread id>", Organize.ARCHIVE)` in `rig.ide.organized` and the
  rename title is `"<number> done · <task title>"`.
- `tests/test_tick_thread_status.py` (new), using `tests/tick_harness.py`:
  - each transition kind on the tick rig produces the expected `renamed` and `organized`
    entries (passed stage -> settle; gate -> mark_unread; failed stage -> `✗` title, no
    organize; done -> archive);
  - operator `cancel` queues an archive entry that the next tick sends;
  - `test_mcp_failure_on_rename_*`, `test_mcp_failure_on_settle_*`,
    `test_mcp_failure_on_archive_*`, `test_mcp_failure_on_token_mint_*`: the fake raises;
    the tick report has no errors; `task.yaml` bytes after the tick equal the bytes the
    transition alone wrote (compare against a run with a non-failing fake, or snapshot
    `task.yaml` right after `save_transition` via the store and assert unchanged after
    flush); journal line count unchanged by the flush; a `"thread status update failed"`
    record is logged;
  - failed archive kept with `attempts == 1`, retried and dropped on the next tick when the
    fake succeeds; dropped with `"thread archive abandoned"` after 10 failures;
  - a crash after `save_transition` but before flush (outbox entry present, fake not
    called) is sent on the next tick.

Check: `uv run pytest tests/test_tick_thread_status.py -q -k mcp_failure` passes (spec
check 3); `grep -rn 'thread not archived' src tests` finds nothing (spec check 6);
`make verify` green.

### Step 7: watchdog alert for a failed mint

Files:
- `src/code_factory/models.py`: `WatchdogChecks.t3_token: AlertCheck =
  Field(default_factory=AlertCheck)`.
- `src/code_factory/watchdog_checks.py`: `CheckName.T3_TOKEN = "t3_token"`;
  `WatchdogSnapshot.metadata_failure: MetadataFailure | None = None`;
  `t3_token(snapshot) -> list[Finding]`: none when the check is off or no failure; else
  one `Finding(check=T3_TOKEN, task_id=None, observed=<last_error clipped>,
  threshold="token mint ok", source="t3_mcp_token.json", key=f"t3_token:{failed_at.isoformat()}")`;
  wire into `run_checks`; action/alert mapping like `t3_unreachable` (alert only).
- `src/code_factory/watchdog.py`: snapshot fills `metadata_failure` from
  `self._collaborators.ide.metadata_failure()` (catch `AgentIDEError`/`OSError`, warn).
- Tests in `tests/test_watchdog_checks.py` and `tests/test_watchdog.py`: finding present with
  the episode key; absent when unset; same episode twice -> the ledger sends one alert
  (`alerts.deliver` with a fake notifier); check disabled -> none.

Check: watchdog tests pass; `make verify` green.

### Step 8: docs and debt

- `docs/architecture/decision_log.md` L29: add an "Implementation (T-0009)" paragraph:
  outbox file, operator transitions show on the next tick, token file name, watchdog
  `t3_token` check, archive max 10 attempts.
- `docs/ideas/2026-11-12-t3-progress-for-agentless-stages.md`: next step -> built in T-0009.
- `docs/tech_debt/active/2026-11-09-find-thread-scan-limit.md`: add a "Seen again" note:
  task threads are now archived on done/cancelled, session threads still accumulate; keep
  active (Severity must, Effort high unchanged).
- New debt `docs/tech_debt/active/2026-11-12-session-threads-not-archived.md`
  (Severity: must, Effort: low) + INDEX row: verifier/acceptance session threads are never
  archived, so they still fill the 50-thread scan.
- Only if step 3 found no session id for revoke: new debt
  `2026-11-12-t3-old-token-session-not-revoked.md` (Severity: must, Effort: low) + INDEX row.
- Grep docs for "thread not archived" / "no thread archive" (e.g. L24 TICK-04 note,
  `docs/architecture/overview.md`, workflow docs) and point them at L29; don't rewrite L24.

Check: `make verify` green (debt label check).

### Step 9: run the spec's acceptance checks

Run all nine checks from the spec exactly as written and record the output in the
implementation report. Expected: checks 1–4 print `1`; check 5 prints the three lines;
check 6 prints only `exit=1`; check 7 prints `['pydantic>=2.14.3', 'pyyaml>=6.0.3']`;
check 8 prints a number >= 6; check 9 ends with `exit=0`.

## Rollback

Each step is its own commit and can be reverted alone (step 6 depends on 4 and 5;
step 7 on 4). At runtime: delete `<tasks_dir>/t3_mcp_token.json` to force a fresh mint;
delete `<tasks_dir>/thread_outbox/` to drop pending updates. Neither is task state;
`task.yaml` and the journal are never touched by this feature.
