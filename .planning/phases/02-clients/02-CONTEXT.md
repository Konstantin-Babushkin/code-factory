# Phase 2: Clients - Context

**Gathered:** 2026-11-06, re-discussed 2026-11-09 after the Phase 1 rewrite
**Status:** Ready for planning
**Source:** design `docs/design/v0.md` §3, §4, §8, §9, §11-§13 (approved), decisions L01-L22 (locked), operator answers 2026-11-06 and 2026-11-09, real CLI probes listed under Evidence. P2-D01..P2-D10 (2026-11-06) were re-validated against the L18/L20-L22 rewrite on 2026-11-09 and stand; P2-D11..P2-D16 were added in the 2026-11-09 discussion. All of them are logged as one `## L23 — Phase 2 client gap resolutions` entry in the last plan (L18 is the pipeline decision; the old "L18 — M2 gap resolutions" name is dead).

**Plan numbering:** old plan 02-01 is executed and stays (`02-01-SUMMARY.md`: `process.py`, `redact`, `tests/stubs.py`, six import-linter contracts, `smoke` marker, `make smoke`). New plans start at 02-02 and build on that code.

<domain>
## Phase Boundary

M2 of design v0 §14: typed clients for git, T3, GitHub, Telegram under `src/code_factory/clients/`, fakes for the agent-facing ones, secret redaction, import contracts, and `init` creating the T3 project (O10, L17).

In scope: CLIENT-01..05, ARCH-03, SEC-01; `init --checkout` + T3 project creation (L17); ARCH-02 re-scoped (P2-D08); opt-in T3 smoke.

Out of scope (Phase 3+): tick wiring, reconcile, leases, backoff, budgets, reports, prompts, publish flow, alert dedup, ESTOP, debt feeder, Codex verifier (O9). Live gh and Telegram smoke runs are deferred by the operator (tech debt `2026-11-06-gh-telegram-live-smoke-deferred`).
</domain>

<decisions>
## Implementation Decisions

### Locked (cite, do not re-decide)
- L01 stdlib-first Python 3.14, mypy strict, import-linter. L03 runner is the only writer of task state. L08 one T3 thread per task (non-agent stages do not use the thread). L10 secrets passed at container start, never in task store, prompts or logs. L12 review via GitHub draft PRs. L13 task store outside the target repo. L15 pydantic + pyyaml are the only runtime deps. L16 M1 gap resolutions. L18 stage kinds `agent|command|rebase|publish_pr`: executors (Phase 3) call these clients. L20 build order: clients are unaffected by the rewrite. L22: the AST rule that bans stage ids and status names outside `status.py`/`lifecycle.py` exempts `clients/` vendor wrappers, but client code still names no default-pipeline stage id.
- **L17 (operator, 2026-11-06): `code-factory init` creates the T3 project for the target checkout (O10).**
- Operator 2026-11-06: no live gh smoke and no live Telegram smoke in Phase 2; clients, fakes and redaction tests ship now, live runs are debt with a trigger.
- No new dependencies: subprocess (git, t3, gh) and `urllib.request` (Telegram) from stdlib.

