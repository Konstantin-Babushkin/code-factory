# cf on T3 workflows — operator guide

Source: `t3/` in this repo; `make t3.deploy` (inside the factory container) installs it into
`~/.t3/workflows/` (persistent volume). The T3 server watches that folder and reloads a workflow file
on save; subfolders are ignored by its loader, and it re-evaluates a workflow file only when its bytes
change. `cf.ts` and `cf-watch.ts` therefore import the `lib/` modules they use (`policy`, `watch`, `budget`, `debt`, `spend`) dynamically with the
file's mtime in the URL (bypassing the module cache; ESLint rejects a static `./lib/` import there), and
`make t3.deploy` appends the same `// lib <hash>` line to every deployed top-level workflow file so a
lib-only change still changes its bytes. A deploy hot-reloads lib too: no restart. Design and status: `docs/design/t3-workflows.md`.

**Deploy order (cf-ports task 1).** `make t3.deploy` writes every top-level `t3/workflows/*.ts`, `cf.ts` first,
then the others, each only when its bytes differ (a deploy that changes only `cf-watch.ts` writes only it; one
that changes nothing writes none). Before that it removes deployed top-level `*.ts` files the tree no longer
has. Two files must never define the same `name@version` (`cf-watch@1` moved from `cf.ts` to `cf-watch.ts`),
so the old `cf.ts` is replaced before `cf-watch.ts` appears. The loader (0.1.12) does not fail on a duplicate: a probe
on 2026-11-27 (one temp file defining a throwaway name twice, deleted after) got no "was not loaded" event and a
"Workflows registered" list with the name twice, so live-check fails on a name listed twice. Rolling back past this change: delete
`~/.t3/workflows/cf-watch.ts` first (an older Makefile does not remove it), then deploy the older tree.

