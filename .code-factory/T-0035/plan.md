# T-0035 plan — workflow.md: watchdog sends alerts, daemon schedules

Spec: `.code-factory/T-0035/spec.md`. Only file edited for content:
`docs/architecture/workflow.md`. One commit at the end (docs fix + debt move).

## Step 1 — §1 Components flowchart
File: `docs/architecture/workflow.md` (lines ~21-46).
- Line 23: `wd["code watchdog<br/>(only alert sender, L19, L26)"]`.
- Add after it: `daemon["code-factory daemon<br/>(schedules tick + watchdog, L26)"]`.
- Replace line 35 `wd -- "every N min" --> tick` with
  `daemon -- "every tick.every_minutes" --> tick` and
  `daemon -- "every check_every_minutes" --> wd`.
- Add `wd -- "reads state" --> store` and `wd -. "run_tick action" .-> tick`.
- Replace line 46 `tick -- "alerts (L11)" --> tg` with `wd -- "alerts (L11, L26)" --> tg`.
Check: acceptance checks 2 and 3 (section 1 counts each ≥ 1).

## Step 2 — §3 Happy path sequence
- Insert `participant WD as watchdog` before `participant TG as Telegram`.
- Line 115 → `WD->>TG: "T-0007 waiting at the discuss gate"`.
- Line 142 → `WD->>TG: "T-0007 ready for review" + PR link`.
Check: check 5, section 3 count ≥ 2.

## Step 3 — §4 One tick sequence
- `participant WD as external scheduler` → `participant Dmn as code-factory daemon`;
  insert `participant WD as watchdog` before `participant TG as Telegram`.
- `WD->>Tick: code-factory tick` → `Dmn->>Tick: code-factory tick (every tick.every_minutes)`.
- Both `Tick-->>WD: skipped (...)` → `Tick-->>Dmn: skipped (...)`.
- Delete `Tick->>TG: new alerts (deduped by task + (stage, status))`.
- `Tick->>Store: last_tick_at` → `Tick->>Store: last_tick_at, day_spend.json`.
- Replace the last two lines with:
  ```
      Dmn->>WD: code-factory watchdog (every check_every_minutes; L19 checks, then runbook)
      WD->>Store: read task.yaml, last_tick_at, day_spend.json
      opt run_stalled finding
          WD->>Tick: run_tick action
      end
      WD->>TG: alerts from store state, deduped by alerts.jsonl (L26 D-03)
  ```
Check: checks 1 and 4.

## Step 4 — §5 Failure paths sequence
- Insert `participant WD as watchdog` before `participant TG as Telegram`.
- Line 219 → `WD->>TG: "T-0007 failed: <last_error>"`.
- Line 225 → `WD->>TG: "T-0007 blocked: <question>"`.
- Delete the "red base before implement" block (Note + 2 lines) and the
  "usage limit hit" block (Note + 3 lines), lines ~229-236.
Check: checks 1, 5 (section 5 ≥ 2), 6.

Leave §2, §6 and all other lines untouched. If other stale details are noticed
(e.g. `Op->>Tick: code-factory retry`), file a `nice`/`low` item in
`docs/tech_debt/active/` from TEMPLATE.md with an INDEX row; do not fix.

## Step 5 — Resolve the backlog item
- `git mv docs/tech_debt/active/2026-11-10-workflow-diagrams-show-tick-sending-alerts.md docs/tech_debt/resolved/`.
- In it: `Status: active` → `Status: resolved`; add line after it
  `Resolved in: T-0035 commit "docs(architecture): workflow diagrams send alerts from the watchdog, scheduled by the daemon"`
  (repo convention: commit subject, since the sha is unknown before commit).
- `docs/tech_debt/INDEX.md`: remove line 64 from `## Active`; add
  `- [nice] [workflow.md diagrams show tick sending alerts and an external scheduler](resolved/2026-11-10-workflow-diagrams-show-tick-sending-alerts.md)`
  at the top of `## Resolved`.
Check: check 8.

## Step 6 — Verify and commit
- Run checks 1-8 from the spec; `make verify` (check 10).
- One commit: `docs(architecture): workflow diagrams send alerts from the watchdog, scheduled by the daemon`
  with the Co-Authored-By trailer.
- `git diff --name-only main...HEAD` (check 9).
Rollback: `git revert <sha>`; docs only, no task state touched.
