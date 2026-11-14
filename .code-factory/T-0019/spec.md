# T-0019 spec: host auto-update of the pinned runner (L31)

Source of truth: `docs/architecture/decision_log.md` L31 (amends L28 D-02). This spec
pins the details L31 leaves open.

**Operator amendment (2026-11-13, discuss reject):** the host timer runs every
**5 minutes**, not 30. A run that finds nothing to do costs one `git fetch` and one
`docker image inspect`, so fixes land with no long gap. L31's "every 30 minutes" is
edited to 5 and gets an amendment line: "Amended 2026-11-13: interval 30 -> 5 min,
operator decision (a check is only a git fetch and an image inspect)." Keep the
phrases `every 5 minutes` and `30 -> 5 min` each unbroken on one line (a check greps
them). A run that
waits for quiet (up to 60 min) overlaps later timer runs; those hit the lock and exit
with `skip: another update is running`, which is expected and harmless. Anything here that L31 does not say is a planner
choice and is appended to L31 as an "Implementation notes" paragraph in the same change.

## Goal

Merged runner fixes reach the running container without a human: a host timer runs
`make factory.update` every 5 minutes (operator amendment of L31, was 30); it rebuilds and restarts the pinned image only
when `origin/main` has runner changes and the conveyor is quiet, rolls back on a failed
build or an unhealthy start, and a container watchdog check alerts once when the
running runner stays behind `origin/main` for over 2 hours.

## Grounding (read before implementing)

- Image: `code-factory/factory:dev`, container name `factory` (`infra/factory/compose.yaml`).
- Pin: image label `org.opencontainers.image.revision` (L28 D-01), set by
  `make factory.build REF=<sha>`.
- `code-factory stop` prints `stopped: ...` when it created STOP, `already stopped` when
  STOP was there; `start` lifts it (`src/code_factory/cli.py` handle_stop/handle_start).
- `tick` writes `last_tick_at` on every run, also while stopped (`tick.py`).
- `status --json` today has only `tasks` and `errors`; it carries neither `runner_sha`
  nor `last_tick_at`. `installed_runner_sha()` lives in `build_info.py`.
- Watchdog: pure checks in `watchdog_checks.py` (`CheckName`, `Finding`, `run_checks`,
  `action_of`), I/O in `watchdog.py` (`Watchdog._snapshot`, `WatchdogCollaborators`),
  config in `models.py` (`WatchdogChecks`). Alert dedupe is by `Finding.key` (ledger).
- Git: `git log --first-parent <a>..<b> -- <paths>` lists merge commits on main that
  touch the paths (checked on git 2.39); a first-parent commit's committer date is the
  time it landed on main.

## Part A: `infra/factory/update.sh` and `make factory.update`

POSIX `sh`, `set -eu`, executable. `make factory.update` runs `infra/factory/update.sh`
(add to `.PHONY`, one `##` help comment). The script `cd`s to the repo root
(`$(dirname "$0")/../..`) and calls only `git`, `docker`, `make`, `flock`, `date`,
`sleep`, `grep`, `sed`. Container commands are always `docker exec factory code-factory
<args>` (no `-it`), so a fake `docker` can pass `exec factory <rest>` through.

### Log lines

Every step prints exactly one line to stdout:
`<UTC ISO-8601> factory-update <step>: <detail>`. No Telegram (L27). Required
substrings (tests and the guide use them):

| Situation | Required substring | Exit |
|---|---|---|
| lock held by another run | `skip: another update is running` | 0 |
| label == origin/main sha | `skip: image is current` | 0 |
| diff touches `infra/factory/` or `Makefile` (wins over runner paths) | `skip: diff touches infra/factory/ or Makefile` | 0 |
| diff has no `src/`, `pyproject.toml`, `uv.lock` path | `skip: no runner change` | 0 |
| `stop` printed `already stopped` | `skip: conveyor stopped by hand` | 0 |
| still a `running` task at the quiet deadline | `skip: conveyor not quiet` | 0 |
| healthy after swap | `done: runner at <new sha>` | 0 |
| build, up or health failed | `rollback:` (one line per rollback step) | 1 |
| fetch fails, label empty or not a commit | `error:` | 1 |

### Steps, in order

