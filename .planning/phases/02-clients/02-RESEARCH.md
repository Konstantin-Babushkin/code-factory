# Phase 2: Clients - Research

**Researched:** 2026-11-09
**Domain:** CLI behavior of `t3` 0.1.7 (inside the `factory` container) and `gh` 2.103.3, as the planned typed clients depend on it
**Confidence:** HIGH on t3 JSON shapes and read-only commands, MEDIUM on anything that needs a paid `thread start` or a real `gh pr create` (source-read, not run)

Scope is narrow on purpose (operator brief): settle the four items CONTEXT.md leaves to the researcher, plus CLI landmines. No domain survey.

<user_constraints>
## User Constraints (from CONTEXT.md)

Phase decisions P2-D01..P2-D17 and L01-L22 are locked; full text in `02-CONTEXT.md`. Those this research touches, restated:

### Locked Decisions
- P2-D02/D03/D17: one class per client in `clients/{git,t3,github,telegram}.py`; ports `AgentIDE`, `CodeHost`, `Notifier` in core `ports.py`; domain types in `models.py`; fakes in `tests/fakes.py`; clients import only `models`, `ports`, `process`.
- P2-D06: `start_thread` via `t3 thread start <checkout> - --title=T --worktree=<base_ref> --branch=cf/<task> [--provider=P --model=M] --json`, message on stdin; `show` via `t3 thread show <id> --json --messages 1`; never pass `--wait`; status mapping first-match-wins, any unknown status or shape mismatch is a typed `AgentIDEError`.
- P2-D07: `gh pr create --draft --base --head --title --body-file -` with the body on stdin; `gh pr view <url> --json state,reviewDecision` mapped to open | merged | closed | changes_requested.
- P2-D13: worktree and branch removed with plain git only after a merged PR; `push` always `--force-with-lease`.
- P2-D14: `T3Client.find_thread(branch)` from `t3 thread list`; `start_thread` raises `ThreadBranchTaken` when the branch already has a thread.
- P2-D15: `CodeHost.find_pr(head)` via `gh pr list --head <branch> --state all --json url`; `create_draft_pr` raises `PrAlreadyExists` when `gh` reports one.
- P2-D16: `send -> SendReceipt(run_id)`; `ThreadState` gains `latest_run_id`/`active_run_id`; question text for `blocked` comes from `last_message`.

### Claude's Discretion
Plan/wave split, helper names, fixture file names, GitClient signatures beyond P2-D11..D13, error classification, shared fake/real contract suite.

### Deferred Ideas (OUT OF SCOPE)
Agent-resolved rebase conflict pipeline wiring (Phase 3); live gh and Telegram smoke; transient-vs-permanent error classes.
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| CLIENT-02 | `clients/t3.py` typed `ThreadState`, `find_thread(branch)` | Findings 1-2, 4: list has no branch; start returns before the worktree exists; no pending-question detail in CLI |
| CLIENT-03 | `clients/github.py` create draft PR / find PR / PR state | Finding 3: `-` is stdin, existing-PR text, state/reviewDecision values |
| CLIENT-01 | git client incl. remove worktree and branch | Finding 1: plain git removal is compatible with t3 |
| CLIENT-05, SEC-01 | typed models, redaction, fakes | Validation Architecture, Pitfalls |
</phase_requirements>

## Summary

