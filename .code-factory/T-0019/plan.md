# T-0019 plan: host auto-update of the pinned runner (L31)

Spec: `.code-factory/T-0019/spec.md` (approved, 5-minute interval). Four commits, one
concern each, in this order. Run `make verify` after each step; the final one must
end `exit=0`.

## Step 1 — `status --json` carries `runner_sha` and `last_tick_at`

Files: `src/code_factory/operations.py`, `src/code_factory/cli.py`, `tests/test_cli.py`.

- `StatusReport` gains `last_tick_at: datetime | None`. `Operations.status` fills it
  from `self.store.read_last_tick_at()` for both the all-tasks and the one-task path.
  On `StoreError` (bad file content) log `status input unreadable`
  (`source=last_tick_at`, `reason`) and use `None`: status must not fail over it.
- `status_as_json(report, runner_sha)`: payload order `runner_sha`, `last_tick_at`
  (`isoformat()` or `None`), `tasks`, `errors`; still `indent=2`, so the top-level keys
  print as `  "runner_sha": "<sha>",` and `  "last_tick_at": "<iso>",` (or `null`).
  `handle_status` passes `installed_runner_sha()` (already imported in cli.py).
  Text output unchanged.
- Tests: update `test_status_json_schema_is_stable` to
  `{"runner_sha", "last_tick_at", "tasks", "errors"}`. Add
  `test_status_json_carries_runner_sha_and_last_tick_at`: write `last_tick_at` with
  `TaskStore.write_last_tick_at`, monkeypatch `code_factory.cli.installed_runner_sha` to
  return a 40-hex sha, assert both values in the JSON and that the raw output has a line
  `  "runner_sha": "<sha>",` (the shell script greps it). Also assert `last_tick_at`
  is `null` on a store that never ticked.
- Commit: `feat(status): report runner sha and last tick in status --json`.

## Step 2 — watchdog check `runner_stale`

Files: `src/code_factory/ports.py`, `src/code_factory/clients/git.py`,
`src/code_factory/models.py`, `src/code_factory/watchdog_checks.py`,
`src/code_factory/watchdog.py`, `src/code_factory/cli.py`, `tests/fakes.py`,
`tests/test_watchdog_checks.py`, `tests/test_watchdog.py`, `tests/test_git_client.py`,
`tests/test_ports_contract.py` (if it lists port implementations), any test that
builds `WatchdogCollaborators` directly (grep `WatchdogCollaborators(`).

1. **Port** (`ports.py`): `RUNNER_PATHS: tuple[str, ...] = ("src", "pyproject.toml", "uv.lock")`;
   `@dataclass(frozen=True) class LandedCommit: sha: str; landed_at: datetime`;
   `class UnknownCommit(SourceControlError)` (the running sha is not in this repo);
   a new narrow `class RunnerHistory(Protocol)` with one method
   `commits_missing_from(self, checkout: Path, sha: str, base_ref: str) -> list[LandedCommit]`
   (oldest first). Narrow protocol, not a `SourceControl` method, so the stage fakes
   stay untouched.
2. **Client** (`GitClient.commits_missing_from`): `self._ref(base_ref, ...)`; check `sha`
   with `build_info.SHA_PATTERN` or raise `SourceControlError`; run
   `git fetch --no-write-fetch-head origin +refs/heads/<base_ref>:refs/code-factory/runner-stale`
   (non-zero -> `self._failure("fetch", ...)`); `git cat-file -e <sha>^{commit}`
   (non-zero -> `UnknownCommit`); `git log --first-parent --reverse --format=%H %cI
   <sha>..refs/code-factory/runner-stale -- src pyproject.toml uv.lock`; parse each
   line into `LandedCommit(sha, datetime.fromisoformat(iso))`. One info log
   `runner history read` with `count`. Tests in `tests/test_git_client.py` with a real
   temp repo (`tests/gitrepos.py` helpers): a merge touching `src/` is listed, a
   docs-only merge is not, a sha absent from the repo raises `UnknownCommit`, a bad
   remote raises `SourceControlError`.
