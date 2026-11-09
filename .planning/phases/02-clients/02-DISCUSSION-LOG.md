# Phase 2: Clients - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-11-09
**Phase:** 02-clients
**Areas discussed:** Git conflict + cleanup, Replay-safe client ops, ThreadState run identity

Existing context (2026-11-06, old scope) was updated, not replaced. P2-D01..P2-D10 re-validated against the L18/L20-L22 rewrite and kept. Stale items fixed: decision id (L23, not L18), plan numbering (new plans start at 02-02), CLIENT-03 `review.md` wording.

---

## Git: rebase conflict state

| Option | Description | Selected |
|--------|-------------|----------|
| Abort, return conflict | `git rebase --abort`, typed `Conflict(files)` | |
| Leave rebase in progress | Markers stay in worktree for a human or agent | ✓ (via operator note) |
| Abort and save file list | Abort plus conflict paths in `rebase_result` | |

**User's choice:** Free text: "most of the time agent can resolve conflict on its own. We should let agent try".
**Notes:** Changes locked STAGE-04 ("conflict -> blocked") and design v0 §8; pipeline wiring deferred to Phase 3 discuss.

## Git: who finishes the rebase

| Option | Description | Selected |
|--------|-------------|----------|
| Runner via client | `continue_rebase()` after the agent's report | ✓ |
| Agent runs `git rebase --continue` | Client only checks `rebase_in_progress()` | |

**User's choice:** Runner finishes. User first asked how the agent signals it; answer: the `code-factory report` call that ends every agent stage.

## Git: push mode

Not decided by the user ("why you ask it? is it probable and important?"). Agent decided: always `--force-with-lease`, typed `PushRejected` on a lost lease. Low stakes.

## Git: worktree and branch cleanup

| Option | Description | Selected |
|--------|-------------|----------|
| git client, plain git | `worktree remove` + `branch -D` | ✓ (assumed) |
| T3 archive owns it | unverified in t3 0.1.7 | |
| Needs probe first | | |

**User's choice:** Free text: "on successful landing we can remove worktree".
**Notes:** Remove only after a merged PR; cancelled keeps the worktree. Mechanism (plain git) is the agent's assumption, flagged for the researcher.

## Replay-safe: thread start

| Option | Description | Selected |
|--------|-------------|----------|
| Client find-or-create by branch | Replay-safe inside the client | |
| Executor handles it | Client dumb | |
| Accept the duplicate | | first pick |
| Typed error + recovery in Phase 3 | `find_thread(branch)` + `ThreadBranchTaken` | ✓ (final) |

**User's choice:** First "Accept the duplicate"; agent pushed back (violates the replay-safety invariant, and a second start on a taken branch probably fails, leaving a task stuck); user switched to typed error + Phase 3 recovery.

## Replay-safe: draft PR

Decided by analogy, not asked: `find_pr(head)` + typed `PrAlreadyExists`.

## Run identity

| Option | Description | Selected |
|--------|-------------|----------|
| Plain ids, executor compares | `SendReceipt(run_id, delivery)`, `ThreadState.latest_run_id/active_run_id` | ✓ |
| Client answers run-scoped | `show(thread_id, run_id) -> RunState` | |
| No run ids, timestamps only | | |

## Claude's Discretion

- Plan/wave split, helper names, fixture names, exact `GitClient` signatures beyond P2-D11..D13.
- Error classification for retry; shared contract tests for fake and real client (area 4, not selected).

## Deferred Ideas

- Agent-resolved rebase conflicts: STAGE-04 / pipeline change, Phase 3 discuss.