| # | Item | Verdict |
|---|------|---------|
| 1 | P2-D13 plain git removal vs `t3 thread archive` | **Compatible. `t3 thread archive` does not exist in 0.1.7** (CONTEXT's `list\|start\|send\|show` is right). Archive is a server command that only sets `archivedAt`; it never reads or needs the worktree. Nothing to call; the thread record keeps a stale `worktreePath` and stays in `thread list` forever. |
| 2 | P2-D14 thread replay safety | **CONTEXT assumption is wrong on two counts.** (a) `thread list --json` items carry NO `branch` (also no `worktreePath`, `archived`, `activeRunId`, `pendingRequestCount`); `find_thread` needs `list` + `show` per thread. (b) `thread start` on a taken branch does NOT fail: it returns exit 0 with a NEW threadId; the worktree is created in the background and that run later fails. `resumed` does not exist in the CLI output. |
| 3 | P2-D7/D15 gh | `--body-file -` reads stdin (help text, VERIFIED; stdin path not executed). Existing-PR text and exit 1 are source-CITED, not run. `pr list --head` and `pr view` shapes VERIFIED on a public repo. Existing-PR check covers OPEN PRs only. |
| 4 | P2-D16 pending question text | **Not available through any 0.1.7 CLI command.** `show --json` carries only `pendingRequestCount`. `last_message` is a best effort and may not contain the question. |
| + | Evidence correction | `thread start --json` prints `{threadId, projectId, runId}` (CLI re-decodes the tool result with a 3-field schema), not `{threadId, projection, resumed, sequence}`. `runId` is nullable. This helps P2-D16 (first run id is available). |

**Primary recommendation:** keep the P2-D14/D15 client surface but implement `find_thread` as list-then-show with a bounded scan, make `start_thread` call it first and raise `ThreadBranchTaken`, parse `start` output as `{threadId, runId?}`, make `ThreadState.branch`/`worktree_path` optional, and treat plain-git cleanup as idempotent and independent of t3.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Thread/PR/chat vendor argv + JSON parsing | `clients/*` | none | P2-D17: vendor shapes stop at the client |
| Status meaning (blocked, retry, cleanup timing) | core (`lifecycle`, Phase 3 executors) | none | client holds only translation |
| Worktree/branch removal | `clients/git.py` | Phase 3 `done` handler decides when | plain git, independent of t3 |
| Replay-safety lookups (`find_thread`, `find_pr`) | clients provide | Phase 3 executors call before create | P2-D14/D15 |

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| `t3` in `factory` container | T3Client, smoke | yes | `t3 v0.1.7` (`docker exec factory t3 --version`) | host has no `t3`; stub executables in unit tests |
| `gh` on host | gh probes | yes | 2.103.3 (2026-10-26), authenticated | n/a |
| `gh` in `factory` container | GitHubClient at runtime | yes | 2.103.3 (`/usr/bin/gh`), `gh auth status` exit 0 | `GH_TOKEN` env is unset in the container; auth comes from `gh`'s own stored login, so the P2-D07 "token from container env" statement does not match the current container (see Open Q3) |
| `git` host / container | GitClient | yes | 2.43.0 / 2.39.5 | none |
| `TELEGRAM_BOT_TOKEN` in container | TelegramClient | no (unset) | n/a | only needed for the deferred live smoke |

## Findings

### Finding 1 - P2-D13: t3 archive vs plain git removal

Evidence (all t3 source lines are from the bundled JS inside `/home/factory/.t3/runtime/versions/0.1.7/t3`, extracted with `docker cp` and `grep -a -n`; line numbers are of that binary):

- `docker exec factory t3 thread --help` lists exactly `list`, `start`, `send`, `show`. `t3 project --help`: `add`, `remove`, `rename`. [VERIFIED: command output 2026-11-09] There is no `thread archive`, `thread delete` or `worktree` subcommand.
- Archive exists only as a server orchestration command and RPC (`"thread/archive"`, bundle line 853653; `thread.archive` handler line 919361). The state change is verbatim: `case "thread.archive": return { ...thread, archivedAt: now$26, titleRegeneration: null, guestShare: null, pullRequests: ..., updatedAt: now$26 }`. Side effects (lines ~919705-919850): cancel queued/preparing runs, detach provider sessions, revoke MCP credential. No filesystem or worktree access. [VERIFIED: bundle lines 919361-919370, 919705-919730]
- `thread show` is a pure projection read (`threadDetail`, line 980040+): it reports `branch: projection.thread.branch, worktreePath: projection.thread.worktreePath` from the DB and does no filesystem check, so a removed worktree does not make `show` or `list` fail. [VERIFIED: bundle lines 980040-980110; not exercised against a removed worktree]
- t3 has its own optional worktree cleaner (`storageCleanup`: `worktreeAfterDays`, `worktreeSettledAfterDays`, `worktreeOnMerge`, `worktreeOnDelete`). Defaults verbatim: `worktreeAfterDays: null, worktreeSettledAfterDays: null, worktreeOnMerge: false, worktreeOnDelete: false` (bundle lines 729479-729482). The container's `settings.json` has no `storageCleanup`/`worktree` key (grep returned nothing), so the cleaner is off. [VERIFIED: bundle 729479-729482; `docker exec factory grep -i -E "storageCleanup|worktree" settings.json` empty]
- `thread list` only returns active (non-archived) threads: `orchestrator.getShellSnapshot({ location: "active", ... })` (bundle line 927880). Since the CLI cannot archive, finished threads stay listed forever. [VERIFIED: bundle 927879-927881]
- t3 creates the worktree from the target checkout's repo (`git.createWorktree({ cwd: project.workspaceRoot, ... })`, line 932570) and names the directory from the branch with `/` replaced by `-`, hashed if over 40 chars (line 732505). The spike confirms: branch `cf/spike-1` lives at `/home/factory/.t3/worktrees/spike/cf-spike-1`, and `git worktree list` in the checkout shows it. [VERIFIED: `docker exec factory` probe]

Conclusion: plain git removal does not conflict with t3. No t3 call is needed or possible at cleanup. The thread record goes stale (harmless). The only interaction is the optional t3 cleaner: if an operator ever enables it, t3 may delete the worktree first, so the git cleanup must treat "already gone" as success.

Order matters for git itself: `git worktree remove --force <path>` first, then `git branch -D cf/<task>` (a branch checked out in a worktree cannot be deleted), run with `cwd` = target checkout. [ASSUMED: standard git behavior, to be proven by the real-repo test]

### Finding 2 - P2-D14: thread list shape, start on a taken branch

**`thread list --json` shape** (real run, `docker exec factory t3 thread list --project=/factory/repos/spike --json`, exit 0): an array of items with exactly these keys:
`threadId, projectId, title, link, createdBy, creationSource, status, latestRunId, providerInstanceId, model, runtimeMode, interactionMode, linkedPullRequest, pullRequests, settled, settledAt, snoozed, snoozedUntil, parentThreadId, relationshipToParent, itemCount, createdAt, updatedAt`.
Source schema `OrchestratorMcpThreadListItem` (bundle 620666-620690) matches. **There is no `branch`, `worktreePath`, `archived`, `activeRunId` or `pendingRequestCount`.** Those exist only in `thread show` (`OrchestratorMcpThreadDetail`). [VERIFIED: real output + bundle]

Other list facts:
- Scope to one project with `--project=<id or any path inside the project>`; default is `.` relative to the CLI cwd, so the client must always pass it. Unknown project: stderr `No T3 Code project matches '/nonexistent'. Pass a project id or a path inside a project.`, exit 1. [VERIFIED: command run]
- Order newest first (sorted by `updatedAt` desc). Paged internally 100 at a time; the CLI collects all pages. Subagent threads are excluded (`includeSubagents: false`). [VERIFIED: bundle 939500-939520, 927885]
- List `status` is `shell.activityRunStatus ?? shell.status` while show's is `active?.status ?? latest?.status ?? "idle"` (bundle 980040+); do not map `ThreadState` from list items. [VERIFIED: bundle]
- `threadId` of a CLI-launched thread has the form `mcp:<uuid>` (colon inside; run ids look like `run:thread:mcp%3A<uuid>:ordinal:3`). Fine as an argv element; do not parse it. [VERIFIED: real output]

**`thread show --json` shape** (real, spike thread): `{"thread": {...}, "messages": [{role, runId, text}]}`; thread keys: `threadId, projectId, title, link, createdBy, creationSource, status, latestRunId, activeRunId, providerInstanceId, model, runtimeMode, interactionMode, linkedPullRequest, pullRequests, titleRegeneration, branch, worktreePath, parentThreadId, relationshipToParent, runCount, itemCount, pendingRequestCount, archived, settled, settledAt, snoozed, snoozedUntil, createdAt, updatedAt`. Observed `branch "cf/spike-1"`, `pendingRequestCount 0`, `archived false`, `activeRunId null`. `--messages` default is 10 (bundle line 284: `withDefault(10)`); `messages` only contains `user_message`/`assistant_message` items (line 91), oldest first, and the last element is the latest. [VERIFIED]

**`thread start` on a taken branch** - cannot be run (paid agent run), settled by source, so **UNVERIFIED by execution, HIGH confidence by source**:
1. CLI `start` calls MCP tool `t3_thread_launch` with `workspaceStrategy: {type:"worktree", baseRef, branch}`; no `clientRequestId` is sent (bundle 939529-939545), so the server mints a fresh command/thread id every call (`newCommandId()`, bundle 981724). The server's idempotent replay (`replaying`, `resumed`) only triggers with a `clientRequestId`, which the CLI never sends. So running `start` twice always makes two threads.
2. The server pre-check for an existing branch (`Branch '...' already exists ... Choose a different branch name`, bundle 983330) is only in the in-thread worktree-handoff tool, not in launch. Launch only runs `checkWorktreeBase` (base ref must resolve: error `... No thread was created. ...`).
3. The worktree is created in a background fiber (`schedulePreparation` -> `prepareInBackground`, bundle 932700+). `git.createWorktree` begins with `createBranchAt(...)` which fails when the branch exists (t3's own pattern list recognises git's `a branch named .+ already exists` and `is already (?:used by worktree at|checked out at)`, bundle 730166-730167). The failure goes to `failPreparedRun` -> `prepared-run.fail` with `class: "validation_error", retryable: false`.
4. Net behavior: `start` prints the new `threadId` and exits 0; shortly after, `show` reports status `failed` (run failed) with `branch: null`, `worktreePath: null` on the new thread. The original thread/branch is untouched (the failing step is before the cleanup `onError` that deletes the new branch, and that cleanup would only touch the branch it just created).
5. Window right after a successful `start`: the thread exists with status `preparing`/`queued` and `branch`/`worktreePath` still `null` until the background step records them (`thread.metadata.update`, bundle 932590). With `--branch` set no temp-branch rename happens (rename only runs for temporary branch names).

Recommended operator probe to turn (4) into VERIFIED (costs one failed run, no model tokens spent because preparation fails before the agent starts): in a throwaway project, `git branch cf/x` in the checkout, then `t3 thread start <checkout> "hi" --worktree=main --branch=cf/x --json`, then `t3 thread show <id> --json --messages 1`. Expected per source: exit 0 from start, show status `failed`, branch null.

Consequence for the client:
- `ThreadBranchTaken` cannot come from `start`'s exit code or stderr. The client must raise it itself from a `find_thread` pre-check (and Phase 3 still calls `find_thread` first to re-attach).
- A leftover local branch with no thread (cleanup interrupted, or operator-created) yields a failed run at start, not an error. Phase 3 treats a `failed` thread whose `last_message`/state shows no worktree as `blocked`; the git client's cleanup order (worktree, then branch) keeps this from happening after normal cleanup.

### Finding 3 - P2-D7/D15: gh

- Versions: host and container both `gh version 2.103.3 (2026-10-26)`. [VERIFIED]
- `gh pr create --help` (host, run) lists: `-F, --body-file file  Read body text from file (use "-" to read from standard input)`, `-d, --draft`, `-B, --base`, `-H, --head`, `-t/--title`, `--dry-run`. Description: "Upon success, the URL of the created pull request will be printed." and "Use `--head` to explicitly skip any forking or pushing behavior." [VERIFIED: help output]. Source confirms `opts.Body, opts.BodyDir, err = cmdutil.ReadMarkdownBodyFile(bodyFile, opts.IO.In)` [CITED: github.com/cli/cli pkg/cmd/pr/create/create.go]. I did not execute the stdin path (a dry-run needs a repo with a remote and may push; blocked/avoided). The first `publish_pr` run, or the deferred live smoke, exercises it.
- Success stdout is the PR URL; progress text ("Creating draft pull request ...") goes to stderr when not a TTY. Parse the last non-empty stdout line and validate it as `https://<host>/<owner>/<repo>/pull/<n>`. [CITED: help text; stderr split ASSUMED]
- **Already-exists**: in `createRun`, after resolving refs, `gh` looks up existing PRs with `States: []string{"OPEN"}` and returns a plain error: `fmt.Errorf("a pull request for branch %q into branch %q already exists:\n%s", ctx.PRRefs.QualifiedHeadRef(), ctx.PRRefs.BaseRef(), existingPR.URL)`. [CITED: create.go, fetched 2026-11-09]. No special exit code in that code path, so a plain error means exit 1 with that text on stderr [CITED/ASSUMED: gh main maps returned errors to exit 1; not run]. Consequences: (a) the check is OPEN-only, so after a CLOSED or MERGED PR for the same head, `gh pr create` happily makes a new one - which is why `find_pr` must use `--state all` and Phase 3 must treat a found closed PR deliberately; (b) match on the substring `already exists:` plus a URL regex on the same stderr, and put the existing URL into `PrAlreadyExists`.
- `gh pr list --head <branch> --state all --json url` (run against `cli/cli`): a JSON array, `[{"url":"https://github.com/cli/cli/pull/14885"},...]`; no match prints `[]` with exit 0. [VERIFIED] `--head` matches the head branch name only, not the owner, so a fork PR with the same branch name also matches (irrelevant for `cf/<task>` in a single-writer repo; keep the branch names unique). Add `--limit` is unnecessary (default 30); take the first element, newest first [ASSUMED order].
- `gh pr view <url> --json state,reviewDecision,...` (run, four real PRs): keys are emitted alphabetically; examples verbatim:
  - draft open: `{"isDraft":true,"mergedAt":null,"reviewDecision":"REVIEW_REQUIRED","state":"OPEN",...}`
  - open, changes requested: `{"isDraft":false,"mergedAt":null,"reviewDecision":"CHANGES_REQUESTED","state":"OPEN",...}`
  - closed unmerged: `{"isDraft":false,"mergedAt":null,"reviewDecision":"REVIEW_REQUIRED","state":"CLOSED",...}`
  - merged, no branch protection: `{"isDraft":false,"mergedAt":"2019-10-04T16:01:04Z","reviewDecision":"","state":"MERGED",...}`
  Observed `state` values: `OPEN`, `MERGED`, `CLOSED`. Observed `reviewDecision` values: `""`, `REVIEW_REQUIRED`, `APPROVED`, `CHANGES_REQUESTED`. A draft PR is `state: "OPEN"` with `isDraft: true`. A merged/closed PR keeps its last `reviewDecision`, so the mapping must test `state` first, then `reviewDecision == "CHANGES_REQUESTED"` only while OPEN (as P2-D07 already says). [VERIFIED]
- Unknown PR: stderr `GraphQL: Could not resolve to a PullRequest with the number of 99999999. (repository.pullRequest)`, exit 1. Run outside a git repo with a non-URL arg: `failed to run git: fatal: not a git repository ...`. With a full PR URL, `gh` does not need the cwd to be the repo, but P2-D07's cwd=checkout stays right for `create`/`list` which infer the repo. [VERIFIED]
- Auth: container has `gh auth status` exit 0 and no `GH_TOKEN` env; the host login is keyring-based. [VERIFIED]

### Finding 4 - P2-D16: pending question text

- `thread show` text mode prints only `Waiting for N answer(s).` when `pendingRequestCount > 0` (bundle 939605 and line 306 of the CLI chunk); JSON mode carries the same count in `thread.pendingRequestCount` and nothing else about the request. [VERIFIED: bundle]
- The detail does exist server-side as `user_input_request` / `approval_request` turn items (bundle 605972-605973, 692924) readable through the MCP tool `t3_thread_read` with `view: "activity"`, but the CLI only ever reads `view: "messages"` and filters to `user_message`/`assistant_message` (`readLatestMessages`, bundle 939366-939402). No CLI flag exposes it. [VERIFIED: bundle]
- `thread start --wait` / `send --wait` exit 2 with `Thread <id> is waiting for an answer. Open it in T3 Code to respond.`, which names the thread but not the question. Not usable (never pass `--wait`).
- Conclusion: `last_message` (latest user or assistant message) is best-effort. When the agent asked its question as a request rather than as message text, `last_message` will not contain it. The alert should say "waiting for an answer" and carry the `thread.link` URL (present in both `show` and `list` JSON, e.g. `https://app.t3.codes/threads/<env>/<id>`) so the human can open it. Parsing `link` into `ThreadState` is an optional addition; flagged for the planner (not a locked decision).

### Other CLI landmines found

- `start --json` stdout shape (source, not run): CLI decodes the tool result with `ThreadLaunchResult = Struct({ threadId: ThreadId, projectId: ProjectId, runId: NullOr(RunId) })` (bundle 939255-939259) and prints the decoded value, so `{"threadId":..,"projectId":..,"runId":..|null}`. The 02-CONTEXT Evidence line "prints `{threadId, projection, resumed, sequence?}`" describes the internal RPC result, not the CLI output. Parse `threadId` (required) and `runId` (optional/null), ignore unknown keys.
- `send --json` prints the decoded `OrchestratorMcpThreadSendResult`: `threadId, link?, messageId, runId, taskId?, status, delivery` with `delivery` one of `started|queued|steered|restarted` (bundle 620800-620812). `runId` is non-null. [VERIFIED: bundle; not run]
- Failure texts for fixtures (stderr, exit 1): `No running T3 Code server uses <baseDir>. Start T3 Code, then retry.` (server down), `Could not reach the T3 Code server at <origin>. ...`, `The message is empty.`, `Thread nope was not found.` (send, run), `Thread nope is no longer available.` (show, run), `No T3 Code project matches '<x>'...` (list/start, run). [VERIFIED]
- `thread start` model: if the project has no default model and no `--provider/--model` is passed the server fails with `Pass modelSelection: the project has no default model...` (bundle ~981770). `AgentChoice` is therefore not optional unless the project has a default; `init` could set a project default model, or `ThreadSpec.agent` must be provided. [VERIFIED: bundle; the spike thread model is `claudeAgent`/`claude-sonnet-5-5`; `--provider` takes the provider instance id like `claudeAgent`]
- Base ref: `--worktree=<base_ref>` must resolve in the target checkout (local ref; CLI never passes `startFromOrigin`, so origin is not fetched). A missing ref fails the `start` call itself with "No thread was created." [VERIFIED: bundle 981750+]
- `show --messages=0` returns no messages in text mode (run); JSON `messages` should be `[]`. Use `--messages=1` as decided.
- All thread subcommands need the t3 server running (`ThreadServerNotRunningError`). `init` already needs it for `project add`.

## Standard Stack

No new dependencies (L15, "No new dependencies"): stdlib `subprocess` via `process.run`, `urllib.request`, pydantic + pyyaml already present. Nothing to install, so no Package Legitimacy Audit applies. `t3 0.1.7` and `gh 2.103.3` are existing environment tools, not installed by this phase.

## Recommended client behavior (consistent with CONTEXT)

**T3Client (`clients/t3.py`)**
- `start_thread(checkout, message, spec)`: argv as in P2-D06. First call `find_thread(spec.branch)`; if found raise `ThreadBranchTaken` (carry the existing id). Parse stdout JSON into a private pydantic model `{threadId: str, runId: str | None = None}` with `extra="ignore"`; return the id (and first run id per P2-D16). Non-JSON or missing `threadId` -> `AgentIDEError`.
- `find_thread(branch)`: `t3 thread list --project=<checkout> --json`, then `t3 thread show <id> --json --messages=0|1` for each item newest-first until `thread.branch == branch` (stop early). Raise nothing for no match (`None`). Bound the scan (e.g. 50 newest) and log the scan size; threads cannot be archived by CLI so the list only grows (record as tech debt if it becomes slow). Open Q1 covers the seconds-long window where `branch` is still `null`.
- `show(thread_id)`: `ThreadState` per P2-D06, using `thread.status`, `pendingRequestCount`, `activeRunId`, `latestRunId`, `updatedAt`. Make `branch` and `worktree_path` `str | None` (null until the background preparation records them). Unknown `status` -> `AgentIDEError` as decided. `last_message` = text of `messages[-1]` or `None`.
- `send`: `SendReceipt(run_id=runId)`; log `delivery` and drop it.
- Error mapping by stderr substring and exit 1: `no longer available`/`was not found` -> thread-missing error; `No running T3 Code server`/`Could not reach` -> server-down error (transient candidate); `ProjectAlreadyExistsError` stays success for `ensure_project`.
- Always pass explicit `--project=` for list; `--flag=value` form everywhere.

**GitHubClient**
- `create_draft_pr`: argv as P2-D07, body via `stdin_text`; on exit != 0 and stderr matching `already exists:` raise `PrAlreadyExists` (extract the URL from the same stderr with a URL regex); other failures -> `CodeHostError` with redacted detail. Stdout validated as a PR URL.
- `find_pr(head)`: `gh pr list --head <branch> --state all --json url`; parse a JSON array of `{url}`; `[]` -> `None`.
- `pr_state(url)`: `gh pr view <url> --json state,reviewDecision`; the `state` mapping `OPEN->open (or changes_requested)`, `MERGED->merged`, `CLOSED->closed`; any other `state` value -> `CodeHostError` (no default).

**GitClient cleanup (P2-D13)**: `remove_worktree` and `delete_branch` idempotent (path missing, branch missing, or t3 already removed -> success); worktree first, branch second; remote branch delete tolerates "remote ref does not exist".

**Contradictions with CONTEXT.md to correct (docs/decision log L23 entry and Evidence):**
1. P2-D14 premise "`thread list --json` carries the branch" is false; "the ASSUMPTION is that start fails" is false.
2. P2-D13 "`t3 thread archive`": the command does not exist; drop it from the decision text.
3. Evidence line on `start --json` output shape (`resumed`, `projection`) is not what the CLI prints; `P2-D16` already allows `run_id | None` and now has a real source for it.
4. P2-D06 `ThreadState.branch`/`worktree_path` are nullable in practice.
5. P2-D07 "token `GH_TOKEN` from the container env": container has no `GH_TOKEN`; gh is already logged in. The client should pass `GH_TOKEN` only when configured and otherwise inherit `gh`'s own auth (env replaced by `process.run` means `HOME` must be passed so `gh` finds `~/.config/gh`). See Open Q3.

## Open / Unverified

1. **Branch-null window after `start`.** For a few seconds after a successful `start`, `show` reports `branch: null`. A crash plus restart inside that window makes `find_thread(branch)` miss the thread and a second `start` then spawns a failed duplicate (harmless but noisy). Recommendation: Phase 3 sets `ThreadSpec.title` to start with the branch (e.g. `cf/<task>: <stage>`), and `find_thread` also accepts a thread whose `branch is None` and whose list `title` startswith the branch. ASSUMPTION; planner/operator to confirm the title convention. Probe to measure the window: after an operator-run smoke `start`, poll `show` until `branch` is non-null and note the elapsed time.
2. **`start` on taken branch.** Source-derived only (Finding 2). Operator probe given above.
3. **gh auth in the container.** `GH_TOKEN` unset, `gh auth status` exit 0. Operator should state whether production passes `GH_TOKEN` (L10 says secrets arrive at container start) or relies on the stored login. Affects only the `env` the client builds, plus `HOME`.
4. **`gh pr create` stdin and "already exists" exit code** are cited from source/help, not executed (live gh smoke is deferred by the operator). Record a real fixture on first live use; tech debt `2026-11-06-gh-telegram-live-smoke-deferred` covers it.
5. **`thread show` after worktree removal.** Source says no filesystem read; not run against a removed worktree. Cheap to check in the opt-in smoke after `git worktree remove`.
6. **Telegram API behavior** was out of scope here.

## Validation Architecture

Nyquist: every client contract is proven at the real subprocess boundary (stub executables from `tests/stubs.py`) or against real temp git repos; vendor reality is captured once in fixtures and the opt-in smoke re-checks it.

### Test Framework
| Property | Value |
|----------|-------|
| Framework | pytest (existing), `--strict-markers`, `-m 'not smoke'` default (`pyproject.toml:73-74`) |
| Config file | `/home/kb/Documents/workspace/mad_devs/code-factory/pyproject.toml` |
| Quick run command | `uv run pytest -q tests/test_<client>.py` |
| Full suite command | `make verify` |
| Opt-in | `make smoke` (`uv run pytest -m smoke`), T3 only, inside the container |

### Phase Requirements -> Test Map
| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| CLIENT-02 | status mapping per fixture (idle/busy/waiting/failed, unknown -> error) | unit via stub `t3` | `uv run pytest -q tests/test_t3_client.py` | no, Wave 0 |
| CLIENT-02 | `find_thread` list-then-show, miss -> `None`, branch-null thread skipped | unit via stub (multi-call stub) | same | no, Wave 0 |
| CLIENT-02 | `start_thread` parses `{threadId, runId}`, raises `ThreadBranchTaken` when `find_thread` hits | unit via stub | same | no, Wave 0 |
| CLIENT-02 | error text mapping (not found, server down, project missing) | unit via stub stderr+exit 1 | same | no, Wave 0 |
| CLIENT-03 | create: argv, body on stdin, URL validated; already-exists stderr -> `PrAlreadyExists` | unit via stub `gh` | `uv run pytest -q tests/test_github_client.py` | no, Wave 0 |
| CLIENT-03 | `find_pr` `[]` -> None; state/reviewDecision mapping table (4 recorded + unknown state -> error) | unit via stub | same | no, Wave 0 |
| CLIENT-01 | rebase clean/conflict/continue/abort, push lease, remove worktree+branch idempotent, `commit_leftovers` | real temp git repos | `uv run pytest -q tests/test_git_client.py` | no, Wave 0 |
| CLIENT-04 | POST body, token not in errors | local `http.server` on 127.0.0.1 | `uv run pytest -q tests/test_telegram_client.py` | no, Wave 0 |
| SEC-01 | injected token absent from exception str, log records, task store, per client | unit per client | each client test file | no, Wave 0 |
| CLIENT-05 | fake and real satisfy the same port contract | shared contract suite parameterised over `[fake, real-with-stub]` | `uv run pytest -q tests/test_ports_contract.py` | no, Wave 0 |
| smoke | real T3: ensure project, start, show until not busy, remove project; also `find_thread` finds it by branch, and `branch` becomes non-null | smoke (operator) | `make smoke` | no, Wave 0 |

### Sampling Rate
- Per task commit: the client's own test file.
- Per wave merge: `make verify`.
- Phase gate: `make verify` green; operator runs `make smoke` once.

### Wave 0 Gaps - fixtures to record
All under `tests/fixtures/`; trimmed to the keys the parser uses plus a few extras to prove `extra="ignore"`; replace uuids/env ids/paths with fixed placeholders; no tokens exist in any of these outputs.

| Fixture file | Exact command that produces it | Status |
|--------------|-------------------------------|--------|
| `t3/thread_list.json` | `docker exec factory t3 thread list --project=/factory/repos/spike --json` | real, recorded 2026-11-09 (one item; shape above) |
| `t3/thread_show_idle.json` | `docker exec factory t3 thread show <spike-id> --json --messages=1` | real (spike thread, status `completed`, `activeRunId` null, branch `cf/spike-1`); trim message `text` to one line |
| `t3/thread_show_busy.json`, `_waiting.json`, `_failed.json`, `_preparing_null_branch.json` | hand-edit `thread_show_idle.json` (`status`, `activeRunId`, `pendingRequestCount`, `branch/worktreePath: null`); mark in the file name or a README as derived, not recorded | derived; replace with recorded ones from the smoke run when available |
| `t3/thread_start.json` | `docker exec factory t3 thread start <checkout> - --title=T --json` (operator, smoke) | source-derived `{"threadId":"mcp:...","projectId":"...","runId":"run:..."}`; re-record in smoke |
| `t3/thread_send.json` | `docker exec factory t3 thread send <id> - --json` (operator) | source-derived `{threadId, messageId, runId, status, delivery}` |
| `t3/err_thread_not_found.txt` | `docker exec factory t3 thread show nope --json` -> `Thread nope is no longer available.` exit 1 | real |
| `t3/err_send_not_found.txt` | `echo hi \| docker exec -i factory t3 thread send nope - --json` -> `Thread nope was not found.` exit 1 | real |
| `t3/err_project_missing.txt` | `docker exec factory t3 thread list --project=/nonexistent --json` -> `No T3 Code project matches '/nonexistent'. Pass a project id or a path inside a project.` exit 1 | real |
| `t3/err_project_exists.txt` | `t3 project add <path>` twice -> stderr `ProjectAlreadyExistsError: An active project already exists for '<path>'.` exit 1 | recorded 2026-11-06 per CONTEXT |
| `gh/pr_view_open_draft.json` | `gh pr view https://github.com/cli/cli/pull/14927 --json state,reviewDecision,url,isDraft,mergedAt` | real, 2026-11-09 |
| `gh/pr_view_changes_requested.json` | same with `.../pull/13982` | real |
| `gh/pr_view_closed.json` | same with `.../pull/14974` | real |
| `gh/pr_view_merged.json` | same with `.../pull/1` | real (`reviewDecision ""`) |
| `gh/pr_list_hit.json`, `gh/pr_list_empty.json` | `gh pr list --repo cli/cli --head trunk --state all --json url --limit 2`; `--head no-such-branch-xyz` -> `[]` | real |
| `gh/err_pr_not_found.txt` | `gh pr view https://github.com/cli/cli/pull/99999999 --json state` -> `GraphQL: Could not resolve to a PullRequest with the number of 99999999. (repository.pullRequest)` exit 1 | real |
| `gh/err_pr_exists.txt` | `a pull request for branch "cf/x" into branch "main" already exists:\nhttps://github.com/o/r/pull/7` exit 1 | source-derived (cited); replace on first live use |
| `gh/pr_create_ok.txt` | `https://github.com/o/r/pull/7\n` on stdout, progress lines on stderr | source/help-derived |

Other Wave 0 items: `tests/fakes.py` (P2-D03), `tests/test_ports_contract.py`, temp-repo helper for git tests (a bare `origin` + clone + worktree via `git worktree add`), a multi-call stub helper (the existing `make_stub` returns one fixed stdout; `find_thread` needs `list` then `show` per id, so extend `tests/stubs.py` with a stub that dispatches on argv, e.g. a script that `case`-matches `$2 $3` and cats files from the fixtures directory).

Smoke (opt-in, container): ensure throwaway project; `find_thread("cf/smoke-x")` returns `None`; `start_thread`; poll `show` (bounded) until `branch` and `worktree_path` are non-null and status is not busy; `find_thread` now returns the id; `git worktree remove --force` + `branch -D` on the target checkout, then `show` still works (closes Open Q5); remove project `--force`. Optionally, before cleanup, add a second `start` on the same branch to settle Open Q2 (costs a failed run only).

## Security Domain

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V5 Input Validation | yes | parse every vendor JSON/stdout into typed pydantic models at the client edge; validate PR URL with a regex; ids pass as argv elements, never through a shell |
| V7 Error handling / logging | yes | `redact()` on every stderr/exception/log line; log program basename, exit code, duration only; never message text or PR body |
| V6 Cryptography | no | tokens are env-passed secrets, no crypto code |
| V2/V3/V4 | no | CLI tool, no sessions or access control here |

| Threat | STRIDE | Mitigation |
|--------|--------|------------|
| Token in subprocess stderr or exception (`gh` auth errors, Telegram URL) | Information disclosure | `redact(text, secrets)` before raising/logging; `NotifierError` built without URL |
| Argument injection via branch/title (`--title -x`) | Tampering | `--flag=value` form; refs validated by caller; t3 itself rejects ref names starting with `-` |
| Message text on argv visible in `ps` | Information disclosure | message through stdin (`-`), PR body through stdin |
| Env leakage into children | Information disclosure | `process.run` replaces env; pass only `PATH`, `HOME`, and the one token per client |

## Pitfalls

1. Do not trust `thread list` for anything but ids/titles; branch, worktree, pending count, active run need `show`.
2. `start` exit 0 is not "worktree ready". The thread is `preparing` and `branch`/`worktree_path` are null; a taken branch, bad base ref after the pre-check, or a setup-script failure shows up later as `failed`.
3. Never expect `ThreadBranchTaken` or `resumed` from t3 output; the client derives replay safety from `find_thread`.
4. `gh pr create` will not complain about an existing CLOSED/MERGED PR for the same head; only OPEN counts. `find_pr` uses `--state all`; Phase 3 decides what a closed one means.
5. Check `state` before `reviewDecision`; a MERGED PR can still carry `CHANGES_REQUESTED` or `REVIEW_REQUIRED`.
6. Empty `reviewDecision` is a valid value (repo without required reviews), not a shape error.
7. t3 thread ids contain `:`; do not split or regex them. Run ids contain `%3A`.
8. Cleanup order: `git worktree remove --force` before `git branch -D`; both idempotent; run from the target checkout; t3's own cleaner is off by default but would race the runner if enabled.
9. `process.run` replaces the env: `gh` needs `HOME` (or `GH_TOKEN`), `t3` needs `HOME` (it reads `~/.t3`); a stub test with a minimal env will pass while the container run fails, so keep one test asserting the env the client builds.
10. `show --messages` default is 10; always pass `--messages=1` (or `0`) or pay for 10 full texts per poll.
11. The t3 server must be running for every `thread`/`project` command; map "No running T3 Code server" to a server-down error that Phase 3 can treat as transient.
12. Fixture honesty: label derived fixtures as derived; replace with recorded ones from the smoke run so the contract does not drift silently.

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | `git worktree remove` then `git branch -D` order is required and idempotent handling covers "already gone" | Finding 1 | cleanup could error on already-removed state; covered by real-repo test |
| A2 | gh maps a returned `createRun` error to exit 1 and writes it to stderr | Finding 3 | `PrAlreadyExists` detection should key on stderr text, not only exit code (recommended anyway) |
| A3 | `gh pr create` stdout is only the URL; progress is stderr | Finding 3 | URL parse should take the last non-empty stdout line and validate |
| A4 | `gh pr list` returns newest first | Finding 3 | with `cf/<task>` unique branches one hit is expected anyway |
| A5 | `start` on a taken branch yields exit 0 + failed run (source-derived, not executed) | Finding 2 | if `start` actually fails synchronously, `ThreadBranchTaken` can additionally be raised from stderr; the find-first design still works |
| A6 | Title-prefix match for the branch-null window | Open Q1 | needs operator confirmation of the title convention |

## Sources

### Primary (HIGH confidence)
- `docker exec factory t3 --help`, `thread --help`, `thread list|start|send|show --help`, `project --help|add --help|remove --help` (2026-11-09).
- `docker exec factory t3 thread list|show ...` real runs on the spike project/thread (2026-11-09).
- t3 0.1.7 bundled source, `/home/factory/.t3/runtime/versions/0.1.7/t3` (CLI `thread` section lines ~939130-939620; schemas 620640-620830; launch service 932500-932900; MCP launch 981700-981800; list service 981238-981262; git createWorktree 732490-732560; archive handler 919361, 919705).
- `gh --version`, `gh pr create --help`, read-only `gh pr list|view` against `cli/cli` (2026-11-09).

### Secondary (MEDIUM confidence)
- github.com/cli/cli `pkg/cmd/pr/create/create.go` (fetched 2026-11-09): existing-PR error text and OPEN-only lookup; `ReadMarkdownBodyFile(bodyFile, opts.IO.In)`.

### Tertiary (LOW confidence)
- None beyond the `[ASSUMED]` rows above.

## Metadata

**Confidence breakdown:**
- t3 shapes and list/show: HIGH (real runs + source)
- t3 `start` behavior on taken branch and start output: MEDIUM (source only, paid probe avoided)
- gh shapes: HIGH; gh create stdin and already-exists exit code: MEDIUM (cited, not run)
- Pitfalls: HIGH where sourced, MEDIUM otherwise

**Research date:** 2026-11-09
**Valid until:** until `t3` is upgraded from 0.1.7 (fast-moving; re-run the list/show/start probes after any `t3 update`) or 30 days for `gh`.