3. **Config** (`models.py`): `class RunnerStaleCheck(FrozenModel): threshold_minutes:
   PositiveInt = 120; action: WatchdogAction = WatchdogAction.ALERT`;
   `WatchdogChecks.runner_stale: RunnerStaleCheck = Field(default_factory=RunnerStaleCheck)`.
4. **Pure check** (`watchdog_checks.py`): `CheckName.RUNNER_STALE = "runner_stale"`;
   `@dataclass(frozen=True) class RunnerLag: running_sha: str; oldest_sha: str;
   oldest_landed_at: datetime; missing: int`; snapshot field
   `runner_lag: RunnerLag | None = None`; `runner_stale(snapshot) -> list[Finding]`:
   `[]` when `runner_lag is None` or `now - oldest_landed_at <= threshold`; else one
   `Finding(RUNNER_STALE, None, f"running {sha[:7]} lacks {missing} runner commits on
   origin, oldest landed {whole_minutes(age)} min ago", f"{threshold} min",
   "git log origin/<base_ref>", f"runner_stale:{running_sha}:{oldest_sha}")`. The source
   string takes `snapshot.config.target.base_ref`. Add to `run_checks` and `action_of`.
5. **I/O** (`watchdog.py`): `WatchdogCollaborators` gains `runner_history: RunnerHistory`
   and `runner_sha: Callable[[], str | None]`. `_snapshot` sets `runner_lag` from a new
   `_runner_lag(config)`:
   - `target.checkout is None` -> info `runner freshness probe skipped`
     (`reason="target.checkout is not set"`), `None`;
   - `runner_sha()` is `None` -> same log, `reason="no pinned runner sha"`, `None`;
   - `UnknownCommit` -> info `runner freshness probe skipped`, `reason=str(error)`, `None`;
   - other `SourceControlError` or `OSError` -> warning
     `runner freshness probe failed` with `reason`, `None`;
   - empty list -> `None`; else `RunnerLag(sha, commits[0].sha, commits[0].landed_at, len(commits))`.
6. **Wiring** (`cli.py` `default_watchdog_collaborators`):
   `runner_history=GitClient.from_environ(environ)`, `runner_sha=installed_runner_sha`.
7. **Fakes/tests**:
   - `tests/fakes.py`: `FakeRunnerHistory(commits: list[LandedCommit] = [], error:
     SourceControlError | None = None)`, recording calls.
   - `tests/test_watchdog.py`: `offline()` also sets `runner_history=FakeRunnerHistory()`
     and `runner_sha=lambda: None` so existing tests are unchanged. Add
     `test_runner_stale_probe_without_network_logs_and_finds_nothing`: config with
     `target.checkout` set, `runner_sha` returns a sha, fake raises
     `SourceControlError("fetch", "Could not resolve host")`; assert no `runner_stale`
     finding, other checks still run, and a `caplog` record `runner freshness probe failed`.
     Also one test that a lagging fake + running sha over 2 h yields a sent alert, and a
     second `run()` sends nothing new (ledger dedupe).
   - `tests/test_watchdog_checks.py` (table tests, fixed `now`):
     `test_runner_stale_fresh_has_no_finding` (`runner_lag=None`),
     `test_runner_stale_under_threshold_has_no_finding` (age 119 min; also exactly
     120 min -> none), `test_runner_stale_over_threshold_has_one_finding_per_episode`
     (age 121 min -> one finding with key `runner_stale:<run>:<oldest>`; a second
     snapshot with `missing+1` and the same oldest -> same key; a new running sha ->
     different key). Add `RUNNER_STALE` to any existing table that enumerates checks or
     `action_of`.
- Commit: `feat(watchdog): alert when the running runner lags origin main (runner_stale)`.

## Step 3 — `infra/factory/update.sh` and `make factory.update`

Files: `infra/factory/update.sh` (new, mode 755), `Makefile`,
`tests/test_infra_update.py` (new).

**Makefile**: add `factory.update` to `.PHONY`; target
`factory.update: ## host timer, every 5 min: rebuild the pinned runner from origin/main when quiet (L31)`
with recipe `@infra/factory/update.sh`.

**Script** (POSIX sh, `set -eu`), structure:

