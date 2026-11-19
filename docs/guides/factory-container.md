# Factory container: setup and linking

The `factory` container (L10) runs `t3 serve` with Claude Code, Codex and gsd.
Agents and worktrees live only inside it.

## Secrets (once)

Files under `infra/factory/secrets/` (gitignored, mode 600):

- `gh_token` — fine-grained GitHub token, only the target repos, Contents +
  Pull requests read/write. YOLO (L47) also needs the token to read check runs
  and commit statuses and to merge; the exact fine-grained permission names are
  unverified, so run the smoke test (`make smoke`, `tests/test_smoke_gh.py`)
  with the real token before enabling `yolo: true`.
- `claude_token` — output of `claude setup-token` (subscription OAuth token,
  valid ~1 year).

## Run

```
make factory.build   # runner = HEAD of this checkout; REF=<commit> picks another
make factory.up        # refuses to start without both secrets
make factory.logs
```

`factory-daemon` restarts `code-factory daemon` when it dies (30 s pause, at most 5
fast restarts in a row) and the watchdog sends one `daemon_restarted` alert per
restart. After `factory-daemon: ... giving up` in `make factory.logs`, nothing runs
tick or the watchdog: fix the cause and run `make factory.daemon` (L41).

## Several projects (one container each)

Run a separate container per project with `infra/factory/instance.override.yml`
(L46); steps in `instances/example/README.md`. Every `make factory.*` target takes
`INSTANCE=<name>`, for example `make factory.up INSTANCE=<name>`. Without it they,
`make factory.update` included, drive this host's one instance, `DEFAULT_INSTANCE` in
the `Makefile` (`radar`, container `factory-radar`).

## Personal customizations (all stores)

`customizations/templates/<name>.md` in the repo root (git-ignored) overrides a
shipped prompt for every store; a store's own `templates/` still wins (L14). The
dir is mounted read-only, so edit it on the host. A change applies to tasks created
after it: templates are pinned per task. Example, gate notes in short Russian:

```
mkdir -p customizations/templates
cat > customizations/templates/gate.md <<'EOF'
Сделано: <одна строка: что ты сделал>
Решения: <до 3 пунктов, по строке>
Риски: <до 2 пунктов или «нет»>
Файл: <путь к файлу>

Пиши по-русски, коротко и простыми словами. Без id, названий полей и жаргона. Не больше 6 строк.
EOF
```

A new bind mount needs a container recreate: `make factory.up` after `make factory.down`.

## Update the pinned runner

The runner in the image is the `git archive` of one commit (L28), never the
working tree. `make factory.update` (`infra/factory/update.sh`, L31) moves the pin
by itself; a host timer runs it every 5 minutes. Each run:

1. Takes a lock in the repo's `.git` dir. A run that finds it held exits at once
   (`skip: another update is running`). This is normal while an earlier run waits
   for quiet.
2. Fetches `origin/main` and reads the revision label of the image the container
   `factory-<instance>` runs (`docker inspect`, not the `:dev` tag). It skips when the label is
   already `origin/main`, when the diff has no runner path (`src/`,
   `pyproject.toml`, `uv.lock`), or when the diff touches `infra/factory/` or
   `Makefile`. Compose and the Makefile come from this host checkout, which the
   script never changes: pull the checkout and run the update by hand (below).
3. `code-factory drain` (L33: started tasks finish, nothing new starts). If the
   conveyor was already draining, the run skips and leaves it draining.
4. Waits up to 60 minutes until no task is `running`. On timeout it runs
   `code-factory undrain` and tries again on a later run.
5. Tags the image the container runs `code-factory/factory:previous`, then runs `make
   factory.build REF=<origin/main sha>`, `make factory.up INSTANCE=<instance>` and
   `code-factory undrain`.
6. Waits up to 10 minutes for a tick from the new image (`status --json` shows the
   new `runner_sha` and a new `last_tick_at`).

A failed build, a failed `up` or no healthy tick rolls back: retag `:previous` as
`:dev`, `make factory.up`, `code-factory undrain`, exit non-zero. The script never
touches the working tree or the task store and sends no Telegram (L27). If the pin
stays behind `origin/main` runner changes for over 2 hours, the container watchdog
check `runner_stale` sends one alert.

### Install the timer (once)

systemd user timer, `~/.config/systemd/user/factory-update.service`:

```
[Unit]
Description=code-factory pinned runner update (L31)

[Service]
Type=oneshot
ExecStart=/usr/bin/make -C /path/to/code-factory factory.update
```

`~/.config/systemd/user/factory-update.timer`:

```
[Unit]
Description=Run factory-update every 5 minutes

[Timer]
OnBootSec=5min
OnUnitActiveSec=5min

[Install]
WantedBy=timers.target
```

```
systemctl --user daemon-reload
systemctl --user enable --now factory-update.timer
loginctl enable-linger "$USER"   # keep user timers running while logged out
```

Or cron (`crontab -e`):

```
*/5 * * * * cd /path/to/code-factory && make factory.update >> ~/.local/state/factory-update.log 2>&1
```

### Read its log

