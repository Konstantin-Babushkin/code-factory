# Spec T-0010: continue_rebase ignores intended conflict-marker lines

Backlog item: `docs/tech_debt/active/2026-11-09-marker-scan-flags-intended-marker-lines.md`

## Problem

`GitClient.continue_rebase` (`src/code_factory/clients/git.py`) scans the full worktree
content of every unmerged and staged non-deleted path (`_unmerged` + `_staged`). If any
line starts with `<<<<<<<` or `>>>>>>>` (`_has_markers`), it returns `Conflict`. A
replayed commit that adds or edits a file whose real content has such lines (merge-conflict
docs, test fixtures) gets `Conflict` on every continue. The rebase stage then runs out of
attempts and ends in NEEDS_HUMAN.

## Goal

`continue_rebase` flags a path only when its worktree content holds marker lines that
neither side of the pick explains. Those are the lines git wrote. Lines that already exist
in `HEAD` (the rebased-so-far side) or in `REBASE_HEAD` (the commit being replayed) are
intended. The check honors the path's `conflict-marker-size` attribute.

## Design (what the implementer builds)

1. **Marker line rule.** Let `N` be the path's marker size. A line (from `str.splitlines()`,
   so `\r\n` is stripped) is a marker line when, for `c` in `<` or `>`, it equals `c * N`
   or starts with `c * N + " "`. `=` and `|` lines are not counted, same as today.
   A pure module-level function (for example
   `_marker_lines(text: str, size: int) -> Counter[str]`) counts marker lines by exact
   line text.
2. **Marker size.** Read it with
   `git check-attr -z conflict-marker-size -- <path>`. If the value is a positive integer,
   use it. Otherwise (`unspecified`, `unset`, `set`, garbage), use 7. A non-zero exit
   raises `SourceControlError` through `self._failure`.
3. **Baselines.** For each side `rev` in (`HEAD`, `REBASE_HEAD`), read the blob
   `<rev>:<path>` (decode as UTF-8 with `errors="replace"`, like today). If the path is
   absent in that rev, the baseline is empty. If `REBASE_HEAD` does not resolve
   (`git rev-parse --verify --quiet REBASE_HEAD` fails), use only the `HEAD` baseline and
   log a warning `"rebase head missing"`. That case is stricter, never looser. Any other
   git failure raises `SourceControlError`.
4. **Decision.** A path is flagged when it is a file in the worktree and some marker line
   text occurs more times in the worktree content than its maximum count across the
   baselines. Skip the baseline git calls when the worktree content has no marker lines.
   Keep the decision a pure function (counts in, bool out), with table tests.
5. **Candidates unchanged.** Keep scanning unmerged ∪ staged non-deleted paths. The staged
   set guards the WR-03 case: an agent `git add`s a file that still has markers.
   Everything after the scan stays the same: the `Conflict` return, the `"git rebase has
   unresolved markers"` log line, staging via `STAGE_FROM_STDIN`, `rebase --continue`.
6. Replace `CONFLICT_MARKERS` / `_has_markers` with the new code. Delete what becomes
   unused.
7. **Tests** in `tests/test_git_client.py` (real git via `gitrepos`), at least:
   - a replayed commit adds a file with intended marker lines → `Clean`, file committed;
   - a replayed commit edits a file whose `HEAD` content has marker lines → `Clean`;
   - a real conflict inside such a file, staged unresolved → `Conflict((path,))`, rebase
     still in progress, HEAD unchanged;
   - `conflict-marker-size=10`: unresolved 10-char markers → `Conflict`; a resolution that
     adds a new 7-char `<<<<<<< x` line → `Clean`;
   - default size: a resolution that adds a new `<<<<<<< x` line found in neither side →
     `Conflict`;
   - `REBASE_HEAD` missing → falls back to the HEAD-only baseline and logs the warning
     (fake git wrapper, like `failing_git`);
   - table tests for the pure marker-line and decision functions.
   All existing `continue_rebase` tests keep passing unchanged.
8. **Debt file.** Set `Status: resolved`, add `Resolved in: <commit sha>`, `git mv` it to
   `docs/tech_debt/resolved/`, and move its row in `docs/tech_debt/INDEX.md` to the
   resolved section. Do all of this in the fix commit.

A prototype of points 1–4 (about 30 lines) passed all 97 existing tests in
`tests/test_git_client.py` and checks c1–c5 below. On today's code, c1, c2 and c4 fail.
c3 and c5 are guards that pass both before and after.

## Decision vs the brief

The backlog item suggests diffing only the lines added relative to `HEAD`
(`git diff --cached -U0`). That does not fix the main case. When the replayed commit itself
adds the doc or fixture, its marker lines are "added relative to HEAD" and would still be
flagged (check c1). The WR-11 idea (scan only `--diff-filter=U` and require a `=======`
line) would reopen WR-03. A staged file with leftover markers is no longer unmerged. Using
both sides of the pick as the baseline covers both cases.

## Non-goals

- No change to `rebase`, `abort_rebase`, `_rebase_outcome`, `_unmerged`, `_staged`, or the
  rebase stage / lifecycle code.
- No detection of `=======` or `|||||||` leftovers on their own.
- Known false positive, accepted because it fails closed: a correct resolution that keeps
  marker lines from both sides, so a line appears more often than on either side alone,
  still returns `Conflict`.
- No support for non-UTF-8 content beyond today's `errors="replace"` decoding.

## Acceptance checks

Scripts live in `.code-factory/T-0010/checks/`. Each one builds throwaway repos with
`tests/gitrepos.py` and drives a real `GitClient`.

1. `bash .code-factory/T-0010/checks/c1.sh -> expected: output is exactly ADDED FILE KEPT`
   (the replayed commit adds `docs/merge.md` with intended markers; continue → Clean)
2. `bash .code-factory/T-0010/checks/c2.sh -> expected: output is exactly EDITED FILE KEPT`
   (the replayed commit edits a file whose HEAD content has markers; continue → Clean)
3. `bash .code-factory/T-0010/checks/c3.sh -> expected: output is exactly LEFTOVER CAUGHT`
   (a real conflict in that doc, staged unresolved → Conflict, HEAD unchanged)
4. `bash .code-factory/T-0010/checks/c4.sh -> expected: output is exactly MARKER SIZE HONORED`
5. `bash .code-factory/T-0010/checks/c5.sh -> expected: output is exactly NEW MARKER CAUGHT`
6. `uv run pytest -q tests/test_git_client.py 2>&1 | tail -1 -> expected: a line containing " passed" and not containing "failed"`
7. `grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-09-marker-scan-flags-intended-marker-lines.md; test ! -e docs/tech_debt/active/2026-11-09-marker-scan-flags-intended-marker-lines.md && echo MOVED -> expected: two lines, 1 then MOVED`
8. `make verify; echo EXIT=$? -> expected: last line EXIT=0`
