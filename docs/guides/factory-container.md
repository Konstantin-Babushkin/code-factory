# Factory container: setup and linking

The `factory` container (L10) runs `t3 serve` with Claude Code, Codex and gsd, and
nothing else: the pipeline is the cf T3 workflow (L51, L52), deployed by the
entrypoint. Agents and worktrees live only inside it. Running tasks:
`docs/guides/t3-workflows.md`.

## Secrets (once)

Files under `infra/factory/secrets/` (gitignored, mode 600):

- `gh_token` — fine-grained GitHub token, only the target repos, Contents +
  Pull requests read/write.
- `claude_token` — output of `claude setup-token` (subscription OAuth token,
  valid ~1 year).

## Run

```
make factory.build   # the cf workflow (Makefile + t3/) at HEAD of this checkout; REF=<commit> picks another
make factory.up        # refuses to start without both secrets
make factory.logs
```

At every start the entrypoint compares the image's commit time (`t3/REVISION_TIME` in
`/home/factory/code-factory`) with `~/.t3/workflows/DEPLOYED` (`<sha> <commit time>`, written by
`make t3.deploy`). It runs `make t3.deploy` from the image's copy before `exec t3 serve` only when
that marker is missing or unreadable or older (L56); a deploy from a newer `main` stays. The
decision is logged (`factory-entrypoint deploy: <verdict> ...`). Delete `DEPLOYED` to force the
image's commit. `~/.t3` is the `t3-home`
volume, so repo configs (`~/.t3/workflows/config/repos/*.json`) and the T3 DB are kept;
when it deploys, `cf.ts`, `lib/`, prompts and `bin/cf` are replaced by the image's version.
`~/.t3/workflows/bin` is on PATH, so `docker exec factory-radar cf ls` works.

Check a fresh container:

```
docker top factory-radar          # tini, t3 serve and its children; no factory-daemon or dashboard
docker exec factory-radar t3 workflow list
docker exec factory-radar cf ls
```

## Several projects (one container each)

Run a separate container per project with `infra/factory/instance.override.yml`
(L46); steps in `instances/example/README.md`. Every `make factory.*` target takes
`INSTANCE=<name>`, for example `make factory.up INSTANCE=<name>`. Without it they,
`make factory.update` included, drive this host's one instance, `DEFAULT_INSTANCE` in
the `Makefile` (`radar`, container `factory-radar`).

## Update the pinned image

The image carries the `git archive` of one commit (L28), never the working tree.
`make factory.update` (`infra/factory/update.sh`, L31, L52) moves the pin by itself; a
host timer runs it every 5 minutes. Each run:

1. Takes a lock in the repo's `.git` dir. A run that finds it held exits at once
   (`skip: another update is running`). This is normal while an earlier run waits
   for quiet.
2. Fetches `origin/main` and reads the revision label of the image the container
   `factory-<instance>` runs (`docker inspect`, not the `:dev` tag). It skips when the label is
   already `origin/main`, when the diff has nothing under `t3/`, when the diff touches
   `infra/factory/`, or when the `Makefile` diff changes anything beyond the `t3.*` targets
   (their recipe lines, `.PHONY` names and `##` help; `infra/factory/makefile_scope.awk`
   decides, and anything it cannot read counts as beyond). The `t3.*` targets run in the
   container from the image's own archive, so a new image carries them. Compose and the
   `factory.*` targets come from this host checkout, which the script changes only as step 3
   says: pull the checkout and update by hand (below) when it skips for those diffs.
3. Before any skip, fast-forwards the checkout's local `main` to `origin/main` (L66,
   `infra/factory/sync_root.sh`), only when it is on `main`, has no uncommitted tracked change,
   is not diverged, and the diff touches neither `infra/factory/` nor more than the `t3.*`
   Makefile targets. Otherwise it leaves the checkout alone and logs why
   (`factory-update root: skip: ...`).
4. Tags the image the container runs `code-factory/factory:previous` and runs
   `make factory.build REF=<origin/main sha>` while runs go on.
5. Pauses new agent turns (`cf pause`, reason `factory-update`, a backstop expiry of the
   two timeouts plus 5 minutes), then waits up to 60 minutes until no `cf` run is busy:
   `running` (a code step) or `waiting` on an agent turn. Runs waiting on a person, a PR or a
   sleep replay after the restart. A pause someone else set (operator, usage limit, budget) is
   left as is and never removed. On timeout it retags `:previous` as `:dev` and tries again on a
   later run. If the pause cannot be set or read, it skips the same way.
6. `make factory.up INSTANCE=<instance>`, then waits up to 10 minutes until the container
   runs the new revision and `t3 workflow list` and `cf status` answer. Then `cf unpause`,
   only if the pause is still the script's own (same reason and same expiry); every exit path (timeout, rollback, signal)
   does the same.

A failed build, a failed `up` or an unhealthy container rolls back: retag `:previous`
as `:dev`, `make factory.up`, exit non-zero. The script touches the working
tree only for the fast-forward of step 3, never a workflow run, and sends no Telegram (L27). `cf-watch` alerts when the image
stays behind `origin/main` on `t3`, `infra` or `Makefile` for over 2 h; read the log. One limit: a run that read "no pause" just before the pause was set can still start a turn in the gap
between its pause check and the agent start (a live run waits on the pause and `cf unpause` wakes it at once, L57).

