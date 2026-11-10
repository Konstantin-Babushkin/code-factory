# Phase 5: Dogfood - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-11-10
**Phase:** 5-Dogfood
**Areas discussed:** Pinned runner install, Dogfood run protocol, Score and task-end records, stats and fixture export

---

## Pinned runner install

| Option | Description | Selected |
|--------|-------------|----------|
| Bake into image | Version frozen in the image from a clean git sha; update = rebuild + recreate container | ✓ |
| Venv on the volume | `make factory.pin SHA=...` installs on the factory-data volume; no restart; pin lives outside the image | |
| Separate clone at sha | Second clone checked out at a sha; runner can write into the tree | |

**User's choice:** Bake into image (after two clarification requests: plain-Russian explanation, then a real-life example).
**Notes:** Real example used: a bad merge to main breaks the runner and the watchdog together, so nobody is alerted.

| Option | Description | Selected |
|--------|-------------|----------|
| Doc only | Operator stops, drains, rebuilds, brings up; written in the operator guide | ✓ |
| One guarded make target | `make factory.update REF=...` refuses while a run lease is live | |

**User's choice:** Doc only.

---

## Dogfood run protocol

**Items and who queues them.** User first asked for plain-Russian explanation. Claude's example claimed the feeder would start with `blocker` items; that was wrong (0 blocker items exist: 38 `must`, 13 `nice`). Corrected in the discussion.

| Option | Description | Selected |
|--------|-------------|----------|
| Feeder + Effort tags | Tag ~8-10 low-risk items, `prefer: effort`, feeder queues them | ✓ (modified) |
| Operator hand-queues | `code-factory add` each item | |
| Feeder default order | No prep; starts with severity order | |

**User's choice:** Feeder-driven, but labels must be created by agents, never by a human: "tech debts should be created with effort and severity labels. Human doesn't assign them."
**Notes:** Led to D-04 (template requires both labels, agent backfills 51 items, a test enforces them).

| Option | Description | Selected |
|--------|-------------|----------|
| Add a test | pytest over `docs/tech_debt/active` fails `make verify` on missing/invalid labels | ✓ |
| Convention only | Template + AGENTS.md rule, no check | |

**User's choice:** Add a test.

**Gates and criterion 4.**

| Option | Description | Selected |
|--------|-------------|----------|
| Default gates; override on last 2 | Shipped pipeline with all human gates; override on the last 1-2 tasks | |
| Auto gates after first 3 | discuss/plan become `auto` from task 4 | |
| Override for all tasks | All tasks on the overridden pipeline | |

**User's choice:** Free text: discuss and plan human gates are mandatory; review is mostly automatic (tests, agentic code review, pattern verification); the pipeline lacks a testing phase where the agent walks through the feature end to end, closes UAT and asks the human to check.
**Notes:** Led to the new `acceptance_run` stage and the criterion 4 rework.

**UAT placement.**

| Option | Description | Selected |
|--------|-------------|----------|
| In shipped default | Part of the default pipeline | |
| As the criterion-4 override only | Only in the overridden pipeline | |
| Separate later phase | Own phase | |

**User's choice:** Asked "why review goes after UAT? UAT is final step"; Claude restated the shape (UAT with no gate of its own, the draft PR carrying the evidence is the human check); user asked for a diagram, then for clearer definitions of each stage, then for better names.
**Notes:** The ordering was not confirmed at first. Operator confirmed afterwards: "UAT before PR indeed. Agent should make sure actual behavior meets expectations. Cases should be reproduced and checked." Recorded in CONTEXT D-09 and D-09a.

**Stage naming.**

| Option | Description | Selected |
|--------|-------------|----------|
| Rename all four | `run_checks`, `ai_review`, `acceptance_run`, `human_review` | ✓ |
| Name only the new stage | Keep `verify_cmd`, `verify_review`, `review` | |
| Different names | User supplies names | |

**User's choice:** Rename all four.

**Criterion 4 override.**

| Option | Description | Selected |
|--------|-------------|----------|
| Drop `acceptance_run`, add a command stage | Removes and adds a stage, human gates untouched | ✓ |
| As written: drop plan gate | One trivial test task | |
| Plan gate to auto | Weakened plan gate | |

**User's choice:** Option 1 (after a request for a concise Russian explanation).
**Notes:** Amends L20's MVP-done wording.

**Stop rule.**

| Option | Description | Selected |
|--------|-------------|----------|
| 5 finished, at least 1 clean PR | Hard cap 10 tasks | ✓ |
| 5 merged PRs | Stops only on success | |
| Fixed window | N days, uncontrolled count | |

**User's choice:** 5 finished, at least 1 clean PR.

---

## Score and task-end records

| Option | Description | Selected |
|--------|-------------|----------|
| Journal facts + derived views | Optional typed fields on the journal line; `stats`/`export` derive the rest | ✓ |
| Separate scores.jsonl | Snapshot lines per run end and task end | |

**User's choice:** Journal facts + derived views, after asking what the records would look like (Claude showed example journal lines and the derived `stats --json` output).
**Notes:** Human reject feedback stays free text and is counted only, following the "humans do not assign labels" rule.

---

## stats and fixture export

| Option | Description | Selected |
|--------|-------------|----------|
| Same stage+failure in at least 3 tasks | `stats.flag_after` default 3, counts tasks not runs | ✓ |
| Failure rate per stage | Percent over a window | |

**User's choice:** Same (stage, failure kind) in at least 3 tasks.

| Option | Description | Selected |
|--------|-------------|----------|
| Task store | `<tasks_dir>/fixtures/<task-id>/`, outside the target repo | ✓ |
| Committed in the repo | e.g. `tests/fixtures/replay/` | |

**User's choice:** Task store.

---

## acceptance_run session

| Option | Description | Selected |
|--------|-------------|----------|
| Fresh session, not the implementer | New thread, same worktree, write access | ✓ |
| Same implementer thread | No executor change; agent certifies its own work | |

**User's choice:** Fresh session. Executor support is unverified and left to the planner.

---

## Claude's Discretion

- Exact failure enum names, journal field names, capture points for diff and models, how the runner sha is embedded.
- `stats` text layout, fixture file formats.
- `acceptance_run` prompt and report fields; what "end to end" means per acceptance check.
- Whether the Phase 3 SC7 probe already answers the L09 gsd questions.

## Deferred Ideas

- Failure-to-debt-task automation, replay benchmark, LLM judge (filed in `docs/ideas/`).
- Guarded `make factory.update` target.
- Per-task variant selection for A/B prompt tests.