```
cd "$(dirname "$0")/../.."
IMAGE=code-factory/factory; POLL=${UPDATE_POLL_SECONDS:-30}
QUIET_TIMEOUT=${UPDATE_QUIET_TIMEOUT_SECONDS:-3600}; HEALTH_TIMEOUT=${UPDATE_HEALTH_TIMEOUT_SECONDS:-600}
log()   { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) factory-update $1: $2"; }
cf()    { docker exec factory code-factory "$@"; }
status_json() { cf status --json; }
json_value() { sed -n "s/^  \"$1\": \"\{0,1\}\([^\",]*\)\"\{0,1\},\{0,1\}\$/\1/p"; }   # top-level key
```

Steps, each one `log` line (step names: `lock fetch pin decide stop quiet tag build up
baseline start health done rollback error`):

1. `exec 9>"$(git rev-parse --path-format=absolute --git-common-dir)/factory-update.lock"`;
   `flock -n 9 || { log lock "skip: another update is running"; exit 0; }`.
2. `git fetch origin main || { log error "error: fetch failed"; exit 1; }`;
   `new=$(git rev-parse origin/main)`; `log fetch "origin/main $new"`.
3. `pin=$(docker image inspect "$IMAGE:dev" --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' 2>/dev/null || true)`;
   empty -> `error: image revision unknown`, exit 1; `log pin "image at $pin"`.
4. Equal -> `log decide "skip: image is current"`, exit 0.
   `changed=$(git diff --name-only "$pin" "$new") || { error: ... ; exit 1; }`;
   `printf '%s\n' "$changed" | grep -qE '^(infra/factory/|Makefile$)'` -> `skip: diff touches infra/factory/ or Makefile`, exit 0;
   `grep -qE '^(src/|pyproject\.toml$|uv\.lock$)'` fails -> `skip: no runner change`, exit 0.
5. `out=$(cf stop)`; `case $out in *"already stopped"*) log stop "skip: conveyor stopped by hand"; exit 0;; esac`;
   `stopped_by_us=1; trap on_exit EXIT; trap 'exit 1' INT TERM`, where `on_exit` runs
   `cf start` once (and logs `start`) only while `stopped_by_us=1`.
6. Quiet loop: deadline `$(( $(date +%s) + QUIET_TIMEOUT ))`; while
   `status_json | grep -q '"status": "running"'`: past deadline -> `log quiet "skip: conveyor not quiet after $QUIET_TIMEOUT s"`, `start_conveyor`, exit 0; else `sleep "$POLL"`.
   `start_conveyor` = `cf start` + `stopped_by_us=0` + `log start ...`.
7. `docker tag "$IMAGE:dev" "$IMAGE:previous"`.
8. `make factory.build REF="$new" || rollback "build failed"`.
9. `make factory.up || rollback "up failed"`.
10. `baseline=$(status_json | json_value last_tick_at)`.
11. `start_conveyor`.
12. Health loop until deadline `HEALTH_TIMEOUT`: `s=$(status_json)`; healthy when
    `json_value runner_sha` = `$new` and `json_value last_tick_at` is non-empty, not
    `null`, and != `$baseline`; then `log done "done: runner at $new"`, exit 0. Timeout
    -> `rollback "no healthy tick in $HEALTH_TIMEOUT s"`.

`rollback REASON`: `log rollback "rollback: $REASON"`; `docker tag "$IMAGE:previous" "$IMAGE:dev"`
(log `rollback: retag :previous`, failure logged), `make factory.up` (log
`rollback: up`), `start_conveyor` (log `rollback: start`); `exit 1`. Use
`cmd || log rollback "rollback: <step> failed"` so a failing step does not stop the
rest. The `set -e` exit paths elsewhere keep the EXIT trap, so the conveyor is never
left stopped by the script.

No `git checkout|reset|pull|merge|stash|clean` anywhere (an acceptance check greps it).

**Tests** (`tests/test_infra_update.py`): a fixture builds `tmp/bin` with four fakes via
`stubs.write_script`; each appends `<name> $*` to `tmp/calls.log`. Behaviour driven by
files in `tmp/` and env:

- `git`: `rev-parse --path-format=absolute --git-common-dir` -> `echo $tmp/gitdir`;
  `fetch` -> exit `${FAKE_FETCH_RC:-0}`; `rev-parse origin/main` -> `$NEW_SHA`;
  `diff --name-only` -> `cat $tmp/diff.txt`.