### Gap resolutions (confirmed by the operator 2026-11-06)
- **P2-D01 Project reference:** `init --target <repo_url> --checkout <path>`; `--checkout` required from Phase 2. `init` calls `T3Client.ensure_project(checkout)` (`t3 project add <checkout>`); `ProjectAlreadyExistsError` on stderr = success (idempotent). No `project_id` is stored: `t3 thread start` resolves a project from any path inside it (verified in the t3 0.1.7 source, `resolveProject`). `T3Config.project_id` is removed; `T3Config` keeps `provider`/`model` (optional). Order: ensure the project first, then write `factory.yaml`; any T3 failure → nothing written, exit 1. v0 §9 and §10 updated in the same change.
- **P2-D02 Client shape:** one class per client in `clients/{git,t3,github,telegram}.py`, built at the composition boundary (`cli.py`) with explicit argv prefix (`("t3",)`, `("git",)`, `("gh",)`), timeout and env. T3, GitHub and Telegram each have a `typing.Protocol` (two implementations: real + fake), owned by core in `ports.py` (P2-D17). Git has no fake and no protocol: tested against real temp repos (CLIENT-01).
- **P2-D03 Fakes location:** `tests/fakes.py` (prod code holds no test doubles; Phase 3 e2e tests import them from there). Fakes are in-memory, scriptable (queue of `ThreadState`s, PR states) and record calls as typed values, not mocks.
- **P2-D04 Process runner:** one cross-cutting helper `src/code_factory/process.py`: `run(argv, *, cwd, env, timeout, stdin_text=None) -> ProcessResult` (stdin=DEVNULL unless text given, `capture_output`, `text`, `check=False`), raises `ProcessTimeoutError` / `ProcessStartError` (missing binary). Clients import it; clients never import each other (ARCH-03). It holds no vendor knowledge.
- **P2-D05 Redaction:** `process.py` gets `redact(text, secrets) -> str` replacing every non-empty secret value with `***`. Every client error message and log line built from subprocess output or HTTP errors passes through it. Each client has a test that injects a known token and asserts it appears in no exception `str()`, no log record, no file under the task store (SEC-01).
- **P2-D06 T3 client (t3 0.1.7):**
  - `ensure_project(checkout) -> None`.
  - `start_thread(checkout, message, spec: ThreadSpec) -> ThreadId` via `t3 thread start <checkout> - --title=T --worktree=<base_ref> --branch=cf/<task> [--provider=P --model=M] --json`; message through stdin (`-`); parse `threadId` from the JSON. `ThreadSpec` and `AgentChoice` are frozen dataclasses in core (P2-D17), not in `clients/t3.py`: `ThreadSpec(title, worktree_base, branch, agent: AgentChoice | None = None)` and `AgentChoice(provider, model)`. One object carries the per-thread options (keeps the signature at 3 arguments) and the type makes "`--provider` and `--model` go together" impossible to violate, so there is no runtime pairing check. Valued flags use the `--flag=value` form (a value starting with a dash fails to parse as two arguments).
  - `send(thread_id, message) -> None` via `t3 thread send <id> - --json`.
  - `show(thread_id) -> ThreadState` via `t3 thread show <id> --json --messages 1`.
  - `ThreadState` model (core, `models.py`, P2-D17): `thread_id`, `status: ThreadStatus` (idle | busy | waiting_for_answer | failed), `last_activity: datetime` (`updatedAt`), `last_message: str | None`, `branch`, `worktree_path`.
  - Mapping, first match wins: `pendingRequestCount > 0` or run status `waiting` → waiting_for_answer; status in {failed, interrupted, cancelled, rolled_back} → failed; `activeRunId` not null or status in {preparing, queued, starting, running} → busy; status in {idle, completed} → idle. Any other status or a shape mismatch → typed `AgentIDEError` (no default).
  - Never pass `--wait` (O7: first-run return is not completion).
- **P2-D07 GitHub client (gh CLI), implements `CodeHost`:** the client is built at the composition boundary with the checkout dir as its `cwd` (gh infers the repo from it), so no call carries a repo path. `create_draft_pr(*, base, head, title, body: str) -> PrRef` via `gh pr create --draft --base --head --title --body-file -` with the body on stdin (`process.run(stdin_text=...)`; no temp file; the researcher confirms `-` reads stdin in the installed `gh`); stdout is the PR URL (parse + validate). `pr_state(pr_url) -> PrState` via `gh pr view <url> --json state,reviewDecision` (only the fields the mapping uses; the recorded Evidence reply carries more and parses unchanged), mapped to open | merged | closed | changes_requested (`reviewDecision == "CHANGES_REQUESTED"` while OPEN). Token: `GH_TOKEN` from the container env, passed only through the client's env.
- **P2-D08 Import contracts:** ARCH-02 re-scoped to the pure core and store (`models`, `lifecycle`, `task_store`): no subprocess/network imports. New ARCH-03: `code_factory.clients.*` never import `lifecycle`, `tick`, `operations`, `cli` or each other; `models` and `lifecycle` never import `clients` or `process`.
- **P2-D09 Telegram client, implements `Notifier`:** `send(text) -> None`, POST JSON `{"chat_id", "text"}` to `https://api.telegram.org/bot<token>/sendMessage` with `urllib.request`, timeout from the client; token from env `TELEGRAM_BOT_TOKEN` (container secret). The destination comes from `factory.yaml` `alerts.destination` (a neutral id string the configured notifier understands; renamed from `alerts.telegram_chat_id`, core `AlertsConfig.destination`; design v0 §9 and `.planning/intel/constraints.md` updated in the same change; no task store exists outside tests, so no migration). HTTP and URL errors are re-raised as `NotifierError` built without the URL (the URL contains the token). Tested with a local `http.server` on 127.0.0.1 via an injectable base URL.
- **P2-D10 Smoke:** pytest marker `smoke`, deselected in `make verify`; `make smoke` runs it. Phase 2 smoke = T3 only, inside the `factory` container (`docker exec factory ...`): ensure a throwaway project, start a thread with a one-line prompt, `show` until not busy (bounded), assert a typed `ThreadState`, remove the project with `--force`. It costs one short agent run; only the operator runs it. Git needs no smoke (real repos in tests).

