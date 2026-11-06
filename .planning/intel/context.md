# Context (DOC intel and non-constraint SPEC context)

## Architecture overview
- source: docs/architecture/overview.md (DOC)
- A dev-only CLI that runs a task conveyor over a target git repo. The operator adds tasks; a deterministic `tick` (L07) advances each task through align -> approve -> implement -> verify -> rebase/re-verify -> draft PR (L12). Each task is one T3 Code thread with its own worktree (L08); tick sends one message per stage. Everything runs inside the `factory` container (L10). A T3 scheduled watchdog calls `tick` and escalates; alerts go to Telegram (L11).
- Stack: CLI Python 3.14 + uv (L01). Runtime: Docker container `factory` running `t3 serve`, Claude Code, Codex, gsd-core (pinned) (L10). Agents: T3 threads, Claude implements, Codex verifies. Review: GitHub draft PRs. Alerts: Telegram.
- Main pieces: "TBD as we build. Proposed in docs/design/v0.md section Modules."

## Sources of truth
- source: docs/architecture/overview.md (DOC)
- Task state: `/factory/tasks/<repo>/<task-id>/task.yaml` (volume outside target repo, L13), written only by the runner (L03). Transition history: `journal.jsonl` next to it.
- Stage outputs: artifacts next to it (`spec.md`, `verdict.json`, ...), submitted by agents via `code-factory report` and validated.
- Code: target repo's git history; per-task `cf/<task>` branches; review state: the GitHub PR.
- Live agent conversation: the task's T3 thread (observability, not state).
- gsd `.planning/` inside a worktree is gsd's own state, read-only to the runner.

