# T-0035 spec — workflow.md diagrams: watchdog sends alerts, daemon schedules

## Goal
Make `docs/architecture/workflow.md` match L26: the watchdog is the only alert
sender (L26 D-01) and `code-factory daemon` schedules both `tick` and
`watchdog` as separate subprocesses (L26 D-13, `src/code_factory/daemon.py`).
No diagram may show `tick` sending a Telegram message or an "external scheduler".

## Changes (docs/architecture/workflow.md only)

### §1 Components and deployment (flowchart)
- Add node `daemon["code-factory daemon<br/>(schedules tick + watchdog, L26)"]`
  inside the `box` subgraph.
- Relabel `wd` to `code watchdog<br/>(only alert sender, L19, L26)` (drop
  "external scheduler").
- Replace `wd -- "every N min" --> tick` with two edges:
  `daemon -- "every tick.every_minutes" --> tick` and
  `daemon -- "every check_every_minutes" --> wd`.
- Replace `tick -- "alerts (L11)" --> tg` with `wd -- "alerts (L11, L26)" --> tg`.
- Optional: `wd -- "reads" --> store`, `wd -. "run_tick action" .-> tick`.
- Keep node ids `daemon`, `wd`, `tick`, `tg` exactly (checks match them).

### §3 One task, end to end
- Add `participant WD as watchdog` (before `TG`).
- Line "T-0007 waiting at the discuss gate" and line "T-0007 ready for review"
  become `WD->>TG: ...` instead of `Tick->>TG: ...`.

### §4 One tick
- Participant `WD as external scheduler` becomes `participant Dmn as code-factory daemon`;
  add `participant WD as watchdog` (before `TG`).
- `Dmn->>Tick: code-factory tick`; the two skip replies become `Tick-->>Dmn: ...`.
- Delete `Tick->>TG: new alerts (...)`. Tick still writes `last_tick_at`
  (may add `day_spend.json`, L26 D-12).
- After tick: `Dmn->>WD: code-factory watchdog (...)`, then `WD->>TG:` alerts
  derived from store state, deduped by the `alerts.jsonl` ledger (L26 D-03).
  Optional: `WD->>Store` read, `WD->>Tick` for the `run_tick` action.

### §5 Failure paths
- Add `participant WD as watchdog` (before `TG`).
- "T-0007 failed: <last_error>" and "T-0007 blocked: <question>" become `WD->>TG:`.
- Delete the "red base before implement" block and the "usage limit hit" block
  entirely: both features are deferred (Phase 3 D-14/D-15) and their alerts
  were dropped (L26 D-06, D-08), so the blocks describe behavior that does not exist.

### Backlog item
- Flip `Status: resolved`, add the commit sha, `git mv` it from
  `docs/tech_debt/active/` to `docs/tech_debt/resolved/`, move its row in
  `docs/tech_debt/INDEX.md` — same commit as the fix.

## Non-goals
- No change to §2 (state machine) or §6 (operator day).
- No change to `v0.md`, `overview.md`, the decision log, or any code.
- No fix of other stale details (e.g. `Op->>Tick: code-factory retry` in §5 should be
  CLI); file them as debt if noticed, don't fix.
- No Mermaid render tooling added.

## Acceptance checks
Run from the repo root of the task branch.

1. `grep -niE '^\s*tick\b[^:]*->>?\s*tg\b' docs/architecture/workflow.md; echo rc=$?` -> expected: only `rc=1` (no line where tick sends to Telegram).
2. `grep -ci 'external scheduler' docs/architecture/workflow.md` -> expected: `0`.
3. `for r in '^\s*daemon\b[^:]*-->\s*tick\b' '^\s*daemon\b[^:]*-->\s*wd\b' '^\s*wd\b[^:]*-->\s*tg\b'; do sed -n '/^## 1\./,/^## 2\./p' docs/architecture/workflow.md | grep -cE "$r"; done` -> expected: three numbers, each ≥ 1.
4. `sed -n '/^## 4\./,/^## 5\./p' docs/architecture/workflow.md | grep -E '^\s*(participant (Dmn|WD) as|Dmn->>(Tick|WD):|WD->>TG:)'` -> expected: a `participant Dmn as` line containing `daemon`, a `participant WD as` line containing `watchdog`, at least one `Dmn->>Tick:` line, at least one `Dmn->>WD:` line, at least one `WD->>TG:` line.
5. `for s in 3 5; do sed -n "/^## $s\./,/^## $((s+1))\./p" docs/architecture/workflow.md | grep -cE '^\s*WD->>TG:'; done` -> expected: two numbers, each ≥ 2.
6. `grep -cE 'paused until|base is red' docs/architecture/workflow.md` -> expected: `0`.
7. `grep -c '^```mermaid' docs/architecture/workflow.md` -> expected: `6`.
8. `test ! -e docs/tech_debt/active/2026-11-10-workflow-diagrams-show-tick-sending-alerts.md && grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-10-workflow-diagrams-show-tick-sending-alerts.md && grep -c 'resolved/2026-11-10-workflow-diagrams-show-tick-sending-alerts.md' docs/tech_debt/INDEX.md` -> expected: `1` then a number ≥ 1.
9. `git diff --name-only main...HEAD` -> expected: only `docs/architecture/workflow.md`, `docs/tech_debt/INDEX.md`, the resolved debt file, and the removed active debt file (plus files under `.code-factory/T-0035/` and any new `docs/tech_debt/active/*.md` debt items filed for out-of-scope staleness).
10. `make verify` -> expected: exit 0, pytest summary line shows `passed` and no `failed`.

## Open questions
None.