- `docker`: `image inspect` -> `$PIN_SHA`; `tag` -> log only;
  `exec factory ...` -> `shift 2; exec "$@"` (runs the fake `code-factory`).
- `make`: log; `factory.build` exits `${FAKE_BUILD_RC:-0}`.
- `code-factory`: `stop` -> `already stopped` if `$tmp/stopped_by_hand` exists, else
  `stopped: ...`; `start` -> `started`; `status --json` -> prints the indent=2 shape with
  `"runner_sha": "$HEALTH_SHA"`, `"last_tick_at"` = a new value per call when
  `$tmp/healthy` exists (counter file) else a fixed value, and one task with
  `"status": "running"` while `$tmp/running` exists.
- Env: `PATH=$tmp/bin:$PATH`, `UPDATE_POLL_SECONDS=0`,
  `UPDATE_QUIET_TIMEOUT_SECONDS=1`, `UPDATE_HEALTH_TIMEOUT_SECONDS=1`, timeout 30 s on
  `run`.

Tests (names exactly as the spec): `test_update_skips_build_when_image_is_current`,
`test_update_skips_build_on_docs_only_diff`, `test_update_skips_and_logs_on_infra_diff`,
`test_update_starts_again_when_conveyor_never_quiet`,
`test_update_happy_path_runs_steps_in_order`, `test_update_rolls_back_on_failed_build`,
`test_update_rolls_back_without_healthy_tick`,
`test_update_exits_at_once_while_lock_is_held` (hold the lock with
`subprocess`-free `fcntl.flock` on `$tmp/gitdir/factory-update.lock` in the test; assert
exit 0, the skip line, and no `docker`/`make`/`git fetch` in the call log),
`test_update_does_not_start_when_stopped_by_hand`. Order asserts compare the index of
each expected call line in `calls.log`. Each log line matches
`^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ factory-update [a-z]+: `.

- Commit: `feat(infra): auto-update the pinned runner from the host (L31)`.

## Step 4 — guide and decision log

Files: `docs/guides/factory-container.md`, `docs/architecture/decision_log.md`.

- Guide, `## Update the pinned runner` rewritten (keep the label-read snippet, the
  stage-rename note and the smoke warning):
  what the auto update does and the skip/rollback rules; the 5-minute interval and
  that overlapping runs log `skip: another update is running`; systemd user timer
  (`~/.config/systemd/user/factory-update.service` with
  `ExecStart=/usr/bin/make -C <repo> factory.update`, `factory-update.timer` with
  `OnBootSec=5min` and `OnUnitActiveSec=5min`, `systemctl --user enable --now
  factory-update.timer`, `loginctl enable-linger $USER`); cron
  (`*/5 * * * * cd <repo> && make factory.update >> ~/.local/state/factory-update.log 2>&1`);
  read the log (`journalctl --user -u factory-update`, or the cron file) and a short
  table of `skip:`, `rollback:`, `done:`, `error:` lines; roll back by hand
  (`docker tag code-factory/factory:previous code-factory/factory:dev`,
  `make factory.up`, `code-factory start`; or `make factory.build REF=<old sha>`
  as before). No `30min` / `*/30` anywhere in the file.
- Decision log L31: change "every 30 minutes" to "every 5 minutes" on the same line;
  add `Amended 2026-11-13: interval 30 -> 5 min, operator decision (a check is only a
  git fetch and an image inspect).`; add an `Implementation notes` paragraph: health
  via the new `status --json` keys; operator stop wins (`skip: conveyor stopped by
  hand`); EXIT trap restarts the conveyor; decide before stop; watchdog fetches into the
  private ref `refs/code-factory/runner-stale`; episode key
  `runner_stale:<running>:<oldest missing>`; `RunnerHistory` port; probe skipped when
  the running sha is not in the target repo. L28 D-02 bullet gets "Superseded by L31."
- Commit: `docs(factory): auto-update guide and L31 notes`.

## Final check

Run every acceptance check from the spec, in order, from the worktree root; last:
`make verify; echo "exit=$?"` -> `exit=0`. No tech-debt item is planned; file one only
if a shortcut is taken.
