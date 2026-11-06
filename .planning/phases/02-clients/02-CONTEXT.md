# Phase 2: Clients - Context

**Gathered:** 2026-11-06
**Status:** Ready for planning
**Source:** design `docs/design/v0.md` §3, §4, §8, §9, §11-§13 (approved), decisions L01-L17 (locked), operator answers 2026-11-06, real CLI probes listed under Evidence. No discuss-phase interview: design is locked. P2-D01..P2-D10 close Phase 2 gaps; operator-confirmed at plan review (2026-11-06, together with A3 and the token wiring deferral), then they are logged as one `## L18 — M2 gap resolutions` entry in the last plan.

<domain>
## Phase Boundary

M2 of design v0 §14: typed clients for git, T3, GitHub, Telegram under `src/code_factory/clients/`, fakes for the agent-facing ones, secret redaction, import contracts, and `init` creating the T3 project (O10, L17).

In scope: CLIENT-01..05, ARCH-03, SEC-01; `init --checkout` + T3 project creation (L17); ARCH-02 re-scoped (P2-D08); opt-in T3 smoke.

Out of scope (Phase 3+): tick wiring, reconcile, leases, backoff, budgets, reports, prompts, publish flow, alert dedup, ESTOP, debt feeder, Codex verifier (O9). Live gh and Telegram smoke runs are deferred by the operator (tech debt `2026-11-06-gh-telegram-live-smoke-deferred`).
</domain>

<decisions>
## Implementation Decisions

### Locked (cite, do not re-decide)
- L01 stdlib-first Python 3.14, mypy strict, import-linter. L03 runner is the only writer of task state. L08 one T3 thread per task. L10 secrets passed at container start, never in task store, prompts or logs. L12 review via GitHub draft PRs. L13 task store outside the target repo. L15 pydantic + pyyaml are the only runtime deps. L16 M1 gap resolutions.
- **L17 (operator, 2026-11-06): `code-factory init` creates the T3 project for the target checkout (O10).**
- Operator 2026-11-06: no live gh smoke and no live Telegram smoke in Phase 2; clients, fakes and redaction tests ship now, live runs are debt with a trigger.
- No new dependencies: subprocess (git, t3, gh) and `urllib.request` (Telegram) from stdlib.

### Gap resolutions (confirmed by the operator 2026-11-06)
- **P2-D01 Project reference:** `init --target <repo_url> --checkout <path>`; `--checkout` required from Phase 2. `init` calls `T3Client.ensure_project(checkout)` (`t3 project add <checkout>`); `ProjectAlreadyExistsError` on stderr = success (idempotent). No `project_id` is stored: `t3 thread start` resolves a project from any path inside it (verified in the t3 0.1.7 source, `resolveProject`). `T3Config.project_id` is removed; `T3Config` keeps `provider`/`model` (optional). Order: ensure the project first, then write `factory.yaml`; any T3 failure → nothing written, exit 1. v0 §9 and §10 updated in the same change.
- **P2-D02 Client shape:** one class per client in `clients/{git,t3,github,telegram}.py`, built at the composition boundary (`cli.py`) with explicit argv prefix (`("t3",)`, `("git",)`, `("gh",)`), timeout and env. T3, GitHub and Telegram each have a `typing.Protocol` (two implementations: real + fake). Git has no fake and no protocol: tested against real temp repos (CLIENT-01).
- **P2-D03 Fakes location:** `tests/fakes.py` (prod code holds no test doubles; Phase 3 e2e tests import them from there). Fakes are in-memory, scriptable (queue of `ThreadState`s, PR states) and record calls as typed values, not mocks.
- **P2-D04 Process runner:** one cross-cutting helper `src/code_factory/process.py`: `run(argv, *, cwd, env, timeout, stdin_text=None) -> ProcessResult` (stdin=DEVNULL unless text given, `capture_output`, `text`, `check=False`), raises `ProcessTimeoutError` / `ProcessStartError` (missing binary). Clients import it; clients never import each other (ARCH-03). It holds no vendor knowledge.
- **P2-D05 Redaction:** `process.py` gets `redact(text, secrets) -> str` replacing every non-empty secret value with `***`. Every client error message and log line built from subprocess output or HTTP errors passes through it. Each client has a test that injects a known token and asserts it appears in no exception `str()`, no log record, no file under the task store (SEC-01).
- **P2-D06 T3 client (t3 0.1.7):**
  - `ensure_project(checkout) -> None`.
  - `start_thread(checkout, message, spec: ThreadSpec) -> ThreadId` via `t3 thread start <checkout> - --title=T --worktree=<base_ref> --branch=cf/<task> [--provider=P --model=M] --json`; message through stdin (`-`); parse `threadId` from the JSON. `ThreadSpec` and `AgentChoice` are frozen dataclasses in `clients/t3.py`: `ThreadSpec(title, worktree_base, branch, agent: AgentChoice | None = None)` and `AgentChoice(provider, model)`. One object carries the per-thread options (keeps the signature at 3 arguments) and the type makes "`--provider` and `--model` go together" impossible to violate, so there is no runtime pairing check. Valued flags use the `--flag=value` form (a value starting with a dash fails to parse as two arguments).
  - `send(thread_id, message) -> None` via `t3 thread send <id> - --json`.
  - `show(thread_id) -> ThreadState` via `t3 thread show <id> --json --messages 1`.
  - `ThreadState` model (in `clients/t3.py`, re-exported only as a typed result): `thread_id`, `status: ThreadStatus` (idle | busy | waiting_for_answer | failed), `last_activity: datetime` (`updatedAt`), `last_message: str | None`, `branch`, `worktree_path`.
  - Mapping, first match wins: `pendingRequestCount > 0` or run status `waiting` → waiting_for_answer; status in {failed, interrupted, cancelled, rolled_back} → failed; `activeRunId` not null or status in {preparing, queued, starting, running} → busy; status in {idle, completed} → idle. Any other status or a shape mismatch → typed `T3ProtocolError` (no default).
  - Never pass `--wait` (O7: first-run return is not completion).