### Added in the 2026-11-09 discussion
- **P2-D11 Rebase conflict leaves the rebase in progress (operator).** The agent resolves most conflicts itself, so `GitClient.rebase(base_ref) -> Clean | Conflict(files)` does not abort. Client surface: `rebase`, `continue_rebase() -> Clean | Conflict(files)`, `abort_rebase()`, `rebase_in_progress() -> bool`. `Conflict` is a typed result, not an error. Re-running `rebase` while one is in progress returns the current `Conflict` instead of failing (replay-safe).
- **P2-D12 Runner finishes the rebase.** The agent only edits the conflicted files and ends its turn with the usual `code-factory report <task> <stage> --file ...`; that report is the done-signal. The runner then calls `continue_rebase()` (verifies no unmerged paths and no conflict markers, stages, `git rebase --continue` non-interactive with `GIT_EDITOR=true`). `Conflict` again (next commit conflicts, or markers remain) reruns the agent stage with the new file list and counts an attempt; attempts exhausted → `abort_rebase()` and `blocked`. The agent never touches rebase state. How the agent stage is wired into the pipeline is Phase 3 (see Deferred).
- **P2-D13 Push and cleanup.** `push` always uses `--force-with-lease` (the `cf/<task>` branch has one writer, the runner); a lost lease is a typed `PushRejected`. The worktree and branch are removed only after a merged PR (TICK-04 → `done`), with plain git (`git worktree remove --force`, `git branch -D`, remote branch delete); a cancelled task keeps its worktree for inspection. ASSUMPTION: plain git removal is compatible with `t3 thread archive`; the researcher verifies in t3 0.1.7 (does archiving need the worktree, does t3 keep a stale record).
- **P2-D14 Thread start is not replay-safe on its own; the client gives Phase 3 the tools (operator).** `T3Client.find_thread(branch) -> ThreadId | None` (from `t3 thread list`), and `start_thread` raises typed `ThreadBranchTaken` when the branch already has a thread. Phase 3's executor calls `find_thread` before `start_thread`, so a crash between start and saving `thread_id` re-attaches instead of duplicating. Researcher confirms `thread list --json` carries the branch and what `start` does on a taken branch (both unverified; the ASSUMPTION is that start fails).
- **P2-D15 PR creation, same pattern.** `CodeHost.find_pr(head) -> PrRef | None` (`gh pr list --head <branch> --state all --json url`) and `create_draft_pr` raises typed `PrAlreadyExists` when `gh` reports one. Phase 3's `publish_pr` executor looks up first.
- **P2-D16 Run identity as plain ids (operator).** `T3Client.send(...) -> SendReceipt(run_id)`; t3's `delivery` value (`started|queued|steered|restarted`) is vendor detail, logged by the client and not part of the core type; `ThreadState` gains `latest_run_id` and `active_run_id` (both `str | None`, from `latestRunId` / `activeRunId`). The client holds no "is my run finished" policy; Phase 3 stores `run_id` on the lease and compares (also closes the client half of tech debt `2026-11-09-stage-events-carry-no-run-id`). `start_thread` returns the id of the first run if `thread start --json` provides one, else `None`. Question text for a `blocked` task comes from `last_message` (t3 0.1.7 has `thread list|start|send|show` only; no pending-request detail command). The researcher probes whether `show --json` carries more.