1. **Lock.** `exec 9>"$(git rev-parse --path-format=absolute --git-common-dir)/factory-update.lock"`;
   `flock -n 9` or log the lock skip and exit 0. The lock comes before every other
   command (no docker, no fetch).
2. **Fetch.** `git fetch origin main`; `new=$(git rev-parse origin/main)`.
3. **Read pin.** `docker image inspect code-factory/factory:dev --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}'`.
4. **Decide.** Equal to `new` -> image-current skip. Else `git diff --name-only <pin> <new>`:
   any path under `infra/factory/` or equal to `Makefile` -> infra skip; else no path
   under `src/` and none equal to `pyproject.toml`/`uv.lock` -> no-runner skip.
   Decide is done before `stop`, so a skip never touches the conveyor.
5. **Stop.** `docker exec factory code-factory stop`. Output `already stopped` -> stopped
   by hand skip; the script never calls `start` then (operator intent wins). From here
   on, a `trap` on EXIT/INT/TERM runs `code-factory start` once if the script's own
   stop is still in effect, so a crash between stop and start does not leave the
   conveyor halted.
6. **Wait for quiet.** Poll `docker exec factory code-factory status --json` every
   `UPDATE_POLL_SECONDS` (default 30) until the output has no `"status": "running"`;
   deadline `UPDATE_QUIET_TIMEOUT_SECONDS` (default 3600). On timeout: `start`,
   not-quiet skip, exit 0, no build.
7. **Tag.** `docker tag code-factory/factory:dev code-factory/factory:previous`.
8. **Build.** `make factory.build REF=<new>`. Non-zero -> rollback.
9. **Up.** `make factory.up`. Non-zero -> rollback.
10. **Baseline.** Read `last_tick_at` from `status --json` (may be `null`).
11. **Start.** `docker exec factory code-factory start`.
12. **Health.** Poll `status --json` every `UPDATE_POLL_SECONDS` until it shows
    `"runner_sha": "<new>"` and a `last_tick_at` different from the baseline; deadline
    `UPDATE_HEALTH_TIMEOUT_SECONDS` (default 600). Success -> `done:` line, exit 0.
    Timeout -> rollback.

**Rollback** (failed build, failed up, or no healthy tick): `docker tag
code-factory/factory:previous code-factory/factory:dev`, `make factory.up`,
`docker exec factory code-factory start`, each with its own `rollback:` line, exit 1.
No health wait after a rollback. A failing rollback step is logged and the script
still exits 1.

Never: `git checkout`, `git reset`, `git pull`, `git merge`, `git stash`, writes to the
task store, or edits to tracked files. (`make factory.build` writes the git-ignored
`infra/factory/runner/code-factory.tar`, as today.)

### Supporting runner change

`code-factory status --json` gains two top-level keys: `"runner_sha"`
(`installed_runner_sha()`, `null` in a working-tree run) and `"last_tick_at"` (ISO
string from the store, or `null`). Existing keys unchanged. The health check reads
them with `grep`/`sed` on the `indent=2` output; no `jq`/`python` on the host.

### Tests: `tests/test_infra_update.py`

Run the real script via subprocess with a tmp dir first on `PATH` holding fake `docker`,
`git`, `make`, `code-factory` (use `tests/stubs.py` `write_script`). Each fake appends
`<name> <args>` to one call log; fake `docker exec factory ...` runs the rest of its
args; fake `git rev-parse --git-common-dir` points into the tmp dir. Poll and timeout
env vars set to small values. Required test names (parametrize allowed):

- `test_update_skips_build_when_image_is_current` — no `make factory.build`, no `stop`, exit 0.
- `test_update_skips_build_on_docs_only_diff` — no build, no stop, `skip: no runner change`.
- `test_update_skips_and_logs_on_infra_diff` — diff `src/x.py` + `infra/factory/Dockerfile`: no build, no stop, infra skip line.
- `test_update_starts_again_when_conveyor_never_quiet` — status always running: `stop`, then `start`, no tag/build/up, exit 0.
- `test_update_happy_path_runs_steps_in_order` — call log has `stop`, `tag ...:dev ...:previous`, `make factory.build REF=<new>`, `make factory.up`, `start` in that order; exit 0; `done:` line.
- `test_update_rolls_back_on_failed_build` — fake make fails `factory.build`: after it, `tag ...:previous ...:dev`, `make factory.up`, `start` in order; exit non-zero.
- `test_update_rolls_back_without_healthy_tick` — `last_tick_at` never changes: rollback calls in order, exit non-zero.
- `test_update_exits_at_once_while_lock_is_held` — test holds `flock` on the lock file: script exits 0 with the lock skip line and the call log has no `docker`, `make` or `fetch`.

