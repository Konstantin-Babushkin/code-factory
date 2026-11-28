# Dogfood: code-factory works its own backlog

> **Superseded (L52, 2026-11-26).** This protocol drives the removed v1 runner; no
> `code-factory` command below exists any more. Dogfooding now runs on the cf workflow (ROADMAP
> Phase 6, `docs/guides/t3-workflows.md`). Kept as the record of the Phase 5 run.

The protocol for the Phase 5 run (L28, D-04..D-08, D-18). The pinned runner works
the labeled debt items of this repo until the stop rule holds. Follow it exactly:
the numbers are only comparable when every run uses the same runner, prompts and
pipeline.

Run every `code-factory` command inside the container:
`docker compose -f infra/factory/compose.yaml exec factory code-factory --tasks-dir <dir> <command>`
(`--tasks-dir` is optional when `CODE_FACTORY_TASKS_DIR` is set). Below it is
written as `code-factory <command>`.

## Before you start

- Every Phase 5 plan is merged to `main` and pushed: the feeder reads the backlog
  at `origin/main` (Phase 4 D-19) and the image is built from a `main` sha.
- `make verify` is green on that sha.
- This sha is the pin for the whole run: `git rev-parse origin/main`. Write it down.
- Copy this line into the record:

Measurement pieces in this run: journal facts shipped, stats shipped, recurring flag shipped, export shipped

## Build and start the pinned runner

1. `make factory.build REF=$(git rev-parse origin/main)`
2. `make factory.up`
3. Check the pin: `docker image inspect code-factory/factory:dev --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}'` prints the sha.
4. Check the daemon: `docker logs factory` shows `daemon started`.

Moving the pin is covered in `docs/guides/factory-container.md`, section
`Update the pinned runner`. The host timer (L31) moves it by itself; disable the
timer for a run that must stay on one sha. Do not move it by hand during the run, and do not run
`make smoke` either: it installs the working-tree build over the pin, and the
measured runner must stay one sha (debt `2026-11-11-smoke-replaces-pinned-runner`).

## Store setup

1. `code-factory init --target https://github.com/Konstantin-Babushkin/code-factory.git --checkout <container checkout path>`
2. Edit `<tasks_dir>/factory.yaml`; keep everything not listed here at its default. `init` already
   seeds `t3` (Sonnet), `verifier` (Opus) and `prices` (L50); change them only to differ:

```
target: {repo_url: <as above>, checkout: <path>, base_ref: main, verify_command: make verify, base_owned_paths: [.planning/STATE.md]}
t3: {provider: <implementer provider>, model: <implementer model>}
verifier: {provider: <provider>, model: <a different model than t3>}
debt_feeder: {enabled: true, prefer: effort}
stats: {flag_after: 3}
budget_usd: {per_task: <usd>, per_day: <usd>}   # both optional; unset = no cap
prices: {<implementer model>: {input: .., output: .., cache_write: .., cache_read: ..}, <verifier model>: {..}}
alerts: {destination: <chat id>}   # optional
```

3. The verifier is an interim fresh Claude session on a different model (debt
   `2026-11-06-codex-verifier-deferred`).
4. `<tasks_dir>/templates/` stays empty so the measured surface is the shipped
   prompts and pipeline (D-18). Do not add a `lifecycle:` key either.
5. `code-factory lifecycle check` prints the default pipeline list, no `(override)`.
6. Dogfooding on a project without an e2e suite needs `target.e2e_command` in
   `factory.yaml`, or every spec must waive its e2e test; `lifecycle check` warns
   while the command is unset.

## Run

The feeder queues one debt item whenever nothing is queued or running, low effort
first (D-05). You do not add tasks.

- At the discuss gate, read the spec (`runs/01-discuss/spec_file-spec.md` in the task
  directory until `show` prints it). Check that every acceptance check has steps and an
  expected result. Then decide in the T3 thread: tell the agent what you want, and answer
  its Approve / Reject buttons; the agent runs `code-factory gate`. A shell
  `code-factory approve <id>` or `reject <id> --notes "..."` also works. Same at the plan
  gate (D-06). A button click counts as an operator input like `approve`.
- Answer agent questions only with `code-factory answer <id> --file <path>`.
- Never edit a task file, never steer the work in a task thread beyond the gate decision,
  and never `hold` or `retry` a task you want to count as unattended.
- At `human_review`, read the PR body: a one-line summary, the checks line, the
  "Before you merge" notes if any, and the collapsed Details (spec, implementation,
  verify result, reviewer verdict, acceptance run). Merge the PR on GitHub by hand,
  request changes, or close it. code-factory never merges (L12).

## Stop rule

Stop with `code-factory stop` when both hold (D-07):

- `code-factory status` shows 5 tasks `done`, `failed` or `cancelled`.
- At least one task reached `human_review` with no operator input beyond gate
  approvals and answers.

Hard cap: 10 tasks. When the 10th debt task appears, set `debt_feeder.enabled: false`
in factory.yaml. Failed and cancelled tasks are data, not a reason to stop early.
The `tasks` section of `code-factory stats` shows the same counts.

## Criterion-4 override task

Once, after the stop rule (D-08). It does not count toward the stop rule.

1. `code-factory stop`, wait until `code-factory status` shows no running task, and set
   `debt_feeder.enabled: false` so the feeder adds nothing beside this task.
2. Write the override into factory.yaml `lifecycle:`: the default list
   (`code-factory lifecycle dump`) without `acceptance_run`, plus a `command` stage
   `import_contracts` with `run: uv run lint-imports` and `on_fail: implement` right
   after `run_checks`. `human_review` consumes spec, implementation, verify_log,
   e2e_log and verdict.
3. Leave `<tasks_dir>/templates/` empty: the shipped PR body names no artifact, so
   it fits the shorter list (L28).
4. `code-factory lifecycle check` prints `pipeline ok (override): ...`.
5. `code-factory add "Criterion 4 override check" --brief <file>` with a one-file
   docs brief.
6. Remove the `lifecycle:` key. `code-factory lifecycle check` prints the default again. `code-factory start`.
7. The task keeps its pinned override list (L21). Approve its gates and merge or
   close its PR.
8. It shows in `code-factory stats` with its own prompt hash.

## What to record

- The `Measurement pieces in this run:` line.
- Per task: id, backlog item, final status, PR url, every operator input
  (approvals, answers, rejects, anything else), whether the task branch touched
  `.planning/ROADMAP.md` or `.planning/STATE.md`, and whether a rebase conflicted
  on them (the open L09 question).
- The `code-factory stats` text and `code-factory stats --json`.
- `code-factory export <id>` for every `done` or `cancelled` task. `export`
  refuses a `failed` task; export it after you cancel it or after a retry ends.
- The pinned image revision: `docker image inspect code-factory/factory:dev --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}'` prints a sha that equals the pin.
- The `runner_sha` in `code-factory show <id>` of a finished task equals the pin.
- Anything that broke.

## After the run

1. Read the `recurring failures` section of `code-factory stats`: a (stage, failure
   kind) pair seen in at least 3 distinct tasks.
2. You decide which to file. The agent writes each item from
   `docs/tech_debt/TEMPLATE.md` with its own `Severity:` and `Effort:` (D-04, D-16);
   nothing is filed automatically.
3. Update the pin as usual (`docs/guides/factory-container.md`).