### Install the timer (once)

systemd user timer, `~/.config/systemd/user/factory-update.service`:

```
[Unit]
Description=code-factory pinned image update (L31)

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

- `factory-update root: ...`: the root fast-forward of step 3: `fast-forwarded root main <old> -> <new>`, `root already current`, or `skip: <reason>`.
- `skip: ...`: nothing changed. Covers the image being current, no cf change,
  an `infra/factory/` diff (`rule infra/factory/`), a `Makefile` diff beyond the `t3.*`
  targets (`rule Makefile`), a cf run still busy after 60 minutes, another run holding
  the lock, or a sha that failed before.
- `done: image at <sha>, ...`: the new image is up and answers.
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
```

To pin any commit (also after an `infra/factory/` or non-`t3.*` `Makefile` change: pull the
host checkout first):

1. Wait until `docker exec factory-radar t3 workflow list` shows no `cf` run `running`
   or waiting on an `agent` step. To hold new turns meanwhile, `cf pause <minutes>`
   (then `cf unpause`).
2. `make factory.build REF=<sha>`
3. `make factory.up`

Disable the timer (`systemctl --user disable --now factory-update.timer`, or
comment the cron line) while you hold a pin by hand, or the next run moves it
back to `origin/main`.

A restart reloads `cf.ts` from the image. Live runs keep their workflow version only
if that version is still in `cf.ts` (AGENTS.md: bump `version`, keep the old body), so
never pin a commit whose `cf.ts` dropped a version that still has live runs.

Read the pin from the image label:

```
docker image inspect code-factory/factory:dev --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}'
```

## Host Docker access (L61)

An instance can get the host's Docker daemon, so a later task can start a product's Compose stack
from a cf worktree. **It is root on the host**: read the residuals in
`instances/example/README.md` ("Host Docker access (L61)") and `docs/architecture/decision_log.md`
(L61) first. Off by default; every instance without the switch runs as before.

On: prepare the host (`stat -c %g /var/run/docker.sock`; `sudo install -d -o 1000 -g 1000
/home/factory/.t3/worktrees /home/factory/cf-live`), put `INSTANCE_HOST_DOCKER=1` and
`INSTANCE_DOCKER_GID=<gid>` into the instance `.env`, then `make factory.down` and `make
factory.up`. The Makefile adds `infra/factory/host-docker.override.yml` for exactly that line; the
guard refuses any other value or a missing numeric gid. The start log shows `factory-entrypoint
host-docker: off | on | unreachable: <error>`. One socket-enabled instance per host for now.

**The image change is under `infra/factory/`, so `update.sh` skips it** (`rule infra/factory/`).
The operator pulls the host checkout, runs `make factory.build REF=<sha>`, and switches the
instance on by hand.

**Migration.** The override puts a host bind over `/home/factory/.t3/worktrees`, so the worktrees
stored in the instance's `t3-home` volume are hidden. An instance that already has data:

1. No live run: `docker exec factory-<name> cf ls` shows nothing running or waiting.
2. `make factory.down INSTANCE=<name>`.
3. Copy the volume's worktrees into the host directory, keeping ownership:
   `docker run --rm --user root --entrypoint cp -v <name>_t3-home:/from:ro -v
   /home/factory/.t3/worktrees:/to code-factory/factory:dev -a /from/worktrees/. /to/`
4. Edit `.env`, then `make factory.up INSTANCE=<name>`.

**Way back.** Again no live run and `down`. Copy the host directory into the volume:
`docker run --rm --user root --entrypoint cp -v /home/factory/.t3/worktrees:/from:ro -v
<name>_t3-home:/to code-factory/factory:dev -a /from/. /to/worktrees/`. Remove
`INSTANCE_HOST_DOCKER` and `INSTANCE_DOCKER_GID` from `.env`, then `up`. The Docker CLI left in the
image is inert without the socket.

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

## PR walkthrough pages (L80)

The entrypoint starts `factory-walkthroughs`, which serves only `/factory/repos/<repo>/.pr-walkthroughs/*.html` on
container port 8765, published on the host's `127.0.0.1:7765` (an instance: `INSTANCE_WALKTHROUGH_PORT`). From a laptop,
forward it over SSH (`LocalForward 8765 127.0.0.1:7765`) and open `http://localhost:8765/`, which lists every page;
a page is `/<repo>/<n>.html`. It has no auth: keep the host mapping on `127.0.0.1`. cf@10 and later build the page of every PR a person reviews and links it
in the review ask (L83); the container knows the host port as `CF_WALKTHROUGH_PORT` (set by `compose.yaml` and the instance override).

## Watch container threads in the host T3 UI

Settings → Environments → **Add environment**, paste the pairing URL from
`docker exec factory t3 pair --ttl 10m --label desktop-ui` with the container
IP replaced by `127.0.0.1:7331`. Container projects and task threads then show
in the sidebar (environment badge). This is separate from "Linked
environments" below, which only grants host agents access.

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
`codex-state` volume. A repo config names its agents by T3 `instanceId` and model;
a Codex agent in the cf workflow is not checked yet.
