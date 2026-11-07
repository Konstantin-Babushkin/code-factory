# Phase 1: Store and Lifecycle - Context

**Gathered:** 2026-11-06
**Status:** Ready for planning
**Source:** design `docs/design/v0.md` (approved), decisions L01-L15 (locked), operator M1 brief. No discuss-phase interview: design is locked. Decisions D-01..D-08 close gaps the ingest found; they are PROPOSED defaults the operator confirms at plan review.

<domain>
## Phase Boundary

M1 of design v0 §14: typed models, file task store, pure lifecycle + dispatch policy, operator CLI. No agents, no T3 / git / GitHub / Telegram calls, no subprocess, no network.

In scope (operator's words):
- `models.py`: Task, task states incl. `held`, FactoryConfig, journal entry.
- `task_store.py`: one dir per task, atomic writes (temp + rename), append-only `journal.jsonl`, tick lock.
- `lifecycle.py`: pure transition function + dispatch decision (caps, WIP cap, priority, feature-before-debt); table tests that read like requirements.
- `operations.py` + `cli.py`: `init`, `add`, `status [--json]`, `show`, `approve`, `reject --notes`, `hold`, `resume`, `cancel`, `tick --dry-run`.
- import-linter contract: `lifecycle` imports only `models`.

Out of scope (later phases): `answer`, `retry`, `stop/start`, `report`, real `tick`, reconcile, leases in use, backoff, budgets, usage-limit pause, prompts, clients, alerts, debt feeder, T3 project creation (O10).
</domain>

<decisions>
## Implementation Decisions

### Locked (cite, do not re-decide)
- L01 Python 3.14 + uv, mypy strict, ruff, pytest, import-linter.
- L03 runner is the only writer of `task.yaml`; one dir per task.
- L04 gate human by default, `auto` with ambiguity threshold.
- L05 WIP cap on `awaiting_review`, configurable 5-10.
- L07 tick is deterministic code; `status --json` is the watchdog's read surface.
- L11 append-only `journal.jsonl` per task; structured logs.
- L13 task store outside the target repo.
- L15 pydantic v2 + pyyaml (`safe_load`/`safe_dump`); dev: `types-PyYAML`, pydantic mypy plugin. Add with `uv add` / `uv add --dev`, latest compatible versions, lockfile committed.

### Gap resolutions (PROPOSED, confirm at plan review)
- **D-01 Per-stage caps:** new optional `factory.yaml` key `stage_caps: {align: int, implement: int, verify: int}`; a missing stage means only `max_running` applies. `max_running` counts tasks in running states (aligning, implementing, verifying). Design §9 gets the key in the same change.
- **D-02 Locating the task store:** global CLI option `--tasks-dir PATH`, else env `CODE_FACTORY_TASKS_DIR`; neither → exit nonzero with a clear message. No implicit default path (the container sets the env).
- **D-03 Reject from `awaiting_review`:** `reject <id> --notes "..." [--respec]`; default → `implementing`, `--respec` → `queued`. From `awaiting_approval` always → `queued`. Notes are appended to `brief.md` under a dated heading.
- **D-04 Prior state for `held` / `blocked`:** field `resume_state: TaskState | None` on Task; set on entering `held`/`blocked`, cleared on leaving. Holding a `blocked` task is refused (typed error) so one field is enough: the operator answers first (M3). A `held` task cannot be held again (typed error).
- **D-05 `cancel` allowed from:** any non-terminal state including `held` and `failed`; terminal = `done`, `cancelled`.
- **D-06 FactoryConfig required vs optional:** `target` (repo_url required; base_ref default `main`; verify_command default `make verify`; checkout optional) plus all caps/timeouts/backoff/budgets with the v0 §9 defaults. `t3`, `verifier`, `alerts`, `debt_feeder`, `gsd_version` are optional in M1 (`None`); later phases make them required at the point of use. `init --target <repo_url>` writes this config; existing `factory.yaml` → refuse, unchanged.
- **D-07 Task fields beyond v0 §5:** add `title: str`, `created_at: datetime` (UTC, dispatch tiebreak), `resume_state` (D-04). `id` = `T-NNNN`, next = max existing + 1; dir = `T-NNNN-<slug>`; slug = lowercase ascii, non-alnum → `-`, trimmed, max 40 chars.
- **D-08 Write order:** `task.yaml` atomic write first (source of truth), then one `journal.jsonl` line (append + flush + fsync). A crash between the two loses at most one journal line, never task state; mark with a `ponytail:` comment naming the ceiling.

### Design shape
- Pure lifecycle: `transition(task, event, now) -> Task` returns a new Task (pydantic `model_copy(update=...)`), raises `IllegalTransition` for an event not valid in the current state. Events are typed (one small pydantic model or dataclass per event kind, or an enum + payload) covering every v0 §6 row incl. agent-side events (spec valid with ambiguity, questions written, run ok, verify result, rebase outcome, PR state, run crashed/stalled with attempts left/exhausted) so the table tests cover the full table even though M1 only fires operator events.
- Dispatch: `decide_dispatches(tasks, config) -> list[DispatchDecision]`, pure; each task gets `dispatch(stage)` or `skip(reason)`. Only `queued` (→ align) and `approved` (→ implement) are dispatch candidates in M1; `held`, terminal, and running tasks are skipped with a reason. Order: feature before debt, priority ascending (1 highest), created_at ascending.
- `operations.py` takes explicit collaborators (store, clock) and returns typed results; `cli.py` = argparse (stdlib) + building dependencies + printing. No global state.
- `tick --dry-run`: load config + tasks, take the lock, run `decide_dispatches`, print decisions; writes nothing (store byte-identical). In M1 `tick` requires `--dry-run` (argparse rejects it otherwise); no fake-done markers.
- Lock: `fcntl.flock(LOCK_EX | LOCK_NB)` on `<tasks_dir>/.tick.lock`; held → typed `LockHeld`, caller exits without acting. State-changing operator commands take the same lock (one writer, L03).
- Malformed `task.yaml`: store returns a per-task load error (`TaskLoadError` with path + message) alongside valid tasks; `status` shows it; nothing is rewritten in M1.
- Logging: stdlib `logging` with a JSON formatter set up in `cli.py`; decision branches log task id, from/to or decision, reason. Never log brief text or notes.

### Claude's Discretion
- Exact event type encoding, module-internal helper names, test file split, JSON field order in `status --json` (but schema must be stable and tested).
</decisions>

<specifics>
## Specific Ideas

- Table tests read like requirements: `test_awaiting_review_reject_with_notes_returns_to_implementing`, or parametrized cases with ids like `"awaiting_approval + approve -> approved"`.
- Store tests use real temp dirs (`tmp_path`); interrupted write simulated by failing between temp write and rename (monkeypatch `os.replace` to raise) → old file intact.
- Lock test: two processes or two fds; second `flock` refused.
- TDD: RED test commit before implementation for production behavior.
</specifics>

<canonical_refs>
## Canonical References

- `AGENTS.md` — invariants, gate `make verify`, capture rules.
- `docs/design/v0.md` §5 (task model), §6 (states + transitions), §7 (tick, dispatch rules), §9 (config), §10 (CLI), §13 (modules).
- `docs/architecture/decision_log.md` L01-L15.
- `docs/architecture/workflow.md` §2 (diagram; v0 wins on conflict).
- `docs/CODING_VALUES.md` — coding standard.
- `pyproject.toml` — ruff/mypy/import-linter config to extend.
- `.planning/INGEST-CONFLICTS.md` — resolved ingest notes.
</canonical_refs>
</content>
</invoke>