- **P2-D17 Core owns the contract; clients are thin, swappable adapters (operator).** Domain result types (`ThreadState`, `ThreadStatus`, `ThreadSpec`, `AgentChoice`, `SendReceipt`, `PrRef`, `PrState`, rebase `Clean | Conflict`) live in `models.py` (shape only, per design §13). The three ports are vendor-neutral Protocols in a new core module `ports.py`: `AgentIDE` (implemented by `T3Client`), `CodeHost` (implemented by `GitHubClient`), `Notifier` (implemented by `TelegramClient`). Their domain errors are neutral too: `AgentIDEError` (with `ThreadBranchTaken`, protocol/shape errors), `CodeHostError` (with `PrAlreadyExists`), `NotifierError`. Concrete classes keep vendor names; ports and errors never do. `PushRejected` stays a git-client error (git has no port). Clients import `models`, `ports`, `process` and nothing else from the app; they hold only translation (argv, vendor JSON → core types, vendor status → `ThreadStatus`, redaction). What a status means for a task stays in core. Consequence: a second provider (GitLab, another chat) is one new client file implementing the same port, no type moves. Git has no port (not swapped; P2-D02 stands). Amends P2-D02 and P2-D06 placement; contract changes: `ports` imports only `models`, `status`, stdlib and is in the ARCH-02 no-subprocess list; `clients/*` may import `models` and `ports`.

### Design shape
- Tests drive the real subprocess boundary: stub executables (`t3`, `gh`) written to `tmp_path` and put first on the client's argv, emitting recorded JSON fixtures from `tests/fixtures/t3/` and `tests/fixtures/gh/`; the fixtures are copies of real outputs (see Evidence), trimmed, with no secrets.
- `operations.init` takes the T3 client as an explicit collaborator; `cli.main` builds the real one. CLI tests inject a fake through the existing composition seam (planner picks the seam: e.g. a `build_operations` factory parameter), never by monkeypatching subprocess.
- Typed errors: `GitError`/`PushRejected` (git client); `AgentIDEError`/`ThreadBranchTaken`, `CodeHostError`/`PrAlreadyExists`, `NotifierError` (core, P2-D17); all carry redacted stderr. `Conflict` is a result, not an error. Transient-vs-permanent error classes for Phase 3 backoff are left to the planner (not discussed).
- Logs: client calls log command name (not full argv when it may carry text), exit code, duration, attempt; never message text, PR bodies or tokens.

