# T-0031 plan: skip an origin sha that already rolled back

Spec: `.code-factory/T-0031/spec.md` (approved at the discuss gate 2026-11-13).

## Step 0: bring the branch up to main

The branch sits at `8011a7d`, a strict ancestor of `origin/main` (`3935ae2`), which
holds `infra/factory/update.sh` and `tests/test_infra_update.py`.

- `git fetch origin main && git merge --ff-only origin/main`
- Check: `test -x infra/factory/update.sh && uv run pytest -q tests/test_infra_update.py | tail -1`
  shows `16 passed` (baseline before any change).
- No history rewrite; untracked `.code-factory/T-0031/` is untouched.

## Step 1: tests first (`tests/test_infra_update.py`)

Use the existing `host` fixture, fakes, `assert_untouched` and `assert_log_format`.
Add a constant `MARKER = "factory-update.failed"` and a helper
`marker(host) -> Path` returning `host.root / "gitdir" / MARKER` (the fake git answers
`rev-parse --path-format=absolute` with `$FAKE_DIR/gitdir`).

- `test_update_records_failed_sha_on_rollback`, `@pytest.mark.parametrize` with ids
  `build` and `health`:
  - `build`: `host.update(FAKE_BUILD_RC="1")`.
  - `health`: unlink `host.root / "healthy"`, then `host.update()`.
  - Assert `returncode != 0`, `marker(host).read_text().strip() == NEW_SHA`,
    `f"rollback: recorded {NEW_SHA} as failed"` in stdout.
- `test_update_skips_sha_that_failed_before`: write `NEW_SHA + "\n"` to the marker;
  assert `returncode == 0`, `f"skip: {NEW_SHA} failed before"` in stdout,
  `assert_untouched(host)`, `assert_log_format(result)`.
- `test_update_retries_once_origin_moves`: write `"3" * 40 + "\n"` to the marker;
  assert `returncode == 0`, `f"done: runner at {NEW_SHA}"` in stdout,
  `f"make factory.build REF={NEW_SHA}"` in calls, `not marker(host).exists()`.
- Check: `uv run pytest -q tests/test_infra_update.py -k "records_failed_sha or skips_sha_that_failed_before or retries_once_origin_moves"`
  fails (red) before Step 2.

## Step 2: script (`infra/factory/update.sh`)

1. Replace the lock line: compute the common dir once,
   `state_dir=$(git rev-parse --path-format=absolute --git-common-dir)`, use it for the lock
   (`exec 9>"$state_dir/factory-update.lock"`) and set `failed_marker="$state_dir/factory-update.failed"`.
   The fake git still sees exactly one `rev-parse --path-format=absolute` call.
2. In `rollback()`, as the first action after `log rollback "rollback: $1"`:
   ```sh
   if printf '%s\n' "$new" > "$failed_marker"; then
     log rollback "rollback: recorded $new as failed"
   else
     log rollback "rollback: error: cannot record failed sha"
   fi
   ```
   Everything after it (retag, up, undrain, exit 1) stays as is.
3. Right after the `skip: image is current` block, before `git diff`:
   ```sh
   if [ -f "$failed_marker" ] && [ "$(head -n 1 "$failed_marker")" = "$new" ]; then
     log decide "skip: $new failed before; delete $failed_marker to retry"
     exit 0
   fi
   ```
4. In the success branch, before `log done ...`: `rm -f "$failed_marker"`.
- No other change. Quiet timeout, drained-by-hand, lock, fetch/pin errors and INT/TERM
  never reach `rollback()`, so they never record.
- Check: Step 1 tests green; `uv run pytest -q tests/test_infra_update.py | tail -1`
  shows `20 passed`; `sh -n infra/factory/update.sh` exits 0.

## Step 3: docs

- `docs/guides/factory-container.md`, "Read its log":
  - Replace "The run exits non-zero, and the next run retries the same sha." with:
    "The run exits non-zero and records the sha in `.git/factory-update.failed`; later
    runs log `skip: <sha> failed before` until `origin/main` moves. To retry the same
    sha by hand: `rm "$(git rev-parse --git-common-dir)/factory-update.failed"`."
  - Add "a sha that failed before" to the list in the `skip: ...` bullet.
- `docs/architecture/decision_log.md`, L31: after the "Amended 2026-11-13: interval..."
  paragraph, add:
  "Amended 2026-11-13 (T-0031, operator decision at the discuss gate): a sha that rolled
  back is written to `factory-update.failed` next to the lock; later runs log
  `skip: <sha> failed before` before draining, until `origin/main` moves. A successful
  update removes the file. Replaces T-0019's non-goal "no backoff for a sha that
  already failed"."
- Check: acceptance checks 4 and 5.

## Step 4: close the debt item

- `git mv docs/tech_debt/active/2026-11-13-update-retries-a-failing-sha-every-run.md docs/tech_debt/resolved/`
- In the moved file: `Status: active` -> `Status: resolved`; add a `Resolved in:` line
  under `Status:` (same shape as `resolved/2026-11-06-gsd-tools-path-shadow.md`).
- A commit cannot name its own sha, so write `Resolved in: T-0031, commit "fix(infra): skip an
  origin sha that already rolled back"` (the subject is stable). One commit, no amend.
- No `docs/tech_debt/INDEX.md` exists on main; no index row.
- Check: acceptance check 6.

## Step 5: gate and commit

- `make verify; echo "rc=$?"` -> `rc=0`.
- One commit (one concern): `fix(infra): skip an origin sha that already rolled back`,
  body cites T-0031 and L31, trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Run all 7 acceptance checks from the spec as written.

## Rollback of this change

`git revert` the commit. A leftover `.git/factory-update.failed` is then ignored by the
old script; delete it with the `rm` command from the guide.

## Coverage of acceptance checks

| Check | Step |
|---|---|
| 1 full test file passes | 1, 2 |
| 2 four new tests | 1, 2 |
| 3 script greps | 2 |
| 4 guide greps | 3 |
| 5 L31 amendment | 3 |
| 6 debt resolved | 4 |
| 7 make verify | 5 |
