# T-0003 spec: continue_rebase handles every path of the replayed commit

## Goal
`GitClient.continue_rebase` (src/code_factory/clients/git.py) must finish a rebase
stop whose replayed commit contains renamed, space-containing, non-ASCII or binary
paths, must not build an argv whose length grows with the commit size, and must fail
with an explicit, named error (not a pathspec error) on a path git hands back that is
not valid UTF-8. `_unmerged` must report real (unquoted) file names, which also
resolves the overlapping debt item `2026-11-09-git-unmerged-paths-quoted`.

## Required changes (src/code_factory/clients/git.py only)
1. `_unmerged`: run `git diff --name-only -z --diff-filter=U` and split on NUL
   (same parse as `_staged`). Result stays sorted and de-duplicated.
2. One shared parse for both `_unmerged` and `_staged` output: if any name contains
   U+FFFD (what `process.run`'s `errors="replace"` produces for non-UTF-8 bytes), raise
   `SourceControlError` via `_error("diff", ...)` whose detail starts with
   `unsupported path` (e.g. `unsupported path: 'bad�.txt'`). Raised before any
   staging, so the rebase stays in progress and nothing new is staged.
3. Staging in `continue_rebase`: replace `["add", "-A", "--", *candidates]` with
   `["--literal-pathspecs", "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul"]`
   and feed the candidates NUL-joined on stdin. This needs `_run` to accept and pass
   an optional `stdin_text` through to `process.run` (it already supports
   `stdin_text`). `--literal-pathspecs` stops `*`, `?`, `[` in names being read as globs.
   Verified on git 2.39.5 in this container: rename, space, glob-char, binary and
   non-ASCII paths stage and `rebase --continue` succeeds.
4. Marker scan logic and candidate set (unmerged ∪ staged-non-deleted) unchanged.
   A log line is emitted on the unsupported-path branch (`logger.warning`, message
   `"git path not utf-8"`; extra fields are the implementer's choice).

## Required tests (tests/test_git_client.py, these exact names)
- `test_continue_stages_a_renamed_file_from_the_replayed_commit`: branch commit
  renames `old.txt`->`new.txt` and edits `a.txt`; base edits `a.txt`; resolve `a.txt`;
  `continue_rebase` -> `Clean()`; `HEAD` tree has `new.txt`, not `old.txt`.
- `test_continue_stages_non_ascii_space_and_binary_paths`: branch commit adds
  `café.txt`, `with space.txt`, `g[1].txt`, binary `bin.dat` (contains NUL bytes) and
  edits `a.txt`; base edits `a.txt`; resolve; -> `Clean()`; all four in `HEAD` tree.
- `test_conflict_on_a_non_ascii_file_reports_the_real_name`: `make_conflict(repos,
  "café.txt")`; `rebase` -> `Conflict(files=("café.txt",))`; `continue_rebase` with
  markers still present -> `Conflict(files=("café.txt",))`.
- `test_continue_raises_on_an_undecodable_path`: branch commit adds a file named with
  bytes `b"bad\xff.txt"` (create via `os.fsdecode`) plus a conflicting `a.txt` edit;
  resolve `a.txt`; `continue_rebase` raises `SourceControlError` matching
  `unsupported path`; `rebase_in_progress` is still True.
Existing tests keep passing unchanged (the `failing_git` stub still matches `add -A`).

## Docs
In the same commit: resolve both debt items
`docs/tech_debt/active/2026-11-09-continue-rebase-scans-whole-replayed-commit.md` and
`docs/tech_debt/active/2026-11-09-git-unmerged-paths-quoted.md` — `Status: resolved`,
`Resolved in: <sha or commit subject>` (repo convention), `git mv` to `docs/tech_debt/resolved/`, move both INDEX rows
under `## Resolved`.

## Non-goals
- No change to `process.run` decoding (stays `errors="replace"`); no bytes-mode git client.
- Non-UTF-8 paths are rejected, not supported.
- No change to which paths are scanned/staged (unmerged ∪ staged), the marker rule,
  `rebase`/`abort_rebase` behavior, or callers of `continue_rebase`.
- No test that builds a tens-of-thousands-file commit; the E2BIG fix is checked by argv shape.
- No refactor of other `GitClient` methods.

## Acceptance checks
1.
```
cd /home/factory/.t3/worktrees/code-factory/cf-T-0003-2026-11-09-co-23a3b6bee0b3e290 && uv run pytest "tests/test_git_client.py::test_continue_stages_a_renamed_file_from_the_replayed_commit" "tests/test_git_client.py::test_continue_stages_non_ascii_space_and_binary_paths" "tests/test_git_client.py::test_conflict_on_a_non_ascii_file_reports_the_real_name" "tests/test_git_client.py::test_continue_raises_on_an_undecodable_path" -q -p no:cacheprovider 2>&1 | tail -1 -> expected: the line starts with "4 passed" and contains neither "failed" nor "error"
```

2.
```
cd /home/factory/.t3/worktrees/code-factory/cf-T-0003-2026-11-09-co-23a3b6bee0b3e290 && {
uv run python - <<'PY'
import os, subprocess, tempfile
from pathlib import Path
from code_factory.clients.git import PROGRAM, GitClient
from code_factory.ports import SourceControlError
def sh(cwd, *a): subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True, env=env)
def scenario(extra):
    root = Path(tempfile.mkdtemp()); r = root / "r"
    sh(root, "init", "-q", "-b", "main", str(r))
    (r / "a.txt").write_text("one\ntwo\n"); (r / "old.txt").write_text("x\n")
    sh(r, "add", "-A"); sh(r, "commit", "-qm", "seed"); sh(r, "checkout", "-qb", "br")
    (r / "a.txt").write_text("branch\ntwo\n"); sh(r, "mv", "old.txt", "new.txt"); extra(r)
    sh(r, "add", "-A"); sh(r, "commit", "-qm", "br"); sh(r, "checkout", "-q", "main")
    (r / "a.txt").write_text("main\ntwo\n"); sh(r, "commit", "-qam", "m"); sh(r, "checkout", "-q", "br")
    c = GitClient(PROGRAM, env=env, timeout_seconds=30)
    first = c.rebase(r, "main"); (r / "a.txt").write_text("merged\ntwo\n")
    return r, c, first
env = {"PATH": os.environ["PATH"], "HOME": tempfile.mkdtemp(), "GIT_CONFIG_NOSYSTEM": "1",
       "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
def good(r):
    (r / "café.txt").write_text("c\n"); (r / "with space.txt").write_text("s\n")
    (r / "g[1].txt").write_text("g\n"); (r / "bin.dat").write_bytes(b"\x00\x01\xff\x00")
r, c, first = scenario(good)
print("first:", first)
print("continue:", c.continue_rebase(r))
root = Path(tempfile.mkdtemp()); q = root / "q"
sh(root, "init", "-q", "-b", "main", str(q)); (q / "café.txt").write_text("one\n")
sh(q, "add", "-A"); sh(q, "commit", "-qm", "seed"); sh(q, "checkout", "-qb", "br")
(q / "café.txt").write_text("branch\n"); sh(q, "commit", "-qam", "b"); sh(q, "checkout", "-q", "main")
(q / "café.txt").write_text("main\n"); sh(q, "commit", "-qam", "m"); sh(q, "checkout", "-q", "br")
qc = GitClient(PROGRAM, env=env, timeout_seconds=30)
print("non-ascii conflict:", qc.rebase(q, "main"), qc.continue_rebase(q))
def bad(r): (r / os.fsdecode(b"bad\xff.txt")).write_text("b\n")
r, c, _ = scenario(bad)
try:
    c.continue_rebase(r); print("undecodable: no error")
except SourceControlError as e:
    print("undecodable:", "unsupported path" if "unsupported path" in str(e) else "other error", "| in progress:", c.rebase_in_progress(r))
PY
} 2>&1 | tail -4 -> expected: exactly these four lines: "first: Conflict(files=('a.txt',))", "continue: Clean()", "non-ascii conflict: Conflict(files=('café.txt',)) Conflict(files=('café.txt',))", "undecodable: unsupported path | in progress: True"
```

3.
```
cd /home/factory/.t3/worktrees/code-factory/cf-T-0003-2026-11-09-co-23a3b6bee0b3e290 && F=src/code_factory/clients/git.py; grep -qe '--pathspec-from-file=-' $F && grep -qe '--pathspec-file-nul' $F && grep -qe '--literal-pathspecs' $F && ! grep -qF '"--", *candidates' $F && echo STAGING-OK -> expected: prints STAGING-OK
```

4.
```
cd /home/factory/.t3/worktrees/code-factory/cf-T-0003-2026-11-09-co-23a3b6bee0b3e290 && for n in 2026-11-09-continue-rebase-scans-whole-replayed-commit 2026-11-09-git-unmerged-paths-quoted; do test -f docs/tech_debt/resolved/$n.md && ! test -e docs/tech_debt/active/$n.md && grep -q '^Status: resolved$' docs/tech_debt/resolved/$n.md && grep -q '^Resolved in: .' docs/tech_debt/resolved/$n.md && test "$(sed -n '/^## Resolved/,$p' docs/tech_debt/INDEX.md | grep -c "resolved/$n.md")" = 1 && ! grep -q "active/$n.md" docs/tech_debt/INDEX.md && echo "$n OK"; done -> expected: prints exactly two lines: "2026-11-09-continue-rebase-scans-whole-replayed-commit OK" and "2026-11-09-git-unmerged-paths-quoted OK"
```

5.
```
cd /home/factory/.t3/worktrees/code-factory/cf-T-0003-2026-11-09-co-23a3b6bee0b3e290 && make verify 2>&1 | tail -3; echo exit=${PIPESTATUS[0]} -> expected: last line is "exit=0" and the pytest summary above it shows passed with no failed
```

On today's code check 2 prints a quoted `"caf\303\251.txt"` conflict name and `undecodable: other error`.

## Open questions
None. ASSUMPTION: a name genuinely containing U+FFFD is also rejected as unsupported — acceptable, indistinguishable after decoding.