### Claude's Discretion
- Plan/wave split, helper names inside a client, fixture file names, exact `GitClient` method signatures beyond P2-D11..D13 (must cover CLIENT-01: rebase onto base_ref with clean/conflict typed outcome, `commit_leftovers(message: str)` (the caller passes the message, `chore(cf): stage leftovers` is the runner's policy; the client does `git add -A` in the task worktree and commits only if there is something), push `cf/<task>`, remove worktree and branch).
- Error classification for retry, and whether the fake and the real client share one contract test suite (planner should prefer shared, if cheap).
</decisions>

<evidence>
## Evidence (real checks 2026-11-06)

- `docker exec factory t3 --version` → `t3 v0.1.7`. Host has no `t3` on PATH; the conveyor runs inside the container.
- `t3 thread start --help`: `<project> <message>`, message `-` = stdin, `--title --provider --model --worktree --branch --wait --json`. `--provider` and `--model` go together.
- `t3 thread show <id> --json --messages 2` on the O7 spike thread → `{"thread": {threadId, projectId, title, link, createdBy, creationSource, status, latestRunId, activeRunId, providerInstanceId, model, runtimeMode, interactionMode, linkedPullRequest, pullRequests, titleRegeneration, branch, worktreePath, parentThreadId, relationshipToParent, runCount, itemCount, pendingRequestCount, archived, settled, settledAt, snoozed, snoozedUntil, createdAt, updatedAt}, "messages": [{role, runId, text}]}`; observed `status: "completed"`, `activeRunId: null`, `branch: "cf/spike-1"`, `worktreePath: "/home/factory/.t3/worktrees/spike/cf-spike-1"`.
- Real probe on the spike thread (t3 0.1.7, 2026-11-06): `updatedAt` = `2026-11-06T04:36:29.652Z` (ISO 8601, milliseconds, `Z`; timezone-aware). `t3 thread show <id> --json --messages=1` returns exactly the latest message; with `--messages=3` the list is ordered oldest to newest, so the last element is the latest.
- Flag parsing (real probes, 2026-11-06): `t3 thread start ... --title=-dash` parses, `--title -dash` prints usage and fails; flags before or after the positionals both parse; `--messages=1` and `--messages 1` both parse. Error texts: `thread start` on an unknown project exits 1 with `No T3 Code project matches '<path>'. Pass a project id or a path inside a project.`; `thread show` on an unknown id exits 1 with `Thread <id> is no longer available.`; `thread send` on an unknown id with `Thread <id> was not found.`
- t3 0.1.7 source: thread status = `"idle"` | run status `preparing|queued|starting|running|waiting|completed|interrupted|failed|cancelled|rolled_back`; `thread start --json` (no `--wait`) prints `{threadId, projection, resumed, sequence?}`; `thread send --json` prints `{threadId, messageId, runId, status, delivery: started|queued|steered|restarted, ...}`; CLI `--wait` treats `waiting` as needs-input.
- `t3 project add <path>` (no `--json`) → stdout `Added project <uuid> (<title>) at <path>.`, exit 0; again → exit 1, stderr `ProjectAlreadyExistsError: An active project already exists for '<path>'.` + stack. `t3 project remove <path|id> [--force]` → `Removed project <uuid> (<title>).` Probe project was removed.
- `gh pr view https://github.com/cli/cli/pull/1 --json state,reviewDecision,url,isDraft,mergedAt,closed` → `{"closed":true,"isDraft":false,"mergedAt":"2019-10-04T16:01:04Z","reviewDecision":"","state":"MERGED","url":"https://github.com/cli/cli/pull/1"}`. `gh pr create` flags: `--draft --base --head --title --body-file`.
</evidence>

<canonical_refs>
## Canonical References

- `AGENTS.md`, `docs/CODING_VALUES.md`.
- `docs/design/v0.md` §3 (spikes), §4, §8 (runner owns git topology, T3 client), §9 (config), §10 (CLI), §11 (failure, alerts), §12 (security), §13 (modules), §15 (O7, O10).
- `docs/architecture/decision_log.md` L01-L22 (L08, L17, L18, L20, L22 matter most).
- `.planning/phases/02-clients/02-01-SUMMARY.md` (landed `process.py`, redaction, stubs, contracts, smoke marker).
- `.planning/phases/01-lifecycle-rewrite/01-0*-SUMMARY.md` and `01-VERIFICATION.md` (existing seams and patterns).
- `docs/tech_debt/active/2026-11-09-stage-events-carry-no-run-id.md`, `2026-11-06-gh-telegram-live-smoke-deferred.md`.
- `src/code_factory/{models,operations,cli,task_store,process}.py`, `tests/stubs.py`, `pyproject.toml` (six import-linter contracts, ARCH-01..03).
</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `src/code_factory/process.py`: `run`, `redact`, `failure_detail`, `ProcessTimeoutError`, `ProcessStartError`. Every client goes through it.
- `tests/stubs.py`: real stub executables for `t3`/`gh` tests (no subprocess monkeypatching).
- `models.py`: `TargetConfig.checkout` already exists; `T3Config` still has the required `project_id` (P2-D01 removes it and makes `provider`/`model` optional); `AlertsConfig.telegram_chat_id` (renamed to `destination` by P2-D09); `RunLease(id, sent_at, heartbeat_at)`.

### Established Patterns
- Explicit collaborators built at the composition boundary (`cli.py` → `Operations`); `operations.init(repo_url)` currently takes only the repo URL and gains `checkout` and a T3 client.
- Typed results over exceptions for expected outcomes; frozen models for shapes.

### Integration Points
- Phase 3 executors (`stages/`) call these clients and are the only callers; `clients/*` import no app layer.
- `init` is the only Phase 2 caller of a client (`T3Client.ensure_project`).
</code_context>

<specifics>
## Specific Ideas

Operator: "most of the time the agent can resolve a conflict on its own, we should let the agent try" (drives P2-D11/D12). Worktree removal only "on successful landing" (P2-D13).
</specifics>

<deferred>
## Deferred Ideas

- **Phase 3 discuss: agent-resolved rebase conflicts change STAGE-04 and the default pipeline.** STAGE-04 and design v0 §8 say conflict → `blocked`. New intent: conflict → an agent stage resolves it → runner `continue_rebase()` → bounded attempts → only then `abort_rebase()` + `blocked`. Needs a pipeline shape (e.g. `rebase` stage `on_fail` → an agent resolve stage, or a kind change) and a design v0 / STAGE-04 edit. Not Phase 2.
- Live gh and Telegram smoke (tech debt `2026-11-06-gh-telegram-live-smoke-deferred`).
- Error classification (transient vs permanent) and fake/real shared contract tests: not discussed, planner decides.

### Reviewed Todos (not folded)
None matched.

</deferred>

---

*Phase: 02-clients*
*Context gathered: 2026-11-06, updated 2026-11-09*