Plus `test_update_does_not_start_when_stopped_by_hand` (stop prints `already stopped`:
no `start`, no build) and a status-json test
`test_status_json_carries_runner_sha_and_last_tick_at` in `tests/test_cli.py`.

## Part B: watchdog check `runner_stale`

- `CheckName.RUNNER_STALE = "runner_stale"`; config `watchdog.checks.runner_stale`
  (`threshold_minutes: PositiveInt = 120`, `action: alert`); add to `action_of`,
  `run_checks`.
- Snapshot field `runner_lag: RunnerLag | None` — running sha, oldest missing commit
  sha and its landed-at time, count of missing commits. `None` = not probed or fresh.
- Pure `runner_stale(snapshot) -> list[Finding]`: one finding when
  `now - oldest_landed_at > threshold`; key
  `runner_stale:<running_sha>:<oldest_missing_sha>` (one Telegram alert per stale
  episode: newer commits keep the key, a new running sha or a new oldest commit opens
  a new episode). Observed names the short running sha, the missing count and the age
  in whole minutes; source `git log origin/<base_ref>`.
- I/O in `watchdog.py` (via a `SourceControl` port method in `clients/git.py`, flags
  stay in the client): skip with an info log and no probe when `target.checkout` is
  unset or `installed_runner_sha()` is `None`. Else in `target.checkout`:
  `git fetch --no-write-fetch-head origin +refs/heads/<base_ref>:refs/code-factory/runner-stale`
  (private ref: no lock fight with tick's fetch of `origin/<base_ref>`), skip with an
  info log if the running sha is not a commit there (target is not the runner repo),
  then `git log --first-parent --reverse --format='%H %cI' <running>..refs/code-factory/runner-stale -- src pyproject.toml uv.lock`.
  Fetch or log failure (no network) -> `runner_lag=None`, warning log
  `runner freshness probe failed` with the reason, no finding, other checks still run.
- Running sha is injected (collaborator), so tests do not depend on the installed build.

Tests, required names:
- `tests/test_watchdog_checks.py`: `test_runner_stale_fresh_has_no_finding`,
  `test_runner_stale_under_threshold_has_no_finding`,
  `test_runner_stale_over_threshold_has_one_finding_per_episode` (same key across two
  snapshots with an extra newer commit; different key for a new running sha).
- `tests/test_watchdog.py`: `test_runner_stale_probe_without_network_logs_and_finds_nothing`.

## Part C: docs

`docs/guides/factory-container.md`, section `## Update the pinned runner` rewritten:
what the auto update does and when it skips (the table above in prose), install as a
systemd user timer (a `factory-update.service` + `factory-update.timer` example with
`OnUnitActiveSec=5min`, `systemctl --user enable --now factory-update.timer`) and as
cron (`*/5 * * * * cd <repo> && make factory.update >> ~/.local/state/factory-update.log 2>&1`),
how to read the log (`journalctl --user -u factory-update` / the cron log file, and
what each `skip:`/`rollback:`/`done:` line means), and roll back by hand
(`docker tag code-factory/factory:previous code-factory/factory:dev`, `make factory.up`,
`code-factory start`, or the old manual `factory.build REF=<old sha>` path). Keep the
stage-rename and smoke warnings. The guide states the 5-minute interval and that
overlapping runs log the lock skip. L28 D-02 line in the decision log gets
"superseded by L31"; L31 gets the implementation notes above.

## Non-goals

- No Telegram from the host script; no docker inside the container.
- No auto update when `infra/factory/` or `Makefile` change; no host checkout update.
- No backoff for an origin/main sha that already failed: the next timer run retries
  it (one build per 5-min run) and `runner_stale` tells the operator.
- No new dependency; no installed timer unit files in the repo (examples in the guide only).
- No test against a real docker daemon.
