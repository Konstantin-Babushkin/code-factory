# cf ports and adapters (design plan, for operator review)

Status: **approved 2026-11-27, logged as L59**. The plan is built task by task (section 6); section 7 is the
text of L59 as logged.

Numbers below were read on `origin/main` (0eb81bc, 2026-11-26): `t3/workflows/cf.ts` 1060 lines,
`lib/policy.ts` 801, `lib/spend.ts` 97, `lib/spend-cli.ts` 14, `t3/bin/cf.py` 322,
`t3/bin/live-check.sh` 130, `infra/factory/update.sh` 286, `Makefile` 149; tests: `policy.test.ts` 684,
`spend.test.ts` 279, `loader.test.ts` 53, `prompts.test.ts` 28. Pins: `T3_VERSION=0.1.12`,
`CLAUDE_CODE_VERSION=2.1.322`, `CODEX_VERSION=0.167.2` (`infra/factory/Dockerfile`).

## Goal (operator, 2026-11-27)

T3 and the other external systems will change. The system must be easy to update and maintain: every
external system sits behind one narrow, typed adapter (a port), enforced by standard tools and checked
by a contract, so an upgrade means fixing adapters and re-running contracts, never touching pipeline
logic.

## Agreed by the operator

- **Variant A**: ports and adapters for all external systems, not only T3. Rejected: **B** (leave the
  code as is, write an upgrade runbook), **C** (leave the T3 engine; contradicts L51).
- **Enforcement with standard, exactly pinned dev dependencies**, no home-made checkers: `tsc --noEmit
  --strict` (with `t3/types/t3.d.ts` for the injected globals), `dependency-cruiser`, ESLint
  `no-restricted-globals` / `no-restricted-syntax`; `mypy --strict` and import-linter for Python once
  `cf.py` is a package. A new `t3/package.json` holds devDependencies only. All of it runs in
  `make verify`.
- **GitHub**: `T3.pullRequests` where it covers the call; `gh` only for the gaps.
- **One live `cf` version**: an old version is removed as soon as it has no unfinished run. Today
  cf@2, cf@3 and cf@4 are registered (`cf.ts:833-835`).
- **`cf-debt` stays next to `cf`**: `start(cf, ...)` needs the definition object.

## 1. Today

### 1.1 `workflows/cf.ts` (1060 lines)

| Lines | Block |
|---|---|
| 1-53 | header comment (1-19), imports of `node:*`, dynamic imports of `lib/policy.ts` and `lib/spend.ts` with the mtime in the URL, destructured globals `T3` (26-53) |
| 55-157 | schemas: repo config, `Task`/`TaskV3`, `Spec`, `Plan`, `Handoff`, `Rebase`, `Check`, `Review`, `Acceptance`, `Pr`, `PrPoll`, `Live`, `BudgetCheck`, `Hold` |
| 159-162 | pure helper `specText` |
| 164-408 | I/O helpers: `run` (execFile), `must`, `loadPrompts`, `loadRepos`; store layout (id counter, pause, slots, holds); `tryAcquire`/`releaseSlot`; pause and budget checks; git steps `rebaseAt`/`verifyAt`/`pushAt`; PR helpers (`prFeedback`, `pollPr`, `failingChecks`, `readyIfDraft`, `mergeIfOpen`, `mergeStateOf`); post-merge live test (`liveAt`, `dropWorktree`); revert (`revertByGit`, `findRevertPr`) |
| 410-592 | body blocks: `awaitPauseEnd` (425), `runAgent` (437), `acquire` (470), `awaitHold` (480), `gate` (491), `cycle` (527) |
| 593-802 | `cfBodyFor(version)`: one body for cf@2/3/4 (YOLO merge at 680) |
| 803-829 | `cfEnd`: release slots, remove worktrees and branches |
| 830-835 | `cfAsks` and the three `workflow("cf", ...)` registrations |
| 837-1008 | cf-watch: Telegram send (855), `watchOnce` (875), registration (1003) |
| 1010-1060 | cf-debt: `debtOnce` (1020), registration (1055) |

### 1.2 `lib/policy.ts` (801 lines, pure, no globals)

| Group | Lines | Exports (examples) |
|---|---|---|
| core pipeline | 1-31, 187-229 (~75) | `tail`, `slugify`, `branchFor`, `fill`, `bullets`, `isUsageLimit`, `gateDecision`, `joinSlotQueue`, `slotHolders`, `isReviewCapReached`, `withId`, `withoutId`, `taskId`, `FIRST_ID_COUNTER`, `PrReview`, `changesRequestedSince` |
| YOLO (L54) | 32-139 (~108) | `effectiveGateMode`, `yoloSettings`, `checksVerdict`, `mergeOutcome`, `shellArgs`, `Hold`/`holdRecord`/`holdTransition`, `liveDirName`, `liveTail`, `pickRevertPr`, `revertArgs` |
| live-check | 140-186 (~47) | `workflowVersions`, `parseRegistered`, `latestRegistered`, `registerSince`, `missingWorkflows` |
| debt | 230-298 (~69) | `parseDebtItem`, `debtToStart`, `debtTitle`, `DebtLabels` |
| cf-watch alerts | 299-602 (~304) | `alertSettings`, `questionId`, `ledgerKey`, `parseQuestions`, `isInWorkHours`, `isReminderDue`, `remindersFor`, `pause*`, `disk*`, `isImageStale`, `parseLoadFailures`, `deliveryOutcome`, `format*` |
| budget (L55) | 603-801 (~199) | `budgetSettings`, `priceTable`, `parseUsageLine`, `dedupeUsage`, `usageUsd`, `taskDirId`, `dayBounds`, `spendOf`, `budgetVerdict`, `usdText` |
| other | inside the groups above | `ModelRef`/`isSameModel`, pause constants (`PAUSE_RECHECK_MINUTES`, `pauseWaitMinutes`, 485-486, cf@4) |