| Path | What |
|---|---|
| `cf.ts` | wiring only for `cf@8` to `cf@11` (real engine, I/O helpers, the product runtime port, registration), `cf-debt` (debt feeder) |
| `cf-watch.ts` | `cf-watch@1` (alerts); its pure decisions are `lib/watch.ts` |
| `cf-watcher.ts` | `cf-watcher@2` (the clock of the watcher role: wakes the shift's one thread, L64); its pure decisions (`shiftAt`, `watcherSettings`, `threadAction`, `isThreadIdle`, the start and wake messages) are in `lib/policy.ts`, the tick body (the `shift` and `thread` steps) is `lib/watcher-tick.ts` on the engine port and the thread I/O is `lib/watcher-thread.ts` on the t3 CLI port, both tested on the fake engine |
| `cf-pr-sync.ts` | `cf-pr-sync@1` (L81): every `prSyncEvery` (5 min) withdraws the `human-<k>` question of a run whose PR is merged or closed on GitHub, so the run polls at once; the decisions (`reviewQuestions`, `readWindow`, `syncWithdrawals`) are in `lib/policy.ts`, `prSyncSettings` in `lib/watch.ts`, the tick body is `lib/pr-sync-tick.ts` on the engine port, tested on the fakes |
| `cf-tg.ts` | `cf-tg@1` (the operator's Telegram chat with the watcher thread, L68); its pure decisions are `lib/tg.ts` and `chatShift` in `lib/policy.ts`, the cycle `lib/chat-cycle.ts`, the tick body `lib/chat-tick.ts` on the engine port, the bot `lib/ports/telegram.ts`, all tested on the fakes |
| `bin/live-check.sh` | `postMerge.command` of code-factory itself: deploy check after a YOLO merge; its decisions are `lib/livecheck.ts`, fed by the file-reading entry `lib/livecheck-cli.ts` |
| `lib/` | pure decisions: `policy.ts` (core pipeline, YOLO, shared helpers), `watch.ts`, `budget.ts` (L55 spend limits), `debt.ts`, `livecheck.ts`; the cf@8 to cf@11 body: `pipeline.ts` (no `node:*`, no T3 global; engine and I/O come in as typed arguments); I/O: `repo-ops.ts` (git composites over the ports; its scratch files go through `ports/host.ts`), `ports/transcripts.ts` (Claude transcripts, with its fake and contract), `ports/host.ts` (free disk, `config/repos/*.json`, `alerts.json`/`prices.json`, the prompts, `process.env`, a worktree's scratch files; the only lib file that reads files, the OS or `process`, with fake and contract; ESLint and dependency-cruiser keep it so), `spend.ts` (port + budget), `spend-cli.ts`, `livecheck-cli.ts` |
| `lib/ports/` | `engine.ts`: the engine port (types only); `engine-t3.ts`: the real adapter, built in `cf.ts` from the injected globals; `notify.ts`: Telegram, the only reader of the token file and the only `fetch` (cf-watch builds it per pass); `github.ts`: every pull-request call, `gh` (create, reads; the only place that spawns it) and `T3.pullRequests` (ready, merge, close, revert, checks wait; handed in by the engine adapter), fake in `t3/tests/fakes/github.ts`, contract in `t3/tests/contract/github.contract.ts` over `gh` output recorded in `t3/tests/fixtures/gh/<gh version>/` |
| `config/repos/<repo>.json` | per-repo settings; copied into each run's payload at `cf add` |
| `config/alerts.json` | Telegram token **file** path + chat id (null = alerts only logged to the store) |
| `config/watcher.json` | the watcher's agent model and shift windows (`make t3.deploy` seeds it from `config.example/` when missing, never overwrites) |
| `prompts/*.md` | stage prompts, `{{var}}` placeholders; pinned per run at start (`prompts` step) |
| `bin/cf`, `bin/cf_pkg/cf/` | CLI (below): `bin/cf` is a launcher from `t3/bin/launcher.py`, the package is `t3/bin/cf/` |

## The `cf` CLI package (`t3/bin/cf/`)

Stdlib-only Python, mypy `--strict`. `cli.py` parses arguments and sequences one function per command; the
decisions are pure modules (`runs`, `holds`, `pause`, `add`, `batch`, `repos`, `spending`) with table tests;
`ports/t3.py`, `ports/git.py` and `ports/spend.py` are the only modules that import `subprocess`: they
parse the vendor output into frozen dataclasses (`model.py`) and raise one `T3Error`, `GitError` or
`SpendError` (command, exit code, first line of stderr), which `cli.py` prints as one line with exit 1.
`__main__.py` builds the real ports. The port parsers are tested on recorded T3 0.1.12 outputs in
`tests/fixtures/t3/0.1.12/`; `cli.py` is tested with fake ports (`tests/cf_fakes.py`).

`make t3.deploy` installs the package to `bin/cf_pkg/cf/` and `t3/bin/launcher.py` as `bin/cf`.

## Checks (`make verify`)

For `t3/`, `make verify` runs:

- `make t3.test`: `node --test` over `t3/tests`, failing when the line, function or branch coverage of
  `t3/workflows/lib` drops below the literals in the `t3.test` recipe of the Makefile (`--test-coverage-lines`, 99;
  `--test-coverage-functions`, 98; `--test-coverage-branches`, 94; raise them, never lower them);
- `make t3.typecheck`: `tsc --strict`, with the globals T3 injects (`T3`, `Effect`, `Schema`, `Option`)
  declared in `t3/types/t3.d.ts`;
- `make t3.lint`: ESLint (typescript-eslint recommended, plus a ban on tests reading files under
  `t3/workflows/`) and dependency-cruiser (no cycles; `policy`, `watch`, `budget`, `debt` and `livecheck` import no `node:*`, `spend.ts` no `node:*`, `ports/host.ts` only `fs`, `os`, `path`, `url`, and `ports/transcripts.ts` only `fs`, `os`, `path`; only `lib/ports/*` import `node:fs` or `node:os`,
  and the two workflow files keep `statSync` for the mtime of their dynamic imports; the `*-cli.ts` entry files build the host port and may read `process`);
- `make t3.mutation-incremental`: Stryker over `t3/workflows/lib`, re-testing only mutants whose code or
  tests changed since the last run, failing below a mutation score of 80 (`thresholds.break` in
  `t3/stryker.config.json`). The incremental file `t3/reports/stryker-incremental.json` is gitignored (it changes
  on every lib edit), so a fresh worktree has none. A full pass is ~7,100 mutants and took 20 minutes on 2026-11-28,
  so the target keeps one shared copy outside git, `STRYKER_CACHE` (default `~/.cache/code-factory/stryker-incremental.json`,
  override with `make STRYKER_CACHE=<file> ...`): it seeds the local file when that is missing and publishes it back
  atomically after a green run (`t3/mutation/incremental_cache.py`). Stryker keys results by file content, so a new
  worktree re-tests only mutants of changed files; with nothing changed it finished in 42 s. A failed run publishes
  nothing. Warm a new host once with `make t3.mutation`, which also publishes.

For the Python `cf` package, `make verify` also runs:

- `make lint-imports`: import-linter contracts in `pyproject.toml`: only `cf.ports` imports `subprocess`,
  `cf.cli` never imports a port adapter, layers `__main__` > `cli` > `ports` > pure modules > `interfaces` > `model` > `errors`/`jsonvalue`, exhaustive (a new module must be placed);
- `make py.mutation`: mutmut over the pure modules (`t3/mutation/pyproject.toml`; it runs in a `.mutation/`
  copy because mutmut wants a `src/` layout), a full run of about 5 s, failing below 80% killed mutants.
  Survivors: `cd .mutation && uv run --project .. mutmut results`, then `mutmut show <name>`.

`make t3.install` (`npm ci`, exact pins in `t3/package.json`) runs first when `t3/node_modules` is missing
or older than the lockfile. The tooling is never deployed. `make t3.mutation` is the full Stryker run: it
re-tests every mutant and writes the survivors to `t3/reports/mutation.json`; run it after a tooling change or to find tests to
strengthen. A test that only greps source or asserts a mock was called kills no mutant and lowers the score.

## Daily use

```sh
export PATH="$HOME/.t3/workflows/bin:$PATH"
cf init <repo-url> [<name>]   # new repo: clone to /factory/repos/<name>, t3 project add, config/repos/<name>.json
cf add enji-guard-radar "Title" --brief brief.md [--set 'specGate="human"'] [--id T-0200]
cf ls [--all]            # live tasks: id, version, repo, status, detail, title
cf show T-0102           # steps, result
cf answer T-0102 merge | changes "what to fix" | close "why"   # human gate
cf answer T-0102 approve | revise "answers"                     # spec/plan gates
cf answer T-0102 retry | stop                                   # failed agent or code step
cf pause 60 "reason" | cf unpause | cf status                    # global pause switch, pause and holds (raw store: t3 workflow store list cf/)
cf hold <repo> "reason" | cf unhold <repo>                      # repo hold: new runs of <repo> wait
cf merge-batch T-0101 T-0102 ... [--size 10] [--dry-run]       # merge many PRs, deploy once per chunk (L82)
```

Questions also show in the T3 app → Workflows → Needs you. Every agent step is an ordinary thread.

## Batch merge: many PRs, one deploy (`cf merge-batch`, L82)

For a repo whose every push to the base branch builds and deploys (miracare_monorepo). `cf merge-batch T-0101 T-0102 ...` merges the tasks' PRs in the order given, **every one** with
`[skip ci]` on the last line of the squash or merge commit message (`mergeMethod` `squash` or `merge`; `rebase` has no message and is refused), in chunks of `--size` (default `mergeBatch.size` of the repo config, else 10). A chunk is one deploy unit: after its last merge cf
dispatches (`gh workflow run <file> --ref <base>`) each workflow whose `push` filters match the union of the chunk's changed files, waits for those runs, and only then runs the repo's
`postMerge.command` once. Then the next chunk.

```sh
cf merge-batch T-0101 T-0102 T-0103 --dry-run     # prints the plan; merges nothing (it is a run of cf-merge-batch, ends in a few seconds)
cf merge-batch T-0101 T-0102 T-0103 --size 2      # starts the run: cf prints its id; follow it with `cf show <run>`
```

The dry run lists each chunk's PRs, the `gh workflow run` lines, the live test and every refusal. A batch is **refused before any merge** when: the repo is held; `mergeMethod` is `rebase`; the repo's
`runtime.enabled` is on; a task has no open PR on the base; a PR has 3000 or more files; a workflow file cannot be read; or a workflow that the chunk's push starts has no `workflow_dispatch` trigger
(it would never run, since every PR is `[skip ci]`: add the trigger, or list the file in `mergeBatch.ignoreWorkflows` if it needs no run, e.g. a pure test workflow).

```json
"mergeBatch": { "size": 10, "ignoreWorkflows": [], "deployTimeoutMinutes": 60 }
```

**When it stops.** Gates per PR are the YOLO path's: a draft is marked ready, 2 min settle, checks wait 30 min, merge only on passing or no checks.
- *A PR fails to merge, or its checks are red or pending* (conflict, branch protection; a repo that requires up-to-date branches stops at the second PR of a chunk, there is no rebase round): the batch stops. The reason (`cf show <run>`, and the cf-watch STOP alert) lists the PRs merged and deployed in earlier chunks,
  the PRs merged in this chunk and **NOT deployed** (nothing is dispatched, no live test), and the PRs not merged, with the `gh workflow run` lines that deploy what is merged by hand. No hold. Fix the cause and run
  `cf merge-batch` again with the PRs not merged.
- *A deploy run fails, does not finish in `deployTimeoutMinutes`, or the live test fails:* the repo is held (`cf unhold <repo>` releases it) and the batch stops. **No PR is reverted**: the failure does not say which
  of the chunk's PRs broke it. The hold names all of them with their merge commits; revert the culprit (or the chunk) by hand.

Before the first batch on a repo whose workflow gates a job on `github.event_name == 'push'` (miracare_monorepo `storefront.yml`): a dispatch runs the workflow but skips that job, so nothing deploys. The plan warns
(`WARNING ... a dispatch will not run it`); fix the workflow first (a separate PR in that repo). Not verified against live GitHub (no `[skip ci]` merge was run): the first batch is one chunk of two PRs on the smoke repo.

## Pipeline (cf@8 to cf@11)

slot → discuss (spec: goal, acceptance, ambiguity, questions, e2e) → spec gate → plan (if
`planGate` ≠ none) → plan gate → implement → cycle → draft PR → human gate.

- **Gates:** `human` always asks; `auto` asks only when ambiguity > `autoGateMaxAmbiguity` or the
  agent has questions; after a human answer a clear revision passes.
- **Cycle:** rebase on `origin/<base>` (conflicts → implementer) → `verifyCommand` (clean tree,
  commits ahead, exit 0) → `e2eCommand` if set (no rerun) → review in its own worktree with the
  reviewer model (must differ from implementer) → acceptance agent checks each spec criterion
  (if `acceptance`). Any failure → fix in the implementer thread → next attempt. Limits:
  `maxVerifyFixes` per round, `maxReviewRounds` rounds; past them the run stops.
- **Red check (L60):** after verify (and e2e) the test files the branch added or changed
  (`*.test.ts`, `test_*.py` and the like) run one by one on the base's code: a temporary worktree of
  `origin/<base>` with only those files copied in. The spec has `kind: fix | change` (a spec without
  it is a `change`). A `fix` needs one file that fails there (an error counts only for a new file, which
  cannot load on a base that lacks the module it tests); otherwise the implementer gets "no test
  reproduces the bug" like a failed verify, within `maxVerifyFixes`. A `change` is never sent back; the
  results are logged. The command per file is `testCommand` of the repo config (`{{file}}` = the quoted
  path; optional, `null` = built in: `node --test` for `*.test.ts`, `uv run pytest` for Python tests);
  a file with no known runner is `unrunnable` and never counts as red.
- **Human gate:** ask every 2 h; between asks the PR is polled: merged → done, closed → stopped,
  a new GitHub "changes requested" review → treated like `changes`. `changes` → fix → full cycle →
  force-with-lease push. `merge` → ready + merge (`mergeMethod`).
- **Slots:** `maxRunning` runs per repo hold a slot while computing; a run at the human gate gives
  it back and counts toward `wipReviewCap` (new tasks wait while the cap is reached). Slots of runs
  that ended are dropped automatically.
- **Slot order (L85):** waiters get a slot in strict FIFO order per repo: `cf/slots/<repo>/queue` lists run ids in request order. A run joins
  inside its `slot-<phase>-<i>` step and takes a slot only as the head with room, then leaves the queue; a run that comes back after a gate
  or ask joins at the tail. A start slot the review cap refuses keeps its place but the runs behind it pass (`cf/slots/<repo>/starters` marks start waiters). Logs: `queued for a slot`, `slot taken from the queue`.
- **Slots at the other asks (cf@9, L75):** while a run waits on a person at the spec gate, the plan gate or the retry/stop ask of a
  failed agent step, it gives its running slot back too (steps `slot-release-spec-<k>`, `slot-release-plan-<k>`,
  `slot-release-failed-<step>`), logged with the run id and the ask. It is not counted as reviewing. When the answer lets the run go on
  (`approve`, `revise`, `retry`) it takes a slot again (`slot-spec-<k>-<i>`, `slot-plan-<k>-<i>`, `slot-failed-<step>-<i>`; waits
  on `cf-slot` like a start slot, but without the review cap check); on `close`, `stop` or no answer it ends holding none (`onEnd`
  frees whatever it holds, also when it holds none). `"holdSlotWhenBlocked": true` in `config/repos/<repo>.json` (default `false`, a config
  without the field is `false`) keeps the slot through those asks, as cf@8 does. cf@8 ignores the field.
- **A failed step (cf@11, L84):** a step with external I/O (git, GitHub, the runtime, the prompts load) that throws is data, not an engine pause, so the run is not left `paused` holding its slot.
  An idempotent step (`policy.stepClassOf`: rebase, verify, e2e, red check, push, reads, publish-pr, the stack plan and stop) first retries inside the step, 3 more tries waiting 30 s, 60 s, 120 s. A step that must not run
  twice (ready, merge, close, the stack start, the live test and post-merge command) is not retried by itself. Then the run asks (`<step>/failed`, kind `failure`, choices `retry` / `stop`, 3 days): the ask gives the
  run's slot back (`slot-release-failed-<step>`) if it holds one, unless `holdSlotWhenBlocked`; `retry` takes a slot again (`slot-failed-<step>-<i>`) and runs the step again as `<step>#<n>`; `stop` or no answer ends the run
  (`step <step> failed: <error>`). A step that fails while the run waits at the review gate (`pr-poll-<k>`) or before its start slot (`prompts`) holds no slot, so nothing is freed or taken. Answer with `cf answer <id> retry | stop`.
  cf@8 to cf@10 keep the plain step: their failed step pauses the run in the engine with the slot held.
- **Walkthrough page (cf@10, L83):** a run that reaches the human review gate builds the PR's walkthrough page first (steps `walkthrough-*`), so the review ask carries a `Walkthrough` link next to the PR.
  Set the writing agent in `config/repos/<repo>.json` as `"walkthrough": {"instanceId": "...", "model": "..."}` (default: the implementer's model). The repo must gitignore `/.pr-walkthroughs/`, else the run logs
  `walkthrough: <task> PR #<n>: skipped: ...` and goes on. The link needs `CF_WALKTHROUGH_PORT` in the container (`compose.yaml` and the instance override set it from the published port); without it the link is `/<repo>/<n>.html`.
  Skips are log lines that start with `walkthrough:`. The page's proofs list the run's own verify result as `cf verify · <sha>` when it passed at the PR head (L87), whatever the repo's CI does on PRs. To turn it off, point `cf` at cf@9 in `cf.ts` (cf@11 includes the page too: it has to go in a new version) and `make t3.deploy`.
- **Pause:** every agent step checks `cf/pause` and sleeps until it expires. A failed agent step
  whose reason looks like a usage/rate limit sets a 60 min pause and retries (ASSUMPTION: the
  reason text contains "usage limit", "rate limit", 429, "overloaded" or "quota"). Any other
  failure asks retry/stop.
- **End:** slots released; reviewer/acceptance worktrees removed; the implementer worktree and
  branch are removed only when the run completed (merged).

## Runtime check (L61 task 3)

For a repo whose config switches `runtime` on, the acceptance agent judges the product's own Compose stack
running at the verified commit instead of the code alone. Default off: a run of a config without the
block (or with `enabled: false`) has none of the runtime steps. Decision: L61.

```
"runtime": {
  "enabled": false,
  "composeFiles": ["compose.yaml"],   // relative to the worktree, or absolute (required when enabled)
  "profile": null,
  "envFile": null,                     // absolute, e.g. "/run/project.env"; Compose interpolation only, values redacted
  "service": "web",                    // the service under test (required when enabled)
  "readiness": "healthcheck",          // or "running"
  "startTimeoutMinutes": 15,           // above 0, at most 120
  "stopTimeoutMinutes": 5,             // above 0, at most 120
  "baseline": []                       // sentences the merged base must still satisfy (see "Post-merge live check")
}
```

`readiness: "healthcheck"` needs the service under test to define a healthcheck in the Compose model;
`"running"` is the developer's explicit choice to accept a stack without one. `acceptance` must be `true`.
The block is written by hand: nothing proposes or guesses a setup.

**Flow of a run with the switch on**
- Before any agent: `policy.runtimeConfig` judges the block. Any problem (no files, no service,
  unknown readiness, a timeout out of range, `acceptance: false`) stops the run with a reason that names
  every problem. It never falls back to off.
- After the start slot, step `rt-orphans`: cf-owned projects of this instance (`cf-<instance>-pre|post-<run>`)
  whose run is not live are stopped. A live run's project, another instance's and anything not cf-owned
  are never touched. A failed cleanup is logged and the run goes on.
- Before each acceptance round `accept-<c>-<r>` (a retry after an agent failure adds `#<n>` to every name):
  - `rt-plan-…`: `docker compose config` at the worktree. The service must exist, and have a healthcheck for
    `readiness: "healthcheck"`. Setups that defeat project-name isolation (explicit container names,
    fixed host ports, external networks or volumes, binds outside the project) are listed.
  - `rt-lock-…-<i>` (only when something is listed): the repo's runtime lock in the store
    (`cf/runtime-lock/<repo>`), waited for on channel `cf-runtime-lock` or ten minutes, like a slot.
    A lock held by a run that is no longer live is dropped. Without conflicts there is no lock and runs
    go side by side.
  - `rt-start-…`: the worktree HEAD must be the verified commit (else refused), then `up -d --build --wait`
    under the project `cf-<instance>-pre-<run>` (one name per run, so a replay names the stack it has) and the
    join of its network. The step result holds the commit, project, setup, outcome and a redacted log tail.
  - the acceptance agent, with the commit, project, services (DNS name and container port), the log tail and
    the rules (`prompts/acceptance-runtime.md`; the prompt of a run without the runtime check is untouched).
  - `rt-stop-…`: always, after the verdict: leave the network, `down --volumes --remove-orphans`. The
    agent's verdict is written down redacted.
- `onEnd` stops this run's `pre` project and gives the lock back, so an agent error, a stop and a cancel
  leave nothing running. An already-gone project is success. A failed stop is logged and recorded in the
  step result; it never changes the verdict, and the lock is kept until the stack is gone or the run ends.

**What sends back and what stops the run**
- The product does not start (`failed`, `timedOut`, or Compose cannot read the setup at this commit): a
  failed acceptance round, the implementer gets the redacted log tail, bounded by `maxReviewRounds`.
- No Docker binary or daemon, no usable `CF_INSTANCE`, a refused request (a directory the host daemon cannot
  see, a HEAD that is not the verified commit), a failed join of the network, a service the model lacks or
  a healthcheck it lacks for `readiness: "healthcheck"`: the run stops with that reason. A model problem can
  only be seen once the implementer's worktree exists, so it stops the run after implement, not before it.
- Nothing here is ever a pass. The round bound ends a product that never starts.

**Redaction.** The port redacts with every value of `/run/project.env`, `/run/secrets/*` and the block's
`envFile`. cf redacts what it writes itself: step results, the brief, the fix feedback, the PR body. The PR
body gets one `Runtime check` line (commit, project, services, verdict). Residuals: what an agent returns is
journaled by T3 before cf sees it, so cf cannot redact the journal copy of an agent's own report; the
rules in the prompt and the redaction are accident guards, not access control (L61).

**Not proven by `make verify`.** The decisions and the step order are, on the fake engine and the fake
runtime (`t3/tests/pipeline-runtime.test.ts`). The real Docker lifecycle is the operator's live test on the
`spike` instance. ASSUMPTION, not exercised against a real T3 here: `onEnd` runs on a cancel and waits for a
step that is in flight (`.ai_skills/t3-workflows/SKILL.md`), so a cancel during `rt-start` stops the stack
only after the start returns. Rollback: `enabled: false`, or no `runtime` block; the run then has no runtime steps.

## Post-merge live check (L61 task 4)

For a repo with `runtime.enabled`, a run checks the product running on the commit that is really on the base branch after the
merge, whatever merged it: the YOLO merge, a person's `merge` answer at the human gate, or a merge the run only sees on GitHub (the
YOLO checks wait, or the human gate's poll). It replaces `yolo-live` and its revert steps on that path. A run that ended before the
merge, or a merge after the run ended, is not checked. With the runtime off nothing changes: YOLO still runs `yolo-live`, the L54
revert and hold, and the human gate ends as before. Decisions: L61, L54.

`runtime.baseline` is an optional list of plain sentences the developer writes: what must still hold on the base (`"login with the
test user works"`, `"the list page shows the seeded rows"`). Empty or missing: the agent checks that the service under test
answers and is healthy. A blank sentence or a non-list is a config problem and stops the run before any agent, like every runtime
problem.

**Flow** (every step name starts with `pm-`; the lock steps are `rt-lock-pm-<i>`)
- `pm-base`: reads the PR (its merge commit), fetches the base, takes the tip of `origin/<base>` at that moment and requires the merge
  commit to be an ancestor of it. Then a detached worktree of that very SHA under `CF_LIVE_ROOT`, a direct child
  `cf-post-<run>` (the removal guard of T-0168 applies with `CF_LIVE_ROOT` as the root). The step records the tip, the merge
  commit and the directory. No `CF_LIVE_ROOT`, a merge commit that is not on the base (not merged there yet, or the base was
  rewritten), GitHub reporting none, a fetch or a worktree that fails: the check cannot judge.
- `pm-command` (only when `postMerge.command` is set; the 'human' path runs it too, with the runtime on): the command in that
  worktree under `postMerge.timeoutMinutes`.
- `pm-plan`, `rt-lock-pm-<i>` (only for a setup that cannot run beside another, the same repo lock as before the merge), `pm-start`:
  the stack of that worktree under the `post` project name `cf-<instance>-post-<run>`, joined by cf.
- agent `live-check` (the reviewer's model, `prompts/live-check.md`, one attempt, in its own T3 worktree of the SHA): gets the SHA, the PR,
  the task's acceptance criteria, the baseline sentences, the services' DNS names and ports, a redacted log tail and the rules of the
  acceptance agent. It must report with evidence: `isLive` (the change works on this commit), one entry per acceptance criterion
  (`isUserVisible` false for one nobody can see in the running product), one per baseline check.
- `pm-stop` after the agent, always (whatever the outcome), then `pm-drop` (the worktree). `onEnd` stops the `post` project and removes the
  worktree again, so an error, a stop, a timeout or a cancel leaves nothing running.
- Everything cf writes (step results, the hold, log lines, the stop reason) passes the port's `redact` first. One log line per branch
  names the run, the PR, the SHA and the project.

**The three outcomes** (`policy.postMergeVerdict`, a pure function with table tests)

| Outcome | When | What the workflow does | What the operator does |
|---|---|---|---|
| `pass` | the command passed (or none), the stack started, the report confirms everything with evidence | run ends `merged, live check passed` | nothing |
| `broken` | the command failed; the setup cannot be read at the merged base, or the stack failed or timed out; the agent reports the change not live, a user-visible criterion or a baseline check not met | opens the revert PR (GitHub's own `revert`, else `git revert` of the merge commit), sets the repo hold (`reason`, PR, revert PR, run id), stops the run naming them. **Never merges the revert PR.** | after the live test of the revert PR on `spike`, merge it, then `cf unhold <repo>` |
| `cannot-judge` | no `CF_LIVE_ROOT`; the runtime is unavailable or refused (no Docker, no `CF_INSTANCE`); the merge commit is not on the base; the worktree or the join of the network failed; the agent errored or timed out; the report leaves an item out or gives no evidence for one | sets the repo hold with that reason, stops the run. **No revert PR** (nothing shows the base is broken) and no pass | fix the cause, look at the base by hand, then `cf unhold <repo>` |

Both held outcomes stop every new run of the repo at its start slot until `cf unhold`. The hold reason in `cf hold` / the cf-watch alert
says which outcome it was. The check runs on the tip, not on the merge commit, so a later change that broke the base can be
blamed on a PR that is not the culprit: read the evidence before merging the revert PR.

**Not proven by `make verify`.** The decisions and the step order are, on the fake engine, fake git, GitHub and runtime
(`t3/tests/pipeline-post-merge.test.ts`, the table tests of `post-merge-policy.test.ts`). The real Docker lifecycle and a real revert
after a human merge are the operator's live test on `spike`. `pm-base` reads the PR and
prepares the base up to 6 times, 10 s apart, while the outcome is `not-on-base` (no `mergeCommit` yet, the fetch does not see the merge
yet); a merge queue slower than about a minute is still `cannot-judge`. ASSUMPTIONS, not checked against the real systems: for a `rebase`
merge GitHub's `mergeCommit` is the last rebased commit, which is on the base; T3 accepts a commit SHA as the `baseRef` of an agent's
worktree; `onEnd` runs on a cancel and waits for the step in flight (as for the runtime check). The live-check agent is not
held by the spend limit (a merged PR must not stay unchecked), only by the global pause. Rollback: `enabled: false`, or no `runtime`
block; the run then has no post-merge check.

## Live test of the runtime on a Docker host (L61)

`make verify` cannot prove the Docker lifecycle: the factory container that runs the tasks has no daemon. The proof is this
test on a separate instance with host Docker access (`instances/example/README.md`, "Host Docker access"), called `spike`
here. Keep `runtime.enabled` off for every real repo until steps 1 to 5 pass; record the results in L61.

1. **Socket and binds.** `docker logs factory-spike | grep host-docker` says `on`; `docker exec factory-spike docker ps` works; a file
   written under `/home/factory/cf-live` inside the container is readable through `docker run -v <that path>:/p busybox cat /p/<file>`.
2. **Port contracts.** Inside the container, after `cf init` of `code-factory-smoke`:
   `make -C ~/code-factory contract.live SCENES="docker smoke-product"` passes with no scene skipped, and `docker compose ls -a`
   shows no `cf-spike-*` project afterwards.
3. **A real task.** `code-factory-smoke` with `yolo: true` and the `runtime` block on (`composeFiles: ["compose.yaml"]`,
   `service: "web"`, `readiness: "healthcheck"`, one `baseline` sentence: the page contains `code-factory-smoke: live`). A task that
   adds a line to `site/index.html` shows `rt-plan`, `rt-start`, `accept`, `rt-stop`, then `pm-base`, `pm-start`, `live-check`,
   `pm-stop`, and ends `merged, live check passed`.
4. **A broken task.** A task that replaces the page (so the baseline sentence fails after the merge) ends `stopped`, with a revert
   PR open and not merged and `cf/hold/code-factory-smoke` set. The operator merges the revert PR and runs `cf unhold`.
5. **Orphans and a restart.** With a stack named `cf-spike-pre-deadbeefdeadbeef` and one named `unowned-probe` started by hand, and
   `docker restart factory-spike` while an `accept-*` step runs: the first stack is removed by `rt-orphans` of the next run, the
   second is untouched, the interrupted run replays without a second stack and leaves no `cf-spike-*` project.
6. **Numbers.** Cold and warm `make factory.build` time, RAM (`docker stats`) and disk (`docker system df`) during step 3, and
   what `docker inspect` shows for the factory container and a product container.

## YOLO mode (cf@3, L54)

`yolo: true` in `config/repos/<repo>.json` (default `false`; a config without the field is `false`)
lets a task go from brief to merged and live-tested with no human, unless the agent has open
questions. New runs start on cf@11 (`cf add` and `cf-debt`, L84); cf@8, cf@9 and cf@10 stay registered until their runs end (L75, L83); cf@2 to cf@7 were removed when no run of them was unfinished (`cf ls` shows the version of each run).
`yolo: false` is cf@2's pipeline step for step (plus the hold check below).

- **Gates:** `specGate`/`planGate` `human` act as `auto`; `none` stays none. An auto gate still asks
  on open questions or ambiguity > `autoGateMaxAmbiguity`: `cf answer` and cf-watch work as always.
- **PR:** ready → 2 min settle → wait for checks (30 min) →
  `passing`/`none`: merge (`mergeMethod`); `failing`: the implementer gets the failing check
  names and links, fixes, full cycle, force-with-lease push, wait again (at most
  `maxReviewRounds` rounds, then the run stops); `pending` or timeout: the normal human PR gate;
  merged elsewhere: completed; closed: stopped.
- **Conflict at merge:** if GitHub refuses the merge (L62: the refusal is caught and read inside the one step `yolo-merge-N`, so the run does
  not pause and the step's journaled value is the verdict) the run reads the PR's `mergeable`/`mergeStateStatus` (GitHub computes
  this lazily, so it reads up to 6 times, 10 s apart, until `mergeable` is known, and a read still `UNKNOWN`
  counts as a conflict when the refusal says "merge conflicts"). A conflict
  with the base, or a base that moved (`BEHIND`), is a fix round: the cycle rebases first and hands
  rebase conflicts to the implementer, then verify, review, acceptance, force-with-lease push,
  settle, checks wait, merge again. It counts with the failing-checks rounds toward
  `maxReviewRounds`, then the run stops. Any other refusal (blocked, unknown, ...) goes to the human PR
  gate, with the GitHub error in the question data (`mergeRefused`). Runs that passed the old
  `yolo-merge` step before this change replay onto `yolo-merge-N`, which finds the PR merged.
- **`postMerge`:** `{ "command": "<sh>", "timeoutMinutes": 30 }`, default `command: null` (no live
  test). After the merge the command runs with `sh -lc` (the server's PATH is put in front, since a login
  shell resets it and drops `t3`; the same for `verifyCommand` and `e2eCommand`) in a fresh detached worktree of
  `origin/<baseRef>` (`$CF_RUN_TMP/cf-live-<run>`, the OS temp dir when unset, L79; removed after the step and in `onEnd`). The step is safe
  to run twice: a deploy inside the command reloads the runtime, which re-runs the step.
- **Live test failed:** the run opens a revert PR (`pullRequests.act(pr, "revert")`; fallback:
  `git revert` of the merge commit on `cf/<id>-revert` and `gh pr create`), sets the hold
  `cf/hold/<repo>` and stops, naming the PR, the revert PR and the hold. The workflow never merges the
  revert PR: merge it yourself after its own live test, then `cf unhold <repo>`.
- **Hold:** every cf@3 run, `yolo` or not, waits before its start slot while `cf/hold/<repo>` is set
  (re-check every 10 min; `cf unhold` sends one signal, which wakes one waiting run at once, the
  others notice within 10 min). `cf hold <repo> "reason"` sets one by
  hand; `cf status` lists holds (`t3 workflow store list cf/hold/`).
- **code-factory itself:** `"postMerge": { "command": "t3/bin/live-check.sh" }`. It deploys
  (`make t3.deploy`) unless the deployed files already equal the tree, waits up to 90 s for a
  "Workflows registered" log event that lists every `name@version` of `t3/workflows/*.ts` (a deploy of
  `cf.ts` then `cf-watch.ts` logs an event in between that lacks `cf-watch@1`; it keeps waiting), fails if
  one stays missing or a file "was not loaded", then starts a manual `cf-watch` and `cf-debt` run (key
  `live-check/<sha>/<name>/`) and waits up to 5 min for both to end `completed` or `skipped`. A manual
  `cf-debt` run feeds debt as usual. The T3 loader reloads only when a workflow file changes: a deploy that
  leaves every deployed top-level file byte-identical (only `bin/cf` or prompts changed) gets no new event, so
  live-check uses the latest one instead of waiting. The server log rotates (10 MB, 10 files, about two hours under load), so steps 2 and 3 leave `~/.t3/workflows/REGISTERED` next to `DEPLOYED`: the hash of the deployed top-level files, the event time and the registered list. With no reload expected and no event left in the log, a record of the same hash stands in for it; after a reload only a newer event counts, and an event in the log always wins. The record proves the server registered these bytes, not that it still has them after a later restart: step 3's load failures and step 4's real runs cover that. "Deployed equals the tree" means every top-level file
  byte-equal minus its stamp and no extra deployed `*.ts`. No T3 restart. **After the PR that introduces cf@3 merges, run
  `t3/bin/live-check.sh` by hand from a fresh `origin/main` tree, twice (the second run must skip the
  deploy):** it was never run against the live T3, since from an unmerged branch it would redeploy the
  live factory.
- **PATH:** commands run as `sh -lc 'PATH=<server PATH>:"$PATH"; export PATH; <command>'`. A hand-written
  `PATH=...` prefix in the live config's `verifyCommand`/`e2eCommand`/`postMerge.command` can be dropped.
- **Turn it on:** add `"yolo": true` (and `postMerge`) to the live config by hand; the next `cf add`
  or fed task starts YOLO. **Off:** `"yolo": false`; runs already started keep their payload's value.
- Residuals: a repo with no CI merges on `none` after the settle; a run waiting on checks keeps its
  run slot; the `revert` action is first proven on a live run.

## Spend limits (cf@3, L55)

Off by default. In `config/repos/<repo>.json`:

```json
"budgetUsd": { "perTask": 5, "perDay": 40 }
```

`null` (or a missing field) turns a limit off; with both off cf@3 adds no step and reads nothing.
With a limit set, each agent step is preceded by a `<n>/budget?` step (result `{ taskUsd, dayUsd,
verdict, note }`, see `cf show`):

- **`perTask` reached:** the run stops; the reason holds the task's spend and the limit (cf-watch
  alerts on stopped runs).
- **`perDay` reached:** `cf/pause` is set until the next 00:00 in `config/alerts.json` `timezone`
  (default `Asia/Singapore`), reason with spend and limit (cf-watch alerts on pause on/off); every
  agent step waits until then. `cf unpause` ends it early: runs waiting on the pause wake at
  once (L57).
- **Checked before a step, not during it:** one long step can overshoot.

How spend is computed: Claude Code writes `~/.claude/projects/<cwd>/<session>.jsonl`; a cf agent
thread runs in a worktree `cf-T-NNNN-…`, so a task's spend is every transcript in a dir containing
`cf-T-NNNN-`, and today's spend is every message dated today (in `timezone`) in any `cf-T-` dir. A
message repeated once per content block counts once (by `message.id`). Tokens are priced per model
(USD per 1M tokens: input, output, cache read, cache write 5 min, cache write 1 h): defaults in
`lib/budget.ts` (Sonnet 5.5, Opus 5.5, Haiku 5.5), overridable per model in an optional
`config/prices.json`:

```json
{ "claude-opus-5-5": { "input": 4, "output": 20, "cacheWrite5m": 5, "cacheWrite1h": 8, "cacheRead": 0.2 } }
```

A model without a price counts at the dearest known price and is named in the step's `note`.
**Not priced:** Codex and any other provider (their usage is not read), and Claude sessions outside
cf worktrees (they do not count towards the day figure). If the transcript layout changes, spend
reads as zero and the limits do nothing; `cf spend` shows it.

`cf spend [T-NNNN ...]` prints today's spend and each task's (default: live tasks). Check:
T-0108 = $11.34 (10 sessions, 200 messages), the same as the sum of Claude's own `cost-state` records.
Rollback: set both limits to `null`.

## Alerts and debt

- `cf-watch` every 5 min, one `watch` step. Its result lists what it sent, retried or skipped.
  - **Message shape (fixed in code, T-0144).** Line 1 `[TAG] T-NNNN <title cut to 50 chars>`,
    optional line 2 with the one fact (cut to 120 chars), optional line 3 with one command or link.
    Tags: `[Q]` new question, `[Q×N]` reminder (header `[Q×N] N open`), `[AM]` morning digest, `[STOP]`, `[PAUSED]`,
    `[PAUSE]` / `[PAUSE off]` (usage pause), `[HOLD]` / `[HOLD off]` (repo hold), `[DISK]` / `[DISK ok]`,
    `[LOAD]` (workflow file not loaded), `[IMG]` (image stale). `[Q]`: line 2 `<gate>: <choices>`, line 3 the
    question text (cut to 120) or else the PR link. `[STOP]`/`[PAUSED]`: line 3 `cf show T-NNNN`.
    Reminders and the digest list one line `T-NNNN <gate>: <choices>` per question, 10 at most, then `+N more`.
  - **New question: at once, at any hour.** Questions come from `t3 workflow questions --json`, cf runs only; if
    that command fails the pass sends no question alerts and says so. One question is one
    identity: PR-gate re-asks (`human-1`, `human-2`, …) for the same commit are the same
    question; a new commit, a revised spec (`spec-gate-2`) or a re-failed step is a new one.
  - **Reminders** for a question still open, every `reminderEvery`, only inside `workHours` in
    `timezone` (any IANA zone, DST included). The first pass inside working hours after one
    outside sends one digest of every open question, which counts as each one's reminder; other
    due reminders share one message. An answered question is never reminded; its state stays
    until its run ends (a PR-gate timeout briefly closes `human-K` before `human-K+1` opens).
  - **Once each, any hour:** a `cf` run stopped in the last 24 h (with its reason), a paused run
    (`detail`, once per run and detail), the usage pause `cf/pause` turning on or off, a repo hold
    `cf/hold/<repo>` turning on (repo, reason, PR, revert PR) or off, a
    workflow file that failed to load, `diskPath` below `diskMinFreeGb` (and again when back
    above), and an image that lags `origin/main` on `t3`, `infra` or `Makefile` for over 2 h
    (once per `origin/main` sha; needs `~/code-factory/t3/REVISION`, else the step result says
    the check was skipped). The step never runs `git fetch`: it compares with the local
    `origin/<base>` ref as it is (cf steps and `cf-debt` fetch it often, and a fetch every 5 min
    could take the ref lock from a cf rebase step), so lag shows up a little late.
  - **Load failures:** T3 0.1.12 has no API for them. T3 logs `A workflow definitions file was not
    loaded` as an event in `~/.t3/userdata/logs/server.trace.ndjson` (rotated into `.1`); the
    step scans those two files.
  - **Delivery.** A send counts when Telegram answers 2xx with `ok: true`; with no token file or
    chat it is only logged, which also counts. Only a counted send is written to the ledger, so a
    refused or failed one is sent again on the next pass. A thrown `fetch` never fails the step.
  - **Config** `config/alerts.json` (missing fields take these defaults): `telegramTokenFile`
    (`/run/secrets/telegram_token`) and `chatId` (the bot must be in that chat), `reminderEvery`
    `"30 minutes"`, `workHours` `"09:00-21:00"` (`"22:00-06:00"` crosses midnight; start
    inclusive, end exclusive), `timezone` `"Asia/Singapore"`, `diskMinFreeGb` `1`, `diskPath`
    `"/factory"`. A `timezone`, `workHours` or `reminderEvery` that is present but malformed (unknown
    zone, text that does not parse) takes its default, is named in the pass report and sends one
    `[CFG]` alert per changed set of bad fields (ledger `settings`). `questionStaleHours` is gone. The token is read at send time and never
    journaled, logged or returned (L51 "Alerts", amends L26). Set `telegramTokenFile` to null for
    store-only alerts.
  - **Ledger** `t3 workflow store list cf/alerts/`: `q/<identity>` (question state), `run/<id>/…`,
    `pause`, `hold/<repo>` (`on:<since>` / `off`), `disk`, `image/<sha>`, `load/…`, `settings` (`ok` or the rejected field names), `last-pass`. Each pass deletes the `image/<sha>` keys of an older
    origin/main head and the `run/<id>/…` keys whose run left the stopped window or ended, and the `load/…` keys alerted before the log scan start (previous pass minus 30 min; `prunableLedgerKeys`). The old flat `cf/alerts/<run>/<status>/<slug>`
    and `cf/seen/*` rows are no longer read or written; delete them by hand
    (`t3 workflow store delete <key>`) when you like.
- `cf-pr-sync` every 5 min (L81): a cf run waiting at the PR review gate (`human-<k>`) whose PR is merged or closed on GitHub has its question
  withdrawn (`t3 workflow withdraw`), so it polls at once and ends `merged on GitHub` / `PR closed on GitHub` and frees `cf/slots/<repo>/reviewing`
  instead of waiting out the gate's 2 hours. Only `merged` and `closed` act; an open PR, an unreadable one and a repo without `project` are left alone.
  Paused and held repos are still synced. Config in `config/alerts.json`: `prSyncEvery` (`"5 minutes"`, read when the file loads: applies after the next deploy
  or restart) and `prSyncMaxReads` (`20` PR reads a tick; the rest are logged `deferred` and read in turns); a malformed value takes its default and shows in the tick's result.
  Result lines (`withdrawn`, `read failed`, `withdraw failed`, `deferred`); a tick with only open PRs ends `skipped`. Deploy: `make t3.deploy` while no long step runs.
  Rollback: delete `~/.t3/workflows/cf-pr-sync.ts`.
- `cf-debt` hourly: for repos with `debt.enabled`, starts one `cf` run per `*.md` under `debt.dir`
  at `origin/<base>` while fewer than `debt.maxQueued` fed runs are in work: live runs at the PR review gate
  (`cf/slots/<repo>/reviewing`) are not counted, a run at a spec gate, plan gate or failed-step ask is (L78). Best-ranked item first,
  like the Python feeder: `Severity:` (blocker, must, nice, missing), then `Effort:` (low, high,
  missing), then `Date:` (older first, missing last), then path. `debt.prefer: "effort"` swaps
  the first two keys (default `"severity"`). Run key `cf/<repo>/debt/<path>/` makes each item
  start at most once. An item still listed whose run ended (stopped, cancelled, failed, or completed with the
  file left in `active/`) is never restarted; the `feed` result carries a `stalled: <repo>: <path> <task> <status>`
  line for it every pass and the watcher lists it for the human (L73).

## Watcher shifts (L63, L64)

`cf-watcher@2` ticks every 20 min. A tick reads the shift in a `step.try`; if `cron` holds no shift it ends `stopped`
with `no open shift` (never `skipped`, so the runs stay in `t3 workflow list`). Otherwise one `thread` step finds the shift's one
thread (id at `cf/watcher/thread/<shift>/<date>`) and ends the run at once, with no agent step and no wait for the watcher's turn:

- no key: `t3 thread start` in the code-factory checkout (model from `watcher.json`, title `cf-watcher: <shift> <date>`) with the full brief, key written. cf-tg starts the thread the same way when a message finds none, so the start is under a lease (`cf/watcher/thread-lease/<shift>/<date>`, L69): a tick that finds the lease held ends `stopped` and wakes the thread next time;
- thread idle: `t3 thread send <id> "wake: tick at <iso>"`; the watcher runs one pass of `.ai_skills/watcher/SKILL.md` and ends its turn;
- thread in a turn (a human is chatting, or the last wake still runs): nothing sent, the run ends `completed` with `thread <id> is in a turn; no wake sent` (a normal tick, no alert);
- thread gone (the server says so): a new thread, key overwritten; thread unreadable (server down): `stopped`, nothing started.

**Talk to the watcher** by opening that thread in the T3 UI (title `cf-watcher: <shift> <date>`, id: `t3 workflow store list cf/watcher/thread/`)
and typing: it answers and acts within the skill's limits. A bad `watcher.json` or a failed thread call ends the run `stopped` with the reason;
the run never pauses for a person.

**Talk to the watcher from the phone (L68).** `cf-tg@1` ticks every minute and runs one cycle of at most 56 s (a store lease `cf/tg/lease` keeps two cycles from acting at once): it long-polls its own bot and hands each
message from the operator to the shift's thread as `[telegram] <text>`, one at a time, in order (a busy thread: the message waits; no open shift:
the day's thread is started). The chat shows `typing` every 4 s until the thread's final reply is sent back as a reply to the message; a failed or
timed-out turn gets one short error line. Set in `config/alerts.json`: `telegramChatTokenFile` (a bot token file, mode 0600 or a read-only root file such as
the Docker secret `/run/secrets/telegram_token`; the alert bot is fine, one poller per token, so one bot per instance, L71), `chatId` (shared with cf-watch) and `telegramOperatorId` (your Telegram user id); until all three are set the tick ends `skipped`
(`chat bridge off: <key> not set`; skipped runs stay out of `t3 workflow list`) and cf-watch alerts once. A tick whose cycle ran and accepted, dropped, sent and replied to nothing also ends `skipped` (the summary line is the reason); one that did any of them ends `completed` with its summary. A broken config, a failed poll or a held lease still end `stopped`. State: `cf/tg/state` (`{offset, queue}`); Telegram traffic of a shift:
`t3 workflow store list cf/watcher/log/<shift>/<date>/telegram` (ids and a text digest only).
`cf-watch` alerts (`[WATCHER] tick stopped`) on any `stopped` tick except `no open shift`, once per reason per local day, not per tick.

- **Schedule** `config/watcher.json`: `{ "instanceId", "model", "shifts": [{ "name", "from", "to" }] }` (`HH:MM`, `from`
  inclusive, `to` exclusive, `from` after `to` wraps midnight, first match wins, names are lowercase letters, digits and dashes).
  The time zone is `timezone` of `config/alerts.json`. Example: `t3/workflows/config.example/watcher.json` (night 22:00-08:00, day 08:00-22:00).
  A shift's date is the date it started on, so a night shift keeps one key after midnight.
- **Override** `cf/shift/watcher = {"until": "<iso>", "holder": "<cron | thread id | none>"}`. Live until `until`, then the schedule holds again;
  without `until` it never expires (delete the key to end it). One holder acts at a time.

```sh
# start a shift now (outside the schedule too) for 8 h
t3 workflow store set cf/shift/watcher '{"until":"2026-11-29T06:00:00Z","holder":"cron"}'
# hand over to a chat session: it plays the skill and passes its own thread id as holder; the clock then stops each tick
t3 workflow store set cf/shift/watcher '{"until":"2026-11-29T06:00:00Z","holder":"<thread id>"}'
# stop the watcher (clock and sessions report only)
t3 workflow store set cf/shift/watcher '{"until":"2099-01-01T00:00:00Z","holder":"none"}'
# back to the schedule
t3 workflow store delete cf/shift/watcher
```

- **Read** the log and the report: `t3 workflow store list cf/watcher/log/` (entries `{at, item, action, outcome}`, one key per
  `<shift>/<date>`; `outcome` starting `open:` carries over to the next pass) and `t3 workflow store list cf/watcher/report/`
  (`did`, `open`, `forTheHuman`: only what the watcher cannot do). An ended shift whose thread never ran has no log; it still gets a report with `open: ["no watcher thread ran"]`. `t3 workflow list` shows the `cf-watcher` runs; a
  failed tick shows as `stopped` with its reason; a busy one (`... is in a turn; no wake sent`, normal while you chat) as `completed`.
- **Feeding an empty repo (L65).** For each repo in this instance's `config/repos/*.json` with `debt.enabled: true` (L74; no other repo is fed), when the repo has no live or queued run, the watcher (one task per pass) first turns an idea
  on `origin/main` that has the line `Ready: yes` into one task (`cf add <repo> "<idea title>" --brief <idea file>`) and writes
  `cf/watcher/fed/<repo>/<idea file name>` = `{task, run, at}`; with no ready idea it files 3-4 debt items from the repo's `docs/tech_debt/TEMPLATE.md` and merges the docs PR,
  and `cf-debt` queues them. You mark an idea ready by editing its `Ready:` line (the template default is `Ready: no`); the watcher never edits idea files.
  `t3 workflow store list cf/watcher/fed/` shows what was fed; delete a key to let the watcher feed that idea again. `debt.enabled` and `maxQueued` of a repo
  stay yours (`config/repos/<repo>.json`): `debt.enabled: false` takes the repo out of the feeder altogether, ideas included.
  A repo without `docs/tech_debt/TEMPLATE.md` or `docs/ideas/TEMPLATE.md` on `origin/main` (enji-guard-radar had neither at L65) first gets both, copied from code-factory's, in a watcher docs PR; its debt items follow the next pass. Radar has both since its PR #77.
- **Guardrails.** `.claude/settings.json` denies force push (`--force`, `-f`, a `+refspec`), `git reset --hard` and edits under `~/.t3/workflows/config/**` for sessions
  started in the repo. Not machine-enforced, only in the skill: never merge a revert PR, never approve a task with an external blocker.
  Read the shift log to catch a breach.
- **Deploy.** `make t3.deploy` installs `cf-watcher.ts` and seeds `config/watcher.json`; edit that file for your model and shifts.
  A tick in flight is re-run by a reload; the thread step reads the key first, so it does not start a second thread.
  The first live shift is an operator step: deploy when no `cf` run is mid-agent (the reload re-runs in-flight steps), check
  `t3 workflow list` for `cf-watcher@2`, then set `cf/shift/watcher` to `cron` and read the next tick. To try the file without touching
  the live server, copy `cf-watcher.ts`, a `lib/` symlink and a `config/` into the `workflows/` of a second `t3 serve --base-dir <tmp>`
  (the method of `t3/tests/live/throwaway-t3.ts`) and `t3 workflow start cf-watcher ... --base-dir <tmp>`.

## Troubleshooting

- `t3 workflow show <run> --json` — failing step and error. Fix the cause, `t3 workflow resume <run>`.
- File did not load: Workflows page shows the error; or grep the server log for `not loaded`.
- Changing `cf.ts` while runs are live: bump `version` and keep the old body until `cf ls --all`
  shows none of its runs unfinished (cf@8 to cf@11 are registered, one body in `lib/pipeline.ts` switched on `version`; keep the `version` literal in the `workflow(` call in `cf.ts`, live-check reads it from there). Never rename, reorder or
  re-type steps of a live version. Prompts are pinned per run, so editing them is always safe.
- Every `WorkflowRuntime.reload` (any change in `~/.t3/workflows`, so every deploy) interrupts all
  in-flight `step`/agent activity and re-runs it from the start. Replay keeps this safe but wastes
  long steps (a verify ran 11 attempts while files were edited). Deploy when no long code step
  (verify/e2e) runs: `t3 workflow list`, status `running`.
- Since L56 the container entrypoint runs `make t3.deploy` from the image's commit only when the
  volume's `~/.t3/workflows/DEPLOYED` (`<sha> <commit time>`) is missing or older than the image's
  commit; a newer deploy from `main` survives a T3 restart. Force the image's commit: delete `DEPLOYED`.
- T3 upgrade: `~/.local` (where `t3` is installed) is not on the persistent volume; the version is
  pinned in `infra/factory/Dockerfile` (`T3_VERSION`). Back up `~/.t3/userdata/statev2.sqlite`
  first: T3 migrations are one-way.

## Contracts against the live systems (`make contract.live`, `make contract.record`)

`t3/bin/live-check.sh` (code-factory's `postMerge.command`) ends with `make contract.live` (step 5). It runs one scene
per port against the live system the port wraps (`t3/tests/live/`), after the deploy and the cf-watch/cf-debt runs:

| scene | what it asks | needs |
|---|---|---|
| `host` | the deployed `config/repos/*.json` (each has a `project`), `alerts.json`, free disk of its `diskPath`, the deployed prompts, `PATH` | the deployed config dir |
| `t3cli` | `t3 workflow list/show --json` on the live server (typed runs and steps; an unknown run fails), open questions | `t3` and a server |
| `t3log` | the newest `Workflows registered` event of the live server log, if the rotated files still hold one, lists `name@version` names; none in the window passes and logs `no registration in window` (a merge that deploys nothing logs no event) | the T3 log dir |
| `transcripts` | a real Claude transcript read of the last 7 days: its usage lines parse | a cf transcript |
| `git` | the git contract (`tests/git-real.test.ts`) on temp repos | `git` |
| `notify` | **one** Telegram message `[TEST] code-factory contract.live <time>` to the configured chat | token file and chat id in `alerts.json` |
| `docker` | the product runtime port against the host daemon (L61): a throwaway one-service stack under `CF_LIVE_ROOT`, described, started, joined (an HTTP request to its service name returns the bind-mounted file), redacted logs, listed, a non-cf stack refused by `stop` and left alone, stopped; everything it made is removed in a `finally` | `docker`, a daemon that answers, `CF_INSTANCE`, `CF_LIVE_ROOT` |
| `smoke-product` | the smoke repo's own Compose product through the runtime port (L61 task 5): a detached worktree of `origin/<base>` under `CF_LIVE_ROOT` (repo-ops `prepareBase`, as the post-merge check makes it), the setup judged as the pipeline judges it (`runtimeConfig` of the smoke config's enabled `runtime` block, else `compose.yaml` / `web` / `healthcheck` / 5 min start; `runtimeModelProblems`; no isolation conflict), started in the `post` phase, joined, an HTTP request to `http://web:8080/` returns `code-factory-smoke: live` (the bind mount of the worktree resolved on the host, the stack's DNS and the network join), logs, stopped and gone from `listOwned`; the stack, the worktree and its git registration are removed in a `finally`, and a cleanup that fails fails the scene naming what was left. Project name and directory come from the scene's own run id, so two merges do not collide | `docker`, a daemon that answers, `CF_INSTANCE`, `CF_LIVE_ROOT`, the `code-factory-smoke` repo config and its project checkout with a reachable `origin` (skipped without) |
| `github` | on `code-factory-smoke`: a draft PR (port `createPr`, `findPrForBranch`, `readPr`); `T3.pullRequests.act` marks it ready and merges it (squash) and `T3.pullRequests.wait` (`until: "checks"`) answers for the merged PR, each in a run of a probe workflow (`t3/tests/live/pr-probe.ts`) on a throwaway second T3 server that has the smoke checkout as a project; `gh` comments; the pipeline's `revertByGit` opens the revert PR, which is merged: the base branch is as it was (a file `contract/<stamp>.txt` comes and goes) | `gh` logged in, the smoke repo config, `t3` on `PATH` and a second server that comes up (skipped without) |
| `engine` | the engine adapter (`createT3Engine`) in a probe workflow (`t3/tests/live/engine-probe.ts`) on a throwaway second T3 server with its own temp `--base-dir` and port, never the live one: a step, a store entry, a failing `stepTry`, a wait that times out, `signalAll`, `runs`, `title` and `tags` through `effectOf`; the run must complete with the expected result; a second probe run is stopped under its `wait` by a restart of that server on the same data directory and, once the channel is signalled, must complete with no step run twice (about 60 s; the server and its directory are removed afterwards) | `t3` on `PATH` and a second server that comes up (skipped without) |
| `threads` | the thread-ending port (`createThreadEnder`, L76) on a throwaway second T3 server: an agent thread starts a background process and waits on it (`waiting`); the port ends it through `/mcp` `t3_thread_interrupt`; T3 must then show the thread out of its turn and the process must be gone (about 30 s; the server and its directory are removed afterwards) | `t3` on `PATH`, a second server that comes up, `CLAUDE_CODE_OAUTH_TOKEN` for its agent (skipped without) |

A scene is tried up to 3 times with growing pauses; the output has `attempt k/3 failed: <error>` per failure and
`FAILED after 3/3 attempts, last error: ...` for a lost one, and a failed attempt is cleaned up before the
next: if its first PR merged and the file is still on the base branch, the revert PR is opened (or found) and merged first, then open PRs are
closed and branches deleted, so smoke's `main` is as it was even after a failure mid-scene. Any failed scene makes `make contract.live` exit 1, hence `live-check.sh` exit 1, hence the post-merge path of YOLO:
alert, hold, revert PR. A scene whose secret or system is absent prints `skipped: <what is missing>` and does not fail: a worktree
without tokens passes. `make contract.live SCENES="host t3cli"` runs only those; `--config` defaults to
`$T3_WORKFLOWS/config` (`~/.t3/workflows`). Careful: `notify` and `github` act on the real chat and the real smoke repo
whenever their secrets are present, so name the scenes when trying it out of a worktree.

**What it cannot reach, and why.** `T3.pullRequests` (the actions ready/merge/close/revert, the checks wait, and `read`) and the
engine (`step`, `store`, `wait`) exist only inside a workflow run. A probe workflow written to `~/.t3/workflows` would reload the loader
and re-run other runs' in-flight steps, so none is deployed there: the `engine` scene runs its probe on a throwaway second T3 server
instead and reaches the engine adapter; the `github` scene runs `T3.pullRequests.act` (ready, merge) and `wait` (checks) the same way, in
a probe workflow on its own throwaway server, and then asks the port what GitHub shows. The `engine` scene also stops that server in the middle of
a probe run's `wait`, starts it again on the same data directory, signals the channel and judges that no step before the wait ran twice,
so replay of a run after a restart of the T3 server is reached; the `t3cli` scene reads the live engine read-only.
What `T3.pullRequests.read` covers was settled with a probe on a throwaway second T3 server (docs/design/cf-ports.md finding 7): state, draft, mergeability and checks yes; reviews, comments and merge status no.

`make contract.record` re-records `t3/tests/fixtures/` read-only from this host: `gh` (the commands of `fixtures/gh/recordings.tsv`
into `gh/<installed version>/`), `t3` (`list`, `show`, a missing run, the empty question list, one `Workflows registered` line into
`t3/<T3_VERSION>/`) and `claude` (the newest transcript reduced to its usage fields into `claude/<CLAUDE_CODE_VERSION>/`). It refuses
when the installed `t3` or `claude` is not the Dockerfile pin: record on the canary that runs the new pin
(cf-ports section 5). `make contract.record RECORD="gh"` limits it. Read the fixture diff in git before committing it.

## Product runtime port (L61, `lib/ports/runtime.ts`)

Starts the product's own Compose stack from a worktree on the host Docker daemon, reaches it, reads its logs and removes it. Nothing in
the pipeline calls it yet (a later task does). `ProductRuntimePort`: `describe(setup)` (the normalized Compose model from
`docker compose config --format json`), `start(run)` (`up -d --build --wait` under `cf-<instance>-<pre|post>-<run tail>`), `connect` /
`disconnect` (the cf container joins and leaves the stack's networks; idempotent), `logs` (known secrets replaced by `[redacted]`),
`stop` (leave the networks, `down --volumes --remove-orphans` by name, never `--rmi` or `prune`) and `listOwned` (`compose ls --all`,
this instance's projects only). Results and errors are values: `unavailable` (names what is missing: `CF_INSTANCE`, the `docker`
binary, a daemon that answers), `refused`, `failed`, `timedOut`.

- **Safety.** `stop`, `connect`, `disconnect` and `logs` refuse a project that `policy.isOwnedProject` does not accept for this
  instance, before any Docker call. That rule (`cf-<instance>-<pre|post>-<[a-z0-9]+>`, exact) is the only thing between a bug and other
  people's containers; its table in `t3/tests/runtime-policy.test.ts` and the contract case that proves zero Docker calls are the
  guard. A `start` whose setup has bind mounts from a directory outside `/home/factory/.t3/worktrees` and `CF_LIVE_ROOT` is refused
  (the daemon would create empty directories on the host).
- **No test may run the real `docker`.** The runner is injected (`createRuntime({ runner })`, required); only the wiring and
  `t3/tests/live/` use `execDocker`. ESLint fails a `docker` spawn outside `runtime.ts` and any use of `execDocker` in a test outside
  `tests/live/` (`t3/tests/runtime-spawn-lint.test.ts`). Reason: T-0168, a Stryker mutant deleted `/tmp`.
- **Secrets.** The adapter reads `/run/project.env`, the files under `/run/secrets` and the `--env-file` of the setup through the host
  port; their values (8 characters or more) never leave it except replaced in text. When a source cannot be read, no log text is returned.
- **Isolation.** `policy.isolationConflicts(model, projectDir)` lists what defeats the unique project name (explicit `container_name`,
  fixed published port, external network or volume, bind source outside the project directory): no conflict, runs can overlap;
  any conflict, they must be serialized (a later task does that).
- **Tests.** `t3/tests/contract/runtime.contract.ts` runs on the fake (`tests/fakes/runtime.ts`) and on the real adapter over a replay of
  recorded Docker output (`tests/fakes/docker.ts`, fixtures `tests/fixtures/docker/`). `compose config` output is real (pinned CLI and
  Compose, no daemon needed); the outputs that need a daemon are hand-written and listed as `ASSUMPTION` in the fixtures README
  (tech debt: re-record on a Docker host). `make contract.record RECORD=docker` re-records the `config` outputs and refuses unless the
  installed CLI and Compose are the Dockerfile pins.
- **Not proven by `make verify`:** the Docker lifecycle. Run `make contract.live SCENES="docker smoke-product"` on an instance with
  `host-docker.override.yml` (it prints `skipped: ...` anywhere else).

## Testing the pipeline: scenarios on the fake engine

`lib/pipeline.ts` runs on the engine port, so `make t3.test` runs the whole cf@8 to cf@11 body in memory
(`t3/tests/pipeline.test.ts`, `pipeline-requests.test.ts`, `yolo-bugs.test.ts`):

- `t3/tests/fakes/engine.ts` is the fake engine: it runs the body like T3 does, journals every step
  by name and kind, replays the body from the top after a simulated restart (`crash: { at, when }`)
  and never runs a completed step twice. A step name used twice in a run fails the test.
- `t3/tests/fakes/world.ts` is the world around it: a git remote and GitHub (PRs, merges,
  refusals, checks, polls), the spend transcripts. Answers are scripted per call
  (`w.verifies = [failing]` fails the first verify only; a function as the last item repeats).
- A scenario is `runScenario({ config, agents, asks, waits, crash, setup })` (`t3/tests/fakes/scenario.ts`).
  Agents without a rule do the obvious thing; an ask or wait without a rule blocks the run there
  (outcome `waiting`, `waitingOn` = its name). Assert only what is observable: the run outcome,
  the PRs in `world`, the store (hold, pause, slots), what was asked, what an agent was told.
  Never which function ran, never the text of a source file.
- `t3/tests/snapshots/cf@<version>.steps.json` (one per registered version) holds the ordered step names and kinds of the recorded paths. A
  change to a live version's steps fails `step-names.test.ts`; `UPDATE_SNAPSHOT=1 node --test
  t3/tests/step-names.test.ts` rewrites it and the diff is the review.
- A bug found live gets a scenario that fails without its fix (`yolo-bugs.test.ts` has the four of
  2026-11-26); revert the fix on a scratch branch and see it red before you trust it.
- Stryker covers all of `lib/**` except the `*-cli.ts` entries, `repo-ops.ts` (`repo-ops-git.test.ts`,
  `repo-ops-composites.test.ts`) and `ports/engine-t3.ts` (`engine-t3.test.ts` over the fake T3 globals) included. The enforcement:
  `tsc`, ESLint (`no-restricted-globals`/`-imports` for `pipeline.ts` and the engine port) and
  dependency-cruiser (`pipeline-*`, `child-process-only-in-adapters`) in `make verify`.