## Goal, roles, non-goals
- source: docs/design/v0.md section 1 (SPEC, context portion)
- Goal: a simple, customizable conveyor for software engineering tasks. Operator = senior software engineer (queues tasks, approves agents' understanding, does final verification, can watch any task mid-flight). Workforce = AI agents in roles (aligner, implementer, verifier, watchdog), headless through CLIs.
- Alignment at four points: (1) operator states what they want (brief + acceptance hints); (2) aligner restates as spec with runnable acceptance checks, operator approves (gate configurable, L04); (3) verifier agent (different model) checks result against approved spec, runner re-runs deterministic checks itself; (4) operator reviews verified result and accepts or rejects.
- Runs 24/7. Empty feature queue -> work comes from target repo's tech-debt backlog.
- Non-goals (v0): no server, web UI, or database (status is a CLI command; watching happens in T3 threads and the task directory); no auto-merge to base branch; no multi-repo or multi-operator coordination; no custom agent runtime (agents run in T3 threads, L08; per-task workflow inside implement is gsd-core).

## Prior art survey (2026-11-06)
- source: docs/design/v0.md section 2 (SPEC, context portion)
- Nothing found does all three of: pre-work spec approval, author-independent verifier, debt-only-when-idle feeder.
- OpenAI Symphony (Apache-2.0, preview). Take: reconcile before every dispatch; stall detection from last activity; `blocked` separate from `retrying`; workspace hooks; one config file = YAML front matter + prompt body; strict templates failing on unknown vars; full prompt first turn, short continuation after. Avoid: agent writes its own state; uncapped retries; one prompt for all stages; "proof of work" as prompt honor system.
- Gas Town (MIT, ~$100/h burn per author). Take: deterministic daemon, LLM only for judgment; circuit breaker after N failures with durable last_error; `verified_base_sha` skip re-verify when base unchanged; retry once before blaming (flaky); ESTOP file; usage-limit detection -> pause; conflict -> keep branch, create resolution task; respawn cap per task; detection vs kill authority split. Avoid: multi-writer shared DB; LLM patrol agents for mechanical work; three heartbeat stores; tmux as control plane; `--dangerously-skip-permissions` without sandbox; batch-bisect merge queue.
- gsd-core 1.20.1 (MIT, ~weekly releases). Take: per-task engine spec/plan/execute/verify; JSON verbs; `mode: yolo`, `--auto`, `--text` for headless. Avoid: depending on workflow prose / STATE.md body / `.planning` internals; its in-chat-only approval gate.
- Practitioner failure modes to design against: review becomes the bottleneck; self-verification bias; parallel tasks collide on convergence files; silent stalls (ghost locks, agent hung on trust prompt); cost runaway on rabbit holes.

## Spike findings (2026-11-06, throwaway repos under /tmp)
- source: docs/design/v0.md section 3 (SPEC, context portion)
- `claude -p "/gsd-quick ..." --permission-mode bypassPermissions --output-format json`: works; success, 54s, 8 turns, $1.20; 4 atomic commits; 11 tests pass (re-run by us).
- Global user hooks apply under headless claude (2 tool calls denied despite bypass).
- gsd worktree use under claude: agent chose main tree, not a worktree; runner must own worktrees.
- `codex exec -s read-only --output-schema verdict.json` as verifier works: schema-valid verdict, ran `git diff` + tests, token usage in `--json`.
- `codex exec '$gsd-quick ...'` with local gsd 1.20.0: code + 2 tests correct; commit blocked (`.git` read-only in `workspace-write` sandbox); ~817k input tokens (757k cached).
- `codex exec` stdin: waits on stdin, always pass `< /dev/null`.
- Conclusions: Claude as implementer, Codex as verifier is the sensible default. Runner commits whatever a stage leaves uncommitted. Installed gsd versions are stale (tech debt `2026-11-06-stale-gsd-installs`).

## Delivery plan (milestones)
- source: docs/design/v0.md section 14 (SPEC, context portion); status of M0 per operator note in ingest request
- M0 container: `factory` image (t3 serve, claude, codex, gsd pinned, git, uv, gh), compose with volumes and secrets, linked into operator T3. Smoke: start a thread in the container from host T3, run a trivial task. STATUS: DONE (infra/factory/).
- M1 store + lifecycle, no agents: models, task_store, journal, lifecycle table tests, `init/add/status/approve/reject/cancel/tick --dry-run`.
- M2 clients: git (real repos in tests), t3 (spike first, see O7), github, telegram; fakes at client interface for agent-facing ones.
- M3 full tick: reconcile, leases, stall recovery, budgets, ESTOP, reports, publish. E2E with fake T3 client; one real run in the container.
- M4 watchdog + alerts + debt feeder.
- M5 dogfood (L06): code-factory processes its own backlog.
- Current code state (operator note): only an empty smoke test and `src/code_factory/__init__.py` exist.

## Open questions
- source: docs/design/v0.md section 15 (SPEC, context portion)
- O7 RESOLVED (see constraints.md "T3 thread liveness and completion signals").
- O8 RESOLVED (headless `t3 serve`, linking; runbook docs/guides/factory-container.md).
- O9 DEFERRED by operator: Codex login skipped. Interim verifier = fresh Claude session on a different model. Tech debt `2026-11-06-codex-verifier-deferred`.
- O10 OPEN: `t3 thread start` takes a project; one T3 project per target checkout, created by `code-factory init` (`t3 project add`) or by hand? Recommendation in source: `init` does it.

## Coding values (project coding standard)
- source: docs/CODING_VALUES.md (DOC, manifest precedence 3; manifest note: project coding standard, owner-approved). Owner can override any value by logging a decision (Lxx) and updating the file.
- Vision: code reads like the architecture says it works; no hidden state, no lifecycle spread across the codebase, no clever indirection. Stable > fast. Top-level code shows real decisions (lifecycle transitions, gate rules, dispatch order, retry/give-up rules); technical detail hides behind intent-named boundaries.
- Stack: Python 3.14 + uv (L01); storage files, one dir per task (L03); external processes `git`, `claude`, `codex`, gsd-core.
- Code values: explicit types at every boundary, no implicit Any / dict[str, Any]; self-documenting, comment only the non-obvious why; one operation per routine, one concern per module; information hiding (agent CLI shapes stop at their client); simplest thing that works; build exactly to spec; limits/caps (WIP, attempts, budget, timeouts) live in config + code checks.
- Coupling: one writer per piece of state (runner only for task state, L03); cross-module reads via typed views or owner's functions; shared code = error classes, base types, cross-cutting helpers, not lifecycle logic; no singletons or mutable globals; dependencies built at CLI entry point and passed explicitly; tests pass fakes for external processes only.
- Boundary smells to surface: function not nameable in one sentence; file mixing concerns; change touching 3+ unrelated places; ~5 raw args; nesting ~3 deep; function both decides and acts.
- Validation: validate at boundary, trust types inside. Task files, config, agent outputs parsed into typed models on read; malformed -> explicit error state on the task, never a silent default. Agent outputs untrusted: schema-validate and re-run deterministic checks. Assertions for invariants types can't express. Positive boolean names.
- Naming: English throughout; user-facing strings may be localized.
- State: one source of truth per fact (lifecycle: task.yaml; code: git). Ephemeral op state (lease holder, pid, heartbeat, attempt, last error) = fields on the task record. In-memory holds only non-serializable handles; tick rebuilds from files. Data-shape classes shape-only; transitions live in lifecycle functions. Atomic writes (temp + rename).
- Failure: critical (task state writes, merging to base, deleting worktrees/branches) fail loud, no silent retry/fallback. Non-critical (agent stage runs, notifications, debt discovery) bounded retry + backoff; exhausted -> terminal failed/blocked with last error; no zombie loops.
- External process clients: one client module per tool (`git`, `claude`, `codex`); owns CLI construction, env, timeouts, output parsing, log redaction; returns own types. Tests use real git in temp repos; agent CLIs faked at client interface.
- Testing: unit (pure lifecycle/policy table tests), integration (real git, filesystem, temp dirs; crash/replay of tick), E2E (one scripted run with fake agent CLIs; opt-in smoke with real CLIs on a throwaway repo). Assert behavior, not call counts.
- Logging: structured logs with task id, stage, attempt, run id. Redact by default: prompts, transcripts, diffs (store transcripts as task artifacts). Every decision branch logs why.
- Tech debt: no refactor for taste; refactor on boundary break as its own scoped task; debt found -> `docs/tech_debt/active/` item; deliberate cuts logged with trigger and owner sign-off.
- Operational baseline ships with initial implementation: tests per pyramid, structured logs at decision branches, atomic state writes with rollback on git failures, typecheck + lint clean at commit, no fake-done markers.
- Dependencies: latest compatible versions, commit the lockfile. A new dependency = ask first. Ladder: stdlib -> already-installed -> new.
- Cross-refs not in this ingest set: AGENTS.md, docs/tech_debt/active/.

## Workflow diagrams (pointer)
- source: docs/architecture/workflow.md (SPEC, derived from v0)
- Six Mermaid diagrams: components/deployment, task state machine, one task end to end, one tick, failure paths, operator day. Derived from v0; v0 wins on conflict. State-machine differences recorded in constraints.md and INGEST-CONFLICTS.md.