`lib/spend.ts` (97; since task 9 it composes `ports/transcripts.ts` and `budget.ts`) reads the Claude transcripts (`readSpend`) and takes the policy module as an
argument; `lib/spend-cli.ts` (14) is its CLI entry.

### 1.3 External systems and where they are called

| System | Called from |
|---|---|
| T3 engine (`agent`, `ask`, `step`, `wait`, `sleep`, `store`, `signalAll`, `runs`, `start`) | `lib/ports/engine-t3.ts` behind `lib/ports/engine.ts` (task 3, done); globals `T3`, `Effect`, `Schema` only there |
| `t3` CLI | TS: `lib/ports/t3cli.ts` (`openQuestions`: `workflow questions --json`, used by `cf-watch.ts`; task 7, done). Shell and Python, unchanged: `bin/cf/ports/t3.py` (`workflow ...`, signals, `project add`); `live-check.sh` (`workflow start/show`); `update.sh` (`workflow list`, `store list`) |
| T3 server log (`~/.t3/userdata/logs/server.trace.ndjson*`) | `lib/ports/t3log.ts` (typed `registered` / `loadFailure` events; used by `cf-watch.ts` and `lib/livecheck-cli.ts`, which `live-check.sh` runs; task 7, done). No other reader |
| GitHub via `T3.pullRequests` | `lib/ports/github.ts` (task 6, done): `act` ready, merge, close, revert; `wait` until checks |
| GitHub via `gh` | `lib/ports/github.ts` (task 6, done): `pr view`, `pr checks`, `pr list`, `pr create`, `api --paginate --slurp .../pulls/<n>/comments` |
| git | `lib/ports/git.ts` (task 4, done); Python: `bin/cf/ports/git.py` (`git clone`, task 11, done) |
| Telegram | `lib/ports/notify.ts` (task 8, done): token read inside the adapter at send time |
| Claude transcripts | `lib/ports/transcripts.ts` (task 9; was `lib/spend.ts` `readSpend`), `~/.claude/projects` |
| shell commands from repo config (`verifyCommand`, `e2eCommand`, `postMerge.command`) | `lib/ports/shell.ts` (task 5, done) |
| host disk and config | `lib/ports/host.ts` (task 10, done; was `statfsSync`, `config/repos/*.json`, `config/alerts.json`, `prompts/*.md`, `process.env.PATH` in `cf.ts` and `cf-watch.ts`) |
| the product's Compose stack on the host Docker daemon (L61) | `lib/ports/runtime.ts` (task 14, done): `docker compose config/up/down/logs/ls` and `docker network connect/disconnect/ls`; the only file that spawns `docker` (ESLint `noDockerSpawn`, dependency-cruiser `runtime-port-imports-only-child-process`). Nothing in the pipeline calls it yet |
| docker / make on the host | `Makefile` `factory.*`, `infra/factory/update.sh`; its state reads (`busy-runs`, pause) in `infra/factory/update_state.py`, piped to the container's `python3` (task 12, done) |

### 1.4 Findings

1. **No TypeScript type check.** `make t3.test` is `node --test` with type stripping; there is no
   `tsconfig`, no `package.json`, no lint of `.ts`. A wrong T3 call shape fails only at run time. The
   T3 skill says it itself: workflow files are not type-checked.
