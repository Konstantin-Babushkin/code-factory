# Ideal decisions

Target architecture that is deliberately NOT in the MVP (scope: L20 in
`decision_log.md`). Ids are I01, I02, ... Each entry has a promote trigger: when
it fires, move the entry into `decision_log.md` as a new `Lxx` and delete it
here. Nothing here is built, tested or planned before it is promoted. The MVP
design must not block any of these, and the constraint that guarantees that is
noted per entry.

## I01 — Plugins by import path

`kind` and report `schema` accept `"pkg.module:Class"` for what yaml cannot
express: custom stage executors, nested report objects, custom validators. The
`StageExecutor` interface (L18: `start`/`poll`, typed `Task` + stage config in,
`StageResult` out) stays internal until a real custom kind needs it.

Accepted risk: import paths run code named in `factory.yaml`, which lives in the
task store volume (L13). Agents share the container, so single-writer (L03) is
convention there, not enforcement. Mitigation if it matters: mount the store
read-only for agent processes.

Promote when: a project cannot be expressed as a stage list with yaml field
specs. Not now: free-form transition graph, arbitrary Python guards, entry-point
discovery.

MVP constraint: the registry is one module (`stages/registry.py`, kind ->
executor) and executors use only the L18 interface.

## I02 — Remote command runner

Resource-heavy stages (tests, builds) run on a remote runner.

- `clients/runner.py` exposes `CommandRunner` with `start`, `poll`, `cancel` and
  typed `CommandSpec {command, ref, timeout, env_names}` /
  `CommandResult {exit_code, output_tail, log_ref}`. `LocalRunner` is the first
  implementation. Transport, auth, retry and log redaction of any remote (ssh, CI
  service) stay inside its client (ARCH-03). Secrets are passed by name.
- Yaml: a stage may set `runner: <name>`, default `local`; named runners are
  declared under `runners:` in `factory.yaml`. First user: `verify_cmd`.
- A runner returns results; `tick` turns `CommandResult` into the artifact and
  writes state (L03). Health checks learn remote liveness through
  `CommandRunner.poll`.
- Constraint: worktrees live in the container, so a remote needs the commit
  reachable from a git remote. Today `cf/<task>` is pushed only at PR time (L12).
  Pushing earlier or shipping a bundle is decided at implementation.
- Remote agent stages are a different seam (T3 environments, L08), probably a
  stage-level `environment`; not designed here.

Promote when: `verify_cmd` is too heavy for the container.

MVP constraint: the `command` executor is start/poll (L18), so a remote runner
slots in behind the same interface.

## I03 — Integration environment: CI-gated merge, freeze on regression

Agents test in a shared remote, prod-like integration environment. Accumulating
model: the integration branch is main plus every merged task, so tasks are tested
together.

**E2E is the target repo's CI, not a pipeline stage.** The e2e suite (e.g.
Playwright) runs as part of CI on a PR from the task branch to the integration
branch. code-factory does not run it; it reads the PR's check state through the
GitHub client.

New stages after `verify_review`:

```yaml
- name: integrate       # kind: integration_pr: open PR cf/<task> -> integration,
                        #   wait for CI green, merge (runner merges, not a human)
- name: sandbox_check   # kind: agent: walks through the work in the deployed env, any tool
```

- **Red never lands.** The runner merges the integration PR only when CI is green
  and the integration state is `open`. A red CI leaves the PR unmerged, sends the
  task back to `implement` with the failing checks as `$feedback`, and does not
  freeze integration.
- **Deploy** of the integration branch is the target's CD or an `Environment`
  client call (`clients/environment.py`: start/poll `deploy(ref)`, `status`,
  `base_url`, `reset`); `sandbox_check` starts once the env reports the merged sha
  deployed.
- **Serialized critical section.** From merge until `sandbox_check` finishes only
  one task is in `integrate`..`sandbox_check` (`stage_caps` over that span).
  `sandbox_check` `ok` makes the merged sha the new `green_sha` and releases the
  lock. The merge is the promotion.
- **`sandbox_check` artifact.** `outcome`, `steps: list[str]`, `regressions:
  list[str]`, `evidence: path` (required, must exist). It is agent self-report and
  not proof: CI e2e stays the gate, the evidence goes into the PR body for the
  human, and the agent adds Playwright cases for the new behavior to the suite.
- **State** lives in `integration.yaml` in the task store, written only by the
  runner (L03): `status: open|frozen`, `green_sha`, `in_flight {task, sha}`,
  `frozen_reason`, `frozen_by`. Neither agents, tests nor the watchdog write it.
- **Freeze** (regression after merge): set by the runner when `sandbox_check`
  reports a regression, when the watchdog's `integration_health` check fails
  (watchdog action `freeze_integration` calls the same operator command), or by
  the operator (`code-factory integration freeze --reason`). The health command
  and its cadence are target config.
- **While frozen:** `integrate` dispatch is refused for every task except
  `kind: stabilize`. The runner opens one `stabilize` task from the regression
  evidence (like the debt feeder), with priority. A pure dispatch rule next to the
  WIP cap (L05).
- **Unfreeze:** the runner, after a stabilize task merges, passes `sandbox_check`
  and the health check is green, or the operator (`integration unfreeze`).
  Reverting a merged PR is an operator command only, never automatic.
- **Flakes:** a failing CI check is retried once before it counts as red.
- Side effects on MVP entries: the runner merges integration PRs (exception to
  L12 "never merges"); Telegram alerts gain "integration frozen" (L11); the task
  store gains `integration.yaml` (L13); the watchdog gains `integration_health`
  and `freeze_integration` (L19).

Open: the same `cf/<task>` branch feeds two PRs (to integration, merged by the
runner; to main, merged by the operator), so which base it rebases onto and how
integration is rebuilt after an operator merge into main are undecided.

Promote when: tasks need a shared prod-like environment, or tasks regularly break
each other after merge.

MVP constraint: no stage or state name is special outside `lifecycle` (L18
coupling rules), so new stage kinds and a dispatch precondition can be added.

## I04 — Watchdog LLM enrichment

After the code checks, an LLM adds explanatory text to alerts.

- It wakes on every Nth check (`every_n_checks`, default 1) and immediately on any
  finding (`on_finding: always`), with the findings and a compact status diff
  since the last wake, not whole threads.
- It returns `ok | note | escalate` plus text. It can annotate or escalate; it
  cannot act, suppress or downgrade a code finding. Code sends the alert, with or
  without its text (timeout or error).
- Config: `llm: {enabled, every_n_checks, on_finding, model: {provider, model},
  prompt, tools: [status, thread_tail, journal_tail], timeout_seconds}`; tools are
  a closed read-only allowlist, prompt is a `string.Template` (L14).
- It judges only what code cannot check (looping, drifting, cost trend).

Promote when: alerts from the code watchdog are not enough to diagnose a stuck
task without opening the thread.

MVP constraint: findings are typed `{check, task, observed, threshold, source}`
(L19), so the LLM can consume them unchanged.

## I05 — Deferred stage fields

- `agent: {provider, model}` per stage, replacing the global `verifier:` config
  (v0.md §9). Unverified: whether one T3 thread (L08) can switch model per stage,
  or a per-stage model needs a delegate or a second thread.
- `body: [artifact, ...]` on `publish_pr` to choose which artifacts go into the PR
  body. The loader would reject an entry no schema declares.

Promote when: a project needs a different model for one stage, or a PR body that
is not "all consumed artifacts".

Evidence (L24): `t3 thread send` takes no model; a per-stage model needs a second
thread; see plan 03-12's assumption-delta note before promoting.