`journalctl --user -u factory-update` (systemd) or
`~/.local/state/factory-update.log` (cron). Each step prints one line,
`<UTC time> factory-update <step>: <detail>`:

- `skip: ...`: nothing changed. Covers the image being current, no runner change,
  an infra or Makefile diff, a conveyor drained by hand, a conveyor not quiet
  within 60 minutes, another run holding the lock, or a sha that failed before.
- `done: runner at <sha>`: the new image is up and ticking.
- `rollback: ...`: the update failed and the old image runs again; the line says
  why. The run exits non-zero and records the sha in `.git/factory-update.failed`;
  later runs log `skip: <sha> failed before` until `origin/main` moves. To retry
  the same sha by hand: `rm "$(git rev-parse --git-common-dir)/factory-update.failed"`.
- `error: ...`: fetch failed, the container is missing or its image label is
  unreadable; nothing was changed.

### Roll back or update by hand

Back to the image before the last update:

```
docker tag code-factory/factory:previous code-factory/factory:dev
make factory.up
docker exec factory-radar code-factory undrain
```

To pin any commit (also after an `infra/factory/` or `Makefile` change: pull the
host checkout first):

1. `docker exec factory-radar code-factory drain`
2. Wait until `code-factory status` shows no running task.
3. `make factory.build REF=<sha>`
4. `make factory.up`
5. `code-factory undrain`

Disable the timer (`systemctl --user disable --now factory-update.timer`, or
comment the cron line) while you hold a pin by hand, or the next run moves it
back to `origin/main`.

After an upgrade that renames stages (L28), rename the stage keys in
factory.yaml `stage_caps` and `stage_timeout_minutes`; `code-factory lifecycle
check` names any key it does not know. Tasks created before the upgrade keep
their pinned stage names (L21).

Skipping the drain is safe (reconcile, L24) but costs a retry attempt.

Read the pin from the image label:

```
docker image inspect code-factory/factory:dev --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}'
```

Every journal line written by a tick carries `runner_sha`.

Warning: `make smoke` installs the working-tree build over the pinned runner in
the running container (`install_build`). Restore the pin afterwards with
`docker compose -f infra/factory/compose.yaml up -d --force-recreate factory`,
and never run the smoke during a dogfood run. See tech debt
`2026-11-11-smoke-replaces-pinned-runner`.

## Claude sessions survive recreation

`/home/factory/.claude/projects` holds the Claude session transcripts, and T3 resumes a
task thread from them. It is the `claude-projects` volume. Before it was one, every
`make factory.up` that recreated the container made T3 answer "No conversation found with
session ID" for each open task, and the task failed on every retry. Moving to this setup
the first time, copy the old transcripts in before recreating:

```
docker compose -f infra/factory/compose.yaml exec -T factory tar -C /home/factory/.claude/projects -cf - . > claude-projects.tar
make factory.up
docker compose -f infra/factory/compose.yaml exec -T factory tar -C /home/factory/.claude/projects -xf - < claude-projects.tar
```

## Watch container threads in the host T3 UI

Settings → Environments → **Add environment**, paste the pairing URL from
`docker exec factory t3 pair --ttl 10m --label desktop-ui` with the container
IP replaced by `127.0.0.1:7331`. Container projects and task threads then show
in the sidebar (environment badge). This is separate from "Linked
environments" below, which only grants host agents access.

## Task dashboard

Open `http://127.0.0.1:7332/` in a host browser or a T3 preview tab (L30). One row
per task: id, stage, status, time in stage, attempt, last error, thread title, PR.
Each tick rewrites `<tasks_dir>/dashboard.html`; an open page swaps in the new
table every 30 s. Done and cancelled tasks are hidden by default; the view lives in
the URL, so bookmark it (L40):

- `http://127.0.0.1:7332/`: ongoing tasks only.
- `?show=all`: every task. `&sort=<column index from 0>&desc=1`: the sort.

"STALE" next to the render time means no tick rendered the page for two tick
intervals: the daemon is stopped, stuck, or the server is unreachable. A "page code
updated, reload" line means a new runner changed the page; reload to get it.
A `503` means no tick has rendered it yet. The port is published on host localhost
only, the server answers `/` and nothing else, and its process gets no token.
Check it runs with `docker exec factory pgrep -af "code-factory dashboard"`; a
dead server comes back with the container (`make factory.up`).

## Link into the host T3 desktop (agent access)

Both sides need Settings → Labs → Linked environments. The container side is
set by the entrypoint; the host side by hand.

```
CODE=$(docker exec factory t3 pair --ttl 5m --label host-desktop | sed -n 's/^Token: *//p')
~/.t3/bin/t3 environment link http://127.0.0.1:7331 --pairing-code "$CODE" --access full-access
~/.t3/bin/t3 environment list
```

The link expires after 30 days — re-run the commands above. Revoke unused
pairing codes with `docker exec factory t3 auth pairing list` / `revoke <id>`.

## Codex (deferred)

`make factory.codex-login` — ChatGPT device auth, persisted in the
`codex-state` volume. See tech debt `2026-11-06-codex-verifier-deferred`.
