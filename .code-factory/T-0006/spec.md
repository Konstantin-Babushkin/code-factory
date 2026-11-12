# T-0006 spec — `clean_up` must not report success while the worktree remains

Source: `docs/tech_debt/active/2026-11-09-git-clean-up-broad-gone-markers.md` (Severity: must).

## Why now

The debt item's hard trigger ("fix before `clean_up` gets its first runtime caller")
has already fired: `GitClient.clean_up` is called from `src/code_factory/tick.py:527`
(merged-PR cleanup) and `src/code_factory/stages/agent.py:250` (session release).
Both treat a normal return as "worktree and branch removed".

## Current behaviour (verified, git 2.39.5)

`src/code_factory/clients/git.py`:

- `WORKTREE_GONE_MARKERS = ("is not a working tree", "No such file or directory")`.
  `"No such file or directory"` matches any ENOENT, e.g.
  `fatal: cannot change to '<path>': No such file or directory` from a wrong `-C` path.
- `clean_up` calls `_bound_worktree`. When the path is not a registered worktree it logs
  `worktree already gone` and carries on, **even if the directory exists on disk**. It
  then deletes the local and remote branch and logs `task git state removed`, leaving an
  unregistered directory behind (silent partial success).
- A `worktree remove` that exits 0 or prints `is not a working tree` is never checked
  against the disk; nothing asserts the path is gone.

Real git messages observed:
- registered worktree whose directory was deleted: `git worktree remove --force <p>` exits 0.
- unregistered path (exists or not): `fatal: '<p>' is not a working tree`, exit 128.
- missing `-C` dir: `fatal: cannot change to '<p>': No such file or directory`, exit 128.

## Goal

`GitClient.clean_up(checkout, worktree, branch)` returns normally — and logs
`task git state removed` — only when, after it ran, the worktree path does not exist on
disk and is not registered with git, and both branches are gone. Otherwise it raises
`SourceControlError`, and it raises *before* deleting the local or remote branch, so a
retry still has the branch and the operator can inspect the leftover.

## Required changes

1. `WORKTREE_GONE_MARKERS` keeps only git's exact wording `"is not a working tree"`;
   drop `"No such file or directory"`. (The branch / remote-branch markers are untouched.)
2. Up-front refusal: if `_bound_worktree` finds the path unregistered **and the path
   exists on disk** (`Path.exists()`), raise `SourceControlError` (operation `clean up`,
   message naming the path, e.g. `<path> is not a registered worktree`) before running
   any removal or deletion command. Never delete that directory. If the path is
   unregistered and absent, keep today's `worktree already gone` log and continue.
3. Post-condition: after the `worktree remove` / `worktree prune` steps and **before**
   `branch -D`, check that the path does not exist and is no longer registered
   (re-list worktrees). If either fails, raise `SourceControlError` (operation
   `clean up`, message naming the path, e.g. `<path> still present after worktree remove`).
   An `is not a working tree` from `worktree remove` is accepted only because this check
   follows it.
4. Log a `warning` on each new refusal branch (with `branch` and `path` extras) so the
   decision shows in the journal, then raise. Callers already catch `SourceControlError`.
5. Tests in `tests/test_git_client.py` for: unregistered existing directory refused with
   branches intact; `worktree remove` exit 0 but directory left → refused before branch
   delete; `is not a working tree` while directory exists → refused; ENOENT from
   `worktree remove` is not treated as gone. Update
   `test_clean_up_never_removes_a_directory_git_does_not_know_as_a_worktree` (it
   currently expects the failure to come from `branch delete`) to expect the new up-front
   refusal. Existing passing behaviours (normal removal, twice, deleted dir, never-pushed
   branch, symlinked path, refusals for main/other-branch/detached) must keep passing.
6. Resolve the debt item in the same commit: `Status: resolved`, add a `Resolved in:`
   line (the fix commit sha, or "this commit" text if the sha cannot be known yet, matching
   repo practice), `git mv` to `docs/tech_debt/resolved/`, move its INDEX row from
   `## Active` to `## Resolved` with a `resolved/` link.

Rollback path: the change is confined to `clean_up` in `git.py` plus tests/docs; revert
the commit.

## Non-goals

- No change to `tick.py` / `stages/agent.py` callers or their retry/alert behaviour.
- No change to `BRANCH_GONE_MARKERS` or `REMOTE_BRANCH_GONE_MARKERS`.
- No automatic deletion of an unregistered directory (never `rm -rf` something git doesn't own).
- No change to the `SourceControl` port signature or `tests/fakes.py`.
- No handling of locked worktrees beyond today's (they already raise).

## Acceptance checks

`PROBE=/factory/dogfood-store/T-0006-2026-11-09-git-clean-up-broad-gone-marke/runs/01-discuss/probe_clean_up.py`.
The probe builds a throwaway origin + checkout + task worktree on branch `cf/T-0001`
in a temp dir, runs `GitClient.clean_up` through a logging git wrapper (which can fake
the `worktree remove` result), and prints one line of facts. Run from the repo root.

See `acceptance_checks` in the report; each is `<command> -> expected: <line>`.

Validated: on the current code `stranger`, `noop-remove`, `marker-present` and
`enoent-remove` print the wrong line; on a reference fix (items 1–3 above, applied to a
scratch copy) every check prints exactly the expected line.

## Open questions

None blocking. Assumption: refusing before branch deletion (rather than deleting branches
then raising) is the wanted ordering — it keeps the cleanup retryable and does nothing
destructive on an inconsistent state, per the "pick stability" rule.