- **P2-D07 GitHub client (gh CLI):** `create_draft_pr(repo_dir, *, base, head, title, body_file) -> PrRef` via `gh pr create --draft --base --head --title --body-file`; stdout is the PR URL (parse + validate). `pr_state(pr_url) -> PrState` via `gh pr view <url> --json state,reviewDecision` (only the fields the mapping uses; the recorded Evidence reply carries more and parses unchanged), mapped to open | merged | closed | changes_requested (`reviewDecision == "CHANGES_REQUESTED"` while OPEN). Token: `GH_TOKEN` from the container env, passed only through the client's env.
- **P2-D08 Import contracts:** ARCH-02 re-scoped to the pure core and store (`models`, `lifecycle`, `task_store`): no subprocess/network imports. New ARCH-03: `code_factory.clients.*` never import `lifecycle`, `tick`, `operations`, `cli` or each other; `models` and `lifecycle` never import `clients` or `process`.
- **P2-D09 Telegram client:** `send_alert(text) -> None`, POST JSON `{"chat_id", "text"}` to `https://api.telegram.org/bot<token>/sendMessage` with `urllib.request`, timeout from the client; token from env `TELEGRAM_BOT_TOKEN` (container secret), chat id from `factory.yaml` `alerts.telegram_chat_id`. HTTP and URL errors are re-raised as `TelegramError` built without the URL (the URL contains the token). Tested with a local `http.server` on 127.0.0.1 via an injectable base URL.
- **P2-D10 Smoke:** pytest marker `smoke`, deselected in `make verify`; `make smoke` runs it. Phase 2 smoke = T3 only, inside the `factory` container (`docker exec factory ...`): ensure a throwaway project, start a thread with a one-line prompt, `show` until not busy (bounded), assert a typed `ThreadState`, remove the project with `--force`. It costs one short agent run; only the operator runs it. Git needs no smoke (real repos in tests).

### Design shape
- Tests drive the real subprocess boundary: stub executables (`t3`, `gh`) written to `tmp_path` and put first on the client's argv, emitting recorded JSON fixtures from `tests/fixtures/t3/` and `tests/fixtures/gh/`; the fixtures are copies of real outputs (see Evidence), trimmed, with no secrets.
- `operations.init` takes the T3 client as an explicit collaborator; `cli.main` builds the real one. CLI tests inject a fake through the existing composition seam (planner picks the seam: e.g. a `build_operations` factory parameter), never by monkeypatching subprocess.
- Typed errors per client (`GitError`, `RebaseConflict` as a result not an error, `T3Error`/`T3ProtocolError`, `GitHubError`, `TelegramError`), all carrying redacted stderr.
- Logs: client calls log command name (not full argv when it may carry text), exit code, duration, attempt; never message text, PR bodies or tokens.

### Claude's Discretion
- Plan/wave split, helper names inside a client, fixture file names, exact `GitClient` method signatures (must cover CLIENT-01: rebase onto base_ref with clean/conflict typed outcome, leftovers commit `chore(cf): stage leftovers`, push `cf/<task>`, remove worktree and branch).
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
- `docs/architecture/decision_log.md` L01-L17.
- `.planning/phases/01-store-and-lifecycle/01-0*-SUMMARY.md` (existing seams and patterns).
- `src/code_factory/{models,operations,cli,task_store}.py`, `pyproject.toml` (import-linter contracts ARCH-01/02).
</canonical_refs>