2. **Stale import-linter references.** import-linter left `make verify` with v1 (#72); `pyproject.toml`
   has no config for it. The stale mentions are in `docs/architecture/overview.md` (lines 52 and 56)
   and old decision-log entries. *(The task assumed `CLAUDE.md` still lists it; it does not. Corrected
   here; task 0 fixes `overview.md`.)*
3. **The cf body has no tests** beyond grep checks on the source in `t3/tests/loader.test.ts` (the
   YOLO merge is a try step, only cf@4 waits on `cf-pause`, and similar). Only `lib/` is tested.
4. **All four YOLO bugs of the night were found by live smoke runs, not tests**: merge conflict pause,
   `PATH` in `sh -lc`, UNKNOWN mergeability, live-check waiting for a reload. Each is now a pure
   function with a table test (`mergeOutcome`, `shellArgs`, `registerSince`), but the code around them
   is still untested and only a live run exercises it.
5. **Version state today.** `t3 workflow list`: cf@2 has no unfinished run; cf@3 has one (T-0134,
   waiting on the pause), so it cannot be removed yet; cf@4 has the run of this task. *(Corrected from
   the brief: "cf@2 and cf@3 gone" is not true yet.)*
6. **`gh` was not pinned** (fixed by T-0163: `GH_VERSION` in the Dockerfile, exact apt version). It was installed from apt
   with no version, unlike `t3`, `claude`, `codex`; the fixture-version test (section 4) now checks it.
7. **The GitHub gap list in the brief is smaller than assumed.** T3 0.1.12 `pullRequests` has `list`,
   `read` (state, checks, reviews, mergeability), `comment`, `act` (`merge`, `close`, `ready`,
   `update-branch`, ...) and `wait` (vendored `.ai_skills/t3-workflows/SKILL.md`). So `list` and
   comments are **not** gaps. The gap is **create PR**; check names/links and the
   "changes requested after `since`" read are covered only if `read` returns them.
   **Settled by task 6 (T-0154), as far as it can be settled offline.** Verified: `t3/types/t3.d.ts` (T3 0.1.12)
   declares only `pullRequests.act` and `pullRequests.wait`; the vendored skill documents `list`, `read` and
   `comment` but no shape for them, and the `t3` CLI has no pull-request command (`t3 --help`), so there is no way
   to record a `read` result without deploying a workflow file, which would re-run other runs' in-flight steps.
   Therefore all reads (state, draft, mergeability, check names and links, reviews, conversation and inline
   comments, the revert PR lookup) and create stay on `gh`, whose output is recorded in
   `t3/tests/fixtures/gh/2.106.0/`. Was an ASSUMPTION, settled below by task 10: that `T3.pullRequests.read` returns check names/links,
   reviews and mergeability in a usable shape; revisit with the live contract of tasks 7 and 10, then the
   adapter can read through it and `gh` stays for create only. Also unrecorded (it writes to GitHub): the
   output of `gh pr create` (the PR URL as the last `http` line of stdout, as cf has relied on since cf@2).
   **Settled by task 10 (T-0157), observed live on 2026-11-27.** `T3.pullRequests` exists only inside a workflow run, and a probe
   written into the live `~/.t3/workflows` would re-run other runs' steps, so the `read` probe ran on
   a throwaway second T3 server (`t3 serve --base-dir <tmp> --port 7399`, its own `workflows/`, the checkout added with `t3 project add`;
   source and recordings in `t3/tests/fixtures/t3/0.1.12/`, pinned by `t3/tests/pull-requests-read.test.ts`). `act` and `wait` are run since T-0177 by the `github` live scene's PR probe (`t3/tests/live/pr-probe.ts`, section 4), the same way. `read` returns:
   **state** (`open|merged|closed`), `isDraft`, **mergeability** (`mergeable|conflicting|unknown`), `mergeCommitSha`, `headSha`,
   `behindBy`, and **checks** as `{ name, status: success|failure|skipped|..., url, required }`: it covers the state, draft, mergeability and
   check reads. It does **not** return reviews (cli/cli#13982 has four on GitHub, `reviewers` is `[]` and there is no review field),
   conversation or inline comments, or the merge status (`CLEAN/BLOCKED/BEHIND/...`) that `explainMergeRefusal` uses. So reviews and comments stay on `gh`
   whatever else moves; moving state, checks and mergeability reads off `gh` is possible and stays a follow-up. Check statuses use
   other words than `gh`'s buckets (`failure` for `fail`, `success` for `pass`), so that move needs its own mapping and contract.
   **Refused `act`, probed 2026-11-27 (T-0182, T3 0.1.12, throwaway server, a merge of a PR number that does not exist, then the `github` scene's second merge of a merged PR):**
   a refused `act` fails the step it runs in, and a try/catch around its `yield*` does **not** catch it (the Effect failure is not thrown into the generator).
   `Effect.match`, `Effect.exit`, `Effect.result` and `Effect.catch` do catch it inside the step body; the failure is a `WorkflowForgeError` whose message holds GitHub's
   text (`Could not merge the pull request: ... GitHub said: ...`). `Effect.either` and `Effect.catchAll` are not there (Effect v4). The engine port's `attempt` (on `Effect.match`)
   is what `GitHubPort.mergeInOneStep` uses (L62); `t3/tests/live/pr-probe.ts` action `refused-merge` keeps checking it.

## 2. Target layout

```
BEFORE (t3/)                              AFTER (t3/)
workflows/                                workflows/
  cf.ts           1060                      cf.ts            ~130  schemas, version registration, cf-debt, wiring
                                            cf-watch.ts       ~60  cf-watch registration + steps
  lib/                                      lib/
    policy.ts      801                        policy.ts       ~170  core pipeline + YOLO decisions (pure)
                                              watch.ts        ~300  alert decisions (pure)
                                              budget.ts       ~300  budget decisions + spend (pure)
    spend.ts        97                        debt.ts          ~70  debt ranking (pure)
    spend-cli.ts    14                        livecheck.ts    ~100  registration/log decisions + the node
                                                                    script now inlined in live-check.sh
                                              pipeline.ts     ~450  blocks + cfBody + cfEnd; engine injected
                                              ports/
                                                engine.ts      ~80  T3 engine interface (agent, step, wait, store, runs)
                                                t3cli.ts       ~60  t3 CLI + server log (t3log)
                                                github.ts     ~150  PR create/read/act/wait, checks, reviews
                                                git.ts        ~120  fetch, rebase, push, worktree, revert
                                                notify.ts      ~50  Telegram; the only reader of the token
                                                transcripts.ts ~60  Claude transcripts (was spend.ts I/O)
                                                shell.ts       ~90  configured commands, PATH handling, pidfile of the running group (L86)
                                                host.ts        ~60  disk, config, prompts
                                                runtime.ts    ~500  the product's Compose stack on the host daemon (L61)
  bin/cf.py        322                      (replaced by bin/cf/ in task 11, done)
  bin/live-check.sh 130                     bin/live-check.sh   ~90  thin: deploy, wait, call lib/livecheck
                                          bin/cf/                   Python package (task 11)
                                            __init__.py, cli.py, ports/{t3.py,git.py,...}
  tests/                                  tests/
    policy.test.ts 684                      policy.test.ts, watch.test.ts, budget.test.ts, debt.test.ts,
    spend.test.ts  279                      livecheck.test.ts  (the old tests, split with the code)
    loader.test.ts  53                      pipeline.test.ts   scenarios on a fake engine
    prompts.test.ts 28                      loader.test.ts, prompts.test.ts
                                            contract/<port>.contract.ts   one suite per port
                                            fixtures/<system>/<version>/  recorded outputs
                                        types/t3.d.ts        injected globals T3, Effect, Schema
                                        package.json         devDependencies only, exact pins
                                        tsconfig.json, .dependency-cruiser.cjs, eslint.config.js
infra/factory/update.sh    286          infra/factory/update.sh ~250 + update_state.py ~40
                                          (the two python blocks, mypy-checked; host-side, task 12, done)
```

Line counts are estimates from the line ranges in section 1; `cf.ts` is ~130 rather than ~120 because
the cf-debt wiring (~25 lines after the git listing moves behind the port) stays beside `cf`.

```
 logic (pure, no I/O)             port interfaces                adapters                 external systems
 ─────────────────────            ───────────────                ────────────────         ────────────────
 policy / watch / budget /  ───►  Engine        (ports/engine) ─► T3 globals (real)    ─► T3 workflow engine
 debt / livecheck                                                 fake engine (tests)
                                  T3Cli, T3Log  (ports/t3cli)  ─► t3 CLI, server.trace  ─► t3 0.1.12
 pipeline.ts (blocks, body,       GitHub        (ports/github) ─► T3.pullRequests + gh  ─► GitHub
 cfEnd) calls ports only          Git           (ports/git)    ─► git                   ─► repos, origins
                                  Notify        (ports/notify) ─► Telegram fetch        ─► api.telegram.org
 cf.ts / cf-watch.ts wire         Transcripts   (ports/transcripts) ─► fs reader        ─► ~/.claude/projects
 ports into pipeline              Shell         (ports/shell)  ─► execFile sh           ─► verify/e2e/postMerge
                                  Host          (ports/host)   ─► fs, statfs, env       ─► disk, config, prompts
                                  ProductRuntime (ports/runtime) ─► docker (execFile)     ─► the host Docker daemon

 every port: typed result values, errors as values · one contract suite run on fake AND real adapter
```

## 3. Rules

1. Only files under `lib/ports/` touch `T3.`, `fetch`, `execFile`/`node:child_process`, and spawn `gh`,
   `git`, `t3` or `docker`. Everything else (pipeline, policy, watch, budget, debt, livecheck, `cf.ts`,
   `cf-watch.ts`) imports interfaces and values only.
2. Port results are typed values. Errors are values too (`{ ok: false, reason }`-style unions), never a
   thrown vendor error or a raw `{ code, out }`; the vendor's shape stops in the adapter.
3. Secrets (Telegram token, `FACTORY_GH_TOKEN`, Claude token) are read only inside adapters, at call
   time. They are never returned from a port, journaled, put in a step result, or logged.
4. One contract suite per port, `t3/tests/contract/<port>.contract.ts`, run against **both** the fake
   adapter and the real one. The fake is what `pipeline.test.ts` uses, so a fake that drifts from the
   real adapter fails the contract.
5. Pipeline decisions stay pure functions with table tests (AGENTS.md invariant); the pipeline only
   sequences ports and steps. Replay safety is unchanged: every call to a port runs inside `step`/`agent`.
6. The Python CLI follows the same rule once `cf.py` is a package: only `ports/` calls `subprocess`.
7. Tests test behaviour, not convention: a scenario asserts what is observable from outside (PR merged or
   not, revert PR opened, hold set, messages sent, run outcome, no second side effect on replay), never
   which internal function was called and never the text of a source file. Section 4a says how this is
   enforced.

## 4. Enforcement

### Level 1: `make verify`, offline and deterministic

- `tsc --noEmit --strict` over `t3/` with `t3/types/t3.d.ts` declaring `T3`, `Effect`, `Schema`.
- `dependency-cruiser`: only `lib/ports/**` may import `node:child_process`; `lib/policy.ts`,
  `watch.ts`, `budget.ts`, `debt.ts`, `livecheck.ts` import no port and no `node:*`; `pipeline.ts`
  imports `ports/*` interfaces, not adapters; no cycles.
- ESLint `no-restricted-globals` (`T3`, `fetch`, `process` outside ports and the wiring files) and
  `no-restricted-syntax` (`import("node:child_process")`, `execFile` calls, the string `"gh"` outside
  `ports/github.ts`).
- Contract suites on the fakes and on **recorded fixtures**: `t3/tests/fixtures/<system>/<version>/`
  (real outputs of `gh`, `t3 ... --json`, the server log, a Claude transcript line), replayed through
  the real adapter's parser.
- A test that fixture versions equal the versions pinned in `infra/factory/Dockerfile` (`T3_VERSION`,
  `CLAUDE_CODE_VERSION`, `GH_VERSION`). A bump of a pin without new fixtures fails.
- Git contract on temp and bare repos (fetch, rebase conflict, push with lease, worktree, merge-commit
  revert).
- A committed **step-name snapshot** of the live `cf` version: the ordered list of step names and kinds
  of a scenario run on the fake engine. A change fails the test until the snapshot is updated in the
  same commit, which forces the "never rename, reorder or re-type a live version's steps" rule (AGENTS.md)
  into a visible diff.
- `mypy --strict` over the Python package and import-linter contracts for `ports/` (after task 11).

### Level 2: `make contract.live`, after each merge

Built in task 10: `make contract.live` (`t3/tests/live/`), step 5 of `live-check.sh` (it already runs as `postMerge.command`, L54),
against the live T3. One scene per port, each the part of the port's contract the live system can show by itself (the fixture
suites need scenes a test builds: a CONFLICTING PR, a refused merge):

- `t3cli`: **read-only** `t3 workflow list/show --json` and the open questions on the live server;
- `engine`: the real engine adapter (`createT3Engine`) inside a run of a **throwaway second T3 server** (own `--base-dir` in
  the temp directory, `workflowsEnabled`, its own free port; stopped and removed afterwards, also on failure). The probe workflow
  (`t3/tests/live/engine-probe.ts`, not in `t3/workflows/`, so never deployed) is copied into that server's `workflows/` with a
  link to the tree's `lib/`, started with `t3 workflow start --base-dir`, and the scene judges the run's steps and result: one
  step, one store entry (get, set, update), a `stepTry` that fails, a wait that times out, `signalAll`, `runs`, `title`, `tags`,
  all through `effectOf`. **Nothing is written to the live `~/.t3/workflows`:** a write there reloads the loader and re-runs
  other runs' in-flight steps. The scene is skipped (`skipped: <what>`) when no `t3` can be run or the second server does not come up on this host.
  A second probe run (`cf-engine-restart-probe`, same file) checks the replay after a restart: three journaled units (a `step`, a `stepTry` and a
  `step` that writes a store entry: set, then update) each count their own executions in a store entry, then a `wait` on a channel with a timeout of minutes. The scene waits until the run
  is `waiting`, stops the server process and starts it again on the same `--base-dir` and port, signals the channel with
  `t3 workflow signal` (`T3CliPort.signalChannel`), and judges the run: completed, every step once (`attempts` 1), each unit before the
  wait executed exactly once and the written value is still there once (the counts survive the restart and nothing ran twice), the wait woken. A store write outside a step is not journaled (measured on T3 0.1.12: it ran again on the replay), so the probe makes none; the pipeline keeps store access inside steps. The scene takes about a minute.
  Not reached: `T3.pullRequests` is the `github` scene's;
- `github`: a PR round trip on `code-factory-smoke` that leaves the base branch as it was: create a draft PR, find it by
  branch, read it, ready, comment, merge, wait for its checks, revert PR through `revertByGit`, merge it. `T3.pullRequests` exists only inside a
  workflow run, so ready, merge and the checks wait are run through the engine adapter's `pullRequests` by a probe workflow
  (`t3/tests/live/pr-probe.ts`, one run per call) on a throwaway second T3 server, like the `engine` scene, with the smoke checkout added
  to it as a project (`t3 project add`: for a project the server does not know, a wait just times out). The scene judges each run (it
  completed, did its one step, and the wait returned a standing) and then asks the port what GitHub shows. The comment and the revert PR's
  merge stay on `gh`. Observed on T3 0.1.12 (2026-11-27): `act` ready and merge accept `{ mergeMethod: "squash" }` and do not delete the
  branch (the scene does); `wait` with `until: "checks"` on a merged PR without CI answers at once with state `merged`, checks `none`,
  while on an open PR without CI it never settles and times out, so the scene waits after the merge. The scene is skipped
  (`skipped: <why>`) without the smoke config, `gh` auth, `t3` or a second server that comes up;
- `notify`: one Telegram message `[TEST] ...` to the configured chat;
- `docker` (L61): the runtime port against the host daemon, with a throwaway one-service stack under `CF_LIVE_ROOT`: describe, start, connect and an
  HTTP request to the service name, redacted logs, listOwned, a refused stop of a non-cf stack, stop. Skips without `docker`, a daemon, `CF_INSTANCE` or `CF_LIVE_ROOT`;
- `transcripts`: a real transcript read of the last 7 days; `host`: the deployed config, disk, prompts; `t3log`: the newest real
  registration event, when the rotated log still holds one (none in the window passes); `git`: the git contract on temp repos.

Bounded retries (3 attempts, growing pause; attempt count and last error in the output), a failed attempt cleans up its PRs.
A failure exits non-zero: the same path as a failed post-merge command (alert by cf-watch, YOLO hold and revert PR). A scene whose
token or system is absent prints `skipped: <what>` and passes, so worktrees without tokens stay green.

First full run, 2026-11-27, from the T-0157 worktree on the live host (`make contract.live`, exit 0; the smoke repo kept no branch,
no open PR and no `contract/` file; PRs #18 to #21 of code-factory-smoke are the two round trips):

```
contract.live: config /home/factory/.t3/workflows/config, scenes host t3cli t3log transcripts git notify github
scene host: passed (attempt 1/3)
t3cli: 123 runs listed, newest cf@6 (waiting)
scene t3cli: passed (attempt 1/3)
t3log: 3 registrations, newest lists cf-watch@1 cf@6 cf-debt@1
scene t3log: passed (attempt 1/3)
transcripts: 34757 lines read, 6625 are usage lines
scene transcripts: passed (attempt 1/3)
scene git: passed (attempt 1/3)
scene notify: passed (attempt 1/3)
github: created draft PR https://github.com/Konstantin-Babushkin/code-factory-smoke/pull/20
github: merged https://github.com/Konstantin-Babushkin/code-factory-smoke/pull/20 as 0315c671a05ad12928205c307086ac75c31877a1
github: revert PR https://github.com/Konstantin-Babushkin/code-factory-smoke/pull/21
github: reverted, contract/20261127T081156696.txt is gone from main
scene github: passed (attempt 1/3)
contract.live: 7 passed, 0 skipped, 0 failed
```

### Level 3: upgrades

`make contract.record` on a **canary** instance re-records the fixtures (read-only; it refuses when the installed `t3` or `claude` is not the Dockerfile pin); the fixture diff is in the PR;
adapters are fixed until the contracts pass; `contract.live` runs on the canary; then the main instance
(section 5).

### What stays non-deterministic, and why it is not in `verify`

Real GitHub, real Telegram, a real T3 server and real Claude transcripts depend on the network, tokens,
rate limits and external time. `verify` runs on every commit and in worktrees with no tokens, so it must
not. They are covered by level 2 (every merge) and level 3 (every upgrade). The fixtures cut the gap: a
vendor format change is caught in `verify` as soon as the fixture is re-recorded.

## 4a. Making the tests real (operator, 2026-11-27)

A rule in a brief is not a guarantee; these mechanisms are, each a standard tool or a pipeline step:

1. **Mutation testing** — the main guarantee. Stryker (TS, `lib/**`) and mutmut (Python package), pinned
   devDependencies. A mutant (`>` to `>=`, a removed branch, a changed return) that no test kills means
   a test that does not check behaviour. `make verify` runs Stryker incrementally on the changed files
   of `lib/` with a kill threshold (start at 80%, raise it as tasks land); a full run is daily.
   A test that only greps the source or asserts that a mock was called kills no mutant and drops the score.
2. **Scenarios assert outcomes.** `pipeline.test.ts` and `watch.test.ts` check only observable results
   on the fake engine and fake ports (see rule 7). The grep-on-source tests in `t3/tests/loader.test.ts`
   are deleted when task 3 lands; an ESLint `no-restricted-syntax` rule bans reading files under
   `t3/workflows/` from `t3/tests/` (except the fixtures directory and the one dynamic-import check).
3. **Fakes cannot lie.** Each fake runs the same contract suite as the real adapter (rule 4, level 1 and 2),
   so a scenario on the fake is a scenario on a verified model of the system.
4. **The harness is proven on real bugs.** Task 3 adds a scenario for each of the four YOLO bugs of
   2026-11-26 (merge-conflict pause, `PATH` in `sh -lc`, UNKNOWN mergeability, live-check waiting for a
   reload). Acceptance: with each fix reverted on a scratch branch, its scenario fails; with the fix, it
   passes. A scenario that stays green without the fix fails the task.
5. **Every bug gets a red test first** — a deterministic pipeline step, not a request to the agent
   (task 3b). After `verify`, the pipeline runs the new and changed test files against the base commit
   (the branch's tests on `origin/<base>`'s code). For a task whose spec is a fix (`kind: fix` in the spec),
   at least one of them must fail on the base and pass on the branch; otherwise the cycle sends it back
   to the implementer ("no test reproduces the bug"). The decision is a pure function in `policy.ts`
   with table tests; the step is new, so it ships in a new `cf` version.
6. **Properties for pure decisions.** fast-check property tests where tables miss cases: working hours
   across time zones, DST and midnight; debt ranking order; step-name numbering never repeats
   (`10000 + k`, `20000 + k`, human `k + 1`).
7. **Coverage is a floor, not the goal.** Branch coverage (`node --test --experimental-test-coverage`,
   `coverage.py`) must not drop in `verify`; mutation score is the quality measure (`policy.ts` is at 99%
   lines and 93% branches today, which says little on its own).
8. **Review.** The reviewer prompt (a different model) rejects tests that assert implementation details,
   source text or mock calls instead of results. A backstop only: 1 to 5 are the guarantee.

What no tool guarantees: that every important behaviour has a scenario. The measurable best is the
mutation score plus the real-bug replay (4) and the red-first step (5); behaviour of the external systems
themselves is covered only by `contract.live`, and each case found there becomes a fixture.

## 5. T3 upgrade runbook

1. **Pause and drain.** `cf pause <minutes> "t3 upgrade"`; let runs reach a quiet point (gates are
   safest: waiting on a person costs nothing, a running `verify`/e2e or an agent turn is cut by a
   restart). `cf ls` shows no `running` run.
2. **Back up** `~/.t3/userdata/statev2.sqlite` (and its `-wal`/`-shm` files while T3 is stopped). T3
   migrations are one-way, so the copy is the only rollback of the journal.
3. **Canary.** Start a second instance on the new T3 version (own `INSTANCE`, own `~/.t3`; the
   existing instance mechanism from L46), with the same `cf` sources.
4. **Record and check.** `make contract.record` on the canary; read the fixture diff; run `make verify`;
   fix adapters (only `lib/ports/*` and `t3.d.ts` change; policy and pipeline do not). Run
   `make contract.live` on the canary (name its scenes: `notify` and `github` act on the real chat and smoke repo), then a smoke task end to end.
5. **One commit** with: `T3_VERSION` in the Dockerfile, the adapter fixes, the new fixtures, and the
   refreshed vendored `.ai_skills/t3-workflows/SKILL.md` (so the skill and the pins never disagree).
6. **Main instance.** The image update (L52, L56) restarts T3 and redeploys `t3/`; `make contract.live`
   runs from `live-check.sh`; check `cf ls` and `t3 workflow list`.
7. **Unpause.** `cf unpause`. Keep the backup until a day of runs completed. **Rollback:** stop T3,
   restore the sqlite backup, re-pin the previous `T3_VERSION` and revert the commit.

## 6. Task plan

Order is the dependency order. Each is one cf task, all under YOLO with the post-merge live check, one
at a time except docs tasks. Risk: low / mid / high.

| # | Task | Risk |
|---|---|---|
| 0 | Log L59 (section 7); add `t3/package.json` (exact pins: `typescript`, `dependency-cruiser`, `eslint`, `@stryker-mutator/core` + its node-test runner, `fast-check`), `tsconfig.json`, `t3/types/t3.d.ts`; put `tsc`, `dependency-cruiser`, ESLint (incl. the no-source-reading rule for tests), incremental Stryker with the starting threshold and the branch-coverage floor in `make verify`; fix the stale import-linter lines in `docs/architecture/overview.md` (not in `CLAUDE.md`) | low (tooling; fix the code that type errors reveal only when trivial, file debt otherwise) |
| 1 | `cf-watch.ts` + `lib/watch.ts` split out of `cf.ts`; remove cf@2 now (no runs) and cf@3 once its runs end; `make t3.deploy` copies and stamps every top-level workflow file; never two definitions of `cf-watch@1` at once (deploy writes the new `cf.ts` first, then `cf-watch.ts`: a short gap with no cf-watch is harmless, a double definition is not) | mid (deploy and loader behaviour) |
| 2 | Split `policy.ts` into `policy.ts` / `budget.ts` / `debt.ts` / `livecheck.ts`, move tests with the code; move the inlined node script of `live-check.sh` into `lib/livecheck.ts` | low (pure moves, tests prove it) |
| 3 | `lib/ports/engine.ts` + `lib/pipeline.ts` + fake engine + `pipeline.test.ts` scenarios + step-name snapshot; scenarios for the four YOLO bugs of 2026-11-26, each shown to fail with its fix reverted (section 4a, item 4); delete the grep tests of `loader.test.ts`. **First**, on a throwaway file, verify whether `lib/` modules see the injected globals (`T3`, `Effect`, `Schema`): ASSUMPTION; if they do not, the engine is passed as an argument instead | high (the whole body moves; live runs replay it) |
| 3b (done) | Red-first step in the cf pipeline (section 4a, item 5): pure decision in `policy.ts` + a `red-check` step after verify, new `cf` version; `kind: fix` in the spec prompt | mid (new step, new version) |
| 4 (done) | `ports/git.ts`: fake, contract on temp/bare repos (git has no recorded fixtures: the contract runs the real binary) | mid |
| 5 (done) | `ports/shell.ts` (`shellArgs`, PATH, timeouts) | low |
| 6 (done) | `ports/github.ts`: `T3.pullRequests` (`act`, `wait`, the only calls T3 0.1.12 types) for ready, merge, close, revert and the checks wait; `gh` for create PR and every read (finding 7); fake, recorded `gh` fixtures, contract. The PR helpers left `repo-ops.ts` (it still holds the git composites and the file loaders, so it stays) | high (merge and revert path) |
| 7 (done) | `ports/t3cli.ts` (`openQuestions()`, the only TS `t3` spawn) and `ports/t3log.ts` (rotated `server.trace.ndjson*` -> typed `registered` / `loadFailure` events); the vendor parsing moved into the adapters, `latestRegistered` / `loadFailuresSince` / `openQuestion` stay pure on typed values; fakes, contracts on fake and real, recorded fixtures `t3/tests/fixtures/t3/<T3_VERSION>/` (the load-failure and open-question ones synthetic, see its README), fixture-version test. The `t3` calls of `live-check.sh`, `update.sh` and the Python CLI stay shell/Python (task 11 and 12) | mid |
| 8 (done) | `ports/notify.ts`: Telegram; the token never leaves the adapter | low |
| 9 (done) | `ports/transcripts.ts` (from `spend.ts`): `usageLines({ root, since, taskIds })`, fake, contract on fake and on a temp dir, recorded fixtures `t3/tests/fixtures/claude/<CLAUDE_CODE_VERSION>/`, fixture-version test; `spend.ts` stays as the composition with budget.ts | low |
| 10 (done) | `ports/host.ts` (free disk, repo and alerts config, prompts, env, a worktree's scratch files; the only lib file that reads files, the OS or `process`: ESLint `no-restricted-globals`/`-imports`, dependency-cruiser `fs-os-only-in-ports`); `t3cli` gains read-only `listRuns`/`showRun`; `make contract.live` (section 4) as step 5 of `live-check.sh`, alert + hold on failure through the existing post-merge path; `make contract.record` | mid |
| 11 (done) | Python: `t3/bin/cf/` package with `ports/`, `mypy --strict`, import-linter contracts, mutmut as a Python dev dependency with its threshold in `make verify`; `make t3.deploy` installs the package | mid |
| 12 (done) | `update.sh` Python blocks (`BUSY_RUNS`, `PAUSE_STATE`) into `infra/factory/update_state.py`. Runs on the host: needs a manual rebuild/update by the operator | mid |
| 14 (done) | L61 task 2: `ports/runtime.ts` (`ProductRuntimePort`: `describe`, `start`, `connect`, `disconnect`, `logs`, `stop`, `listOwned`), its pure decisions in `policy.ts` (project name, ownership, orphans, isolation conflicts, host visibility, redaction), fake, contract on fake and on the real adapter over recorded Docker output, a `docker` live scene, `RECORD=docker`. The Docker lifecycle itself is unverified until `make contract.live SCENES=docker` runs on a Docker host | mid |
| 13 (done) | (parallel, docs only) archive the superseded v1 decisions into `docs/architecture/decision_log_v1.md` | low |

Each adapter task ships its fake, fixtures and contract in the same change, and a log line on the
important branches. Any task that touches a live `cf` version bumps `version` and keeps the old body
until its runs end (AGENTS.md), so tasks 3 and 6 are the ones that may register a new version.

## 7. L59 as logged (task 0, `docs/architecture/decision_log.md`)

```markdown
## L59 — Every external system sits behind a port with a contract; tsc, dependency-cruiser and ESLint enforce it (amends L51, L52)

T3 0.1.12 and the other systems (GitHub, git, Telegram, Claude transcripts) change on their own
schedule. cf calls them from `cf.ts` (1060 lines) and `lib/policy.ts` directly, there is no type check
of the workflow files, and the cf body has no tests; the four YOLO bugs of 2026-11-26 were found by
live runs.

- **What.** Each external system gets one narrow typed adapter under `t3/workflows/lib/ports/`
  (`engine`, `t3cli`, `github`, `git`, `notify`, `transcripts`, `shell`, `host`). Pipeline logic
  (`pipeline.ts`, `policy.ts`, `watch.ts`, `budget.ts`, `debt.ts`, `livecheck.ts`) imports interfaces
  only; `cf.ts` and `cf-watch.ts` wire them. Results and errors are values; secrets are read only inside
  adapters. One contract suite per port runs against the fake and the real adapter. Enforced in
  `make verify` by exactly pinned `tsc --noEmit --strict` (`t3/types/t3.d.ts`), `dependency-cruiser` and
  ESLint (`no-restricted-globals`, `no-restricted-syntax`), plus `mypy --strict` and import-linter for
  the Python `cf` package (task 11); tests are kept real by mutation testing (Stryker now, mutmut
  with the Python package in task 11) with a kill threshold in `make verify`, outcome-only scenarios, fakes that pass the real contracts, a replay of
  real bugs, and a red-first pipeline step for fixes; `make contract.live` runs after each merge (a failure is an alert and a YOLO
  hold). GitHub goes through `T3.pullRequests` where it covers, `gh` for the gaps. One live `cf`
  version: an old one is removed as soon as it has no unfinished run. `cf-debt` stays next to `cf`.
  Design and task plan: `docs/design/cf-ports.md`.
- **Tooling (task 0).** `t3/package.json` holds only exact-pinned devDependencies (npm, `npm ci`, committed
  lockfile): `typescript`, `dependency-cruiser`, `eslint` + `typescript-eslint`, `@stryker-mutator/core` +
  `@stryker-mutator/tap-runner` (runs `node --test` files), `fast-check`, `@types/node`. Nothing in
  `t3/package.json` is deployed: `make t3.deploy` copies the same files as before. `make verify` runs `tsc`,
  ESLint, dependency-cruiser, incremental Stryker (`thresholds.break`) and the `lib/` branch-coverage floor
  (`node --test --test-coverage-branches`); `make t3.mutation` is the full Stryker run.
- **Why.** An upgrade of T3 or another system then means fixing adapters and re-running contracts,
  never touching pipeline logic; the checks are standard tools, not home-made ones.
- **Not chosen.** B: keep the code as is and write an upgrade runbook (nothing catches a changed
  vendor shape before a live run). C: leave the T3 engine (contradicts L51; the engine is the part we
  do not want to rebuild).
- **Rollback.** Per task: each adapter task is one commit and is reverted on its own; the tooling tasks
  are removed from `make verify`. A cf version with live runs keeps its steps (AGENTS.md), so a revert
  never needs a journal migration. Return to the layout of L51/L52 by reverting the tasks in reverse
  order.

Reason: `docs/design/cf-ports.md`, approved by the operator 2026-11-27; T-0139.
```
