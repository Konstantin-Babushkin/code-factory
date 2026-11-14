# T-0031 spec: host update skips an origin sha that already rolled back

## Base

`infra/factory/update.sh`, `tests/test_infra_update.py` and the guide section
"Read its log" exist on `main` at `3935ae2` and later. This task branch was cut
at `8011a7d`, which has none of them: implement on top of current `origin/main`
(rebase the branch first).

## Goal

When an update to an `origin/main` sha ends in `rollback`, `update.sh` records
that sha. Later timer runs that see the same `origin/main` sha skip before
`code-factory drain` with `skip: <sha> failed before`, so the conveyor is not
drained again and again for a sha known to fail. As soon as `origin/main` moves to
another sha, the update runs as before.

## Behavior (exact)

- Marker file: `<git common dir>/factory-update.failed`, where the dir is the
  same `git rev-parse --path-format=absolute --git-common-dir` the lock uses
  (the lock file stays `factory-update.lock`). Content: the failed sha, one line.
- Record: `rollback()` writes `$new` to the marker before it retags `:previous`,
  and logs `rollback: recorded <sha> as failed`. If the write fails, it logs a
  line containing `error: cannot record failed sha` and continues the rollback
  unchanged. Every existing rollback cause records: `build failed`, `up failed`,
  `no healthy tick in ... s`. Exit code stays 1.
- Skip: after `skip: image is current` and before the diff check, if the marker
  exists and its first line equals `$new`, log (step `decide`)
  `skip: <new> failed before; delete <marker path> to retry` and exit 0.
  No `code-factory drain`, no `docker tag`, no `make`.
- Clear: on `done: runner at <sha>`, remove the marker (`rm -f`). A marker
  holding another sha never blocks.
- Not recorded: a quiet timeout, a conveyor drained by hand, a held lock, a
  fetch/pin error, an INT/TERM interrupt. These are not a failure of the sha.
- Log format unchanged: `<UTC time> factory-update <step>: <detail>`.

## Tests (`tests/test_infra_update.py`, same fakes and `Host` fixture)

- `test_update_records_failed_sha_on_rollback`, parametrized with ids `build`
  (`FAKE_BUILD_RC=1`) and `health` (no `healthy` flag): exit != 0, marker
  `gitdir/factory-update.failed` holds `NEW_SHA`.
- `test_update_skips_sha_that_failed_before`: marker holds `NEW_SHA`; exit 0,
  stdout has `skip: <NEW_SHA> failed before`, `assert_untouched`, log format ok.
- `test_update_retries_once_origin_moves`: marker holds `"3" * 40`; happy path
  ends with `done: runner at <NEW_SHA>`, build ran, marker is gone afterwards.
- All existing tests in the file keep passing unchanged.

## Docs

- `docs/guides/factory-container.md`, "Read its log": the `rollback:` bullet no
  longer says the next run retries the same sha; it says the sha is recorded in
  `.git/factory-update.failed` and later runs log `skip: <sha> failed before` until
  `origin/main` moves. Add the retry-by-hand command
  `rm "$(git rev-parse --git-common-dir)/factory-update.failed"`.
- `docs/architecture/decision_log.md`, L31: add one amendment line (dated
  2026-11-13, operator decision at the T-0031 discuss gate) saying a sha that rolled
  back is recorded next to the lock and skipped with `skip: <sha> failed before`
  until `origin/main` moves. This replaces T-0019's non-goal "no backoff for a sha
  that already failed".
- Debt item: `git mv docs/tech_debt/active/2026-11-13-update-retries-a-failing-sha-every-run.md`
  to `docs/tech_debt/resolved/`, `Status: resolved`, add the fix commit sha, in the
  same commit as the fix. (`main` has no `docs/tech_debt/INDEX.md`; no index row.)

## Non-goals

- No time-based backoff, no attempt counter, no retry after N hours for the same sha.
- No change to the 5-minute timer, the quiet wait, the health check or the lock.
- No Telegram from the host (L27); `runner_stale` stays the operator's alert.
- No new Python code in the runner; the change is the shell script, its test, docs.

## Rollback of this change

Revert the commit. A leftover marker file is then ignored; delete it with the
`rm` command above.

## Acceptance checks

1. `uv run pytest -q tests/test_infra_update.py 2>&1 | tail -1` -> expected: the line matches `^[0-9]+ passed` and contains no `failed` or `error`.
2. `uv run pytest -q tests/test_infra_update.py -k "records_failed_sha or skips_sha_that_failed_before or retries_once_origin_moves" 2>&1 | tail -1` -> expected: the line matches `^4 passed, [0-9]+ deselected`.
3. `grep -c 'factory-update.failed' infra/factory/update.sh; grep -c 'failed before' infra/factory/update.sh` -> expected: two numbers, each 1 or more.
4. `grep -c 'next run retries the same sha' docs/guides/factory-container.md; grep -c 'factory-update.failed' docs/guides/factory-container.md` -> expected: first number 0, second number 1 or more.
5. `sed -n '/^## L31/,/^## L32/p' docs/architecture/decision_log.md | grep -c 'failed before'` -> expected: 1 or more.
6. `test ! -e docs/tech_debt/active/2026-11-13-update-retries-a-failing-sha-every-run.md && grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-13-update-retries-a-failing-sha-every-run.md` -> expected: prints 1.
7. `make verify; echo "rc=$?"` -> expected: pytest summary line shows passed with no failed, and the last line is `rc=0`.
