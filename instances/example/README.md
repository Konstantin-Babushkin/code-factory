# One factory instance per project

Each instance is its own container (`factory-<name>`) with its own volumes,
network, secrets and host ports, started from the same repo and image (L46).
Nothing here names a project.

## Set up

From the repo root:

1. `cp -r instances/example instances/<name>` and `cd instances/<name>`.
2. Drop the `.example` suffix: `mv .env.example .env`,
   `mv project.env.example project.env`. Delete this README from the copy if you
   like.
3. Fill in `.env`:
   - `INSTANCE_NAME` is the folder name `<name>`. It is also the compose project
     name and the container suffix.
   - `INSTANCE_T3_PORT`: the T3 host port on `127.0.0.1`, one no other instance
     uses (the default setup keeps 7331).
   - `INSTANCE_WALKTHROUGH_PORT`: the host port on `127.0.0.1` for PR walkthrough
     pages (L80), one no other instance uses (the default setup keeps 7765). An
     older `.env` without it fails `make factory.up` until you add the line.
   - `FACTORY_GH_TOKEN`, `FACTORY_CLAUDE_TOKEN`: this project's tokens.
   - `TELEGRAM_BOT_TOKEN`: may stay empty (alerts off).
4. Fill in `project.env` with the project's own credentials. It is mounted
   read-only at `/run/project.env` in this container only. The project reads it
   through its own flag, for example `--env-file /run/project.env`.
5. Build the image once if it is not there yet (`make factory.build`
   from the repo root). Instances share the image `code-factory/factory:dev`.
6. Start it, from the repo root:

```
make factory.up INSTANCE=<name>
```

7. Inside the container, tell cf@2 about each repo: copy
   `t3/workflows/config.example/repos/example.json` to
   `~/.t3/workflows/config/repos/<repo>.json` and fill it in (guide:
   `docs/guides/t3-workflows.md`). The configs live on the `t3-home` volume, so a rebuild keeps them.

Every `factory.*` target takes `INSTANCE=<name>` (command line only): `factory.up`,
`factory.down` (keeps the volumes), `factory.logs`, `factory.shell`, `factory.pair`,
`factory.codex-login`. Editing `.env` or `project.env`, or building a
new image, needs a recreate (`up -d` alone does not remount secrets, L27): run
`make factory.down INSTANCE=<name>` then `make factory.up INSTANCE=<name>`. Without `INSTANCE=`, the targets drive
`DEFAULT_INSTANCE` from the `Makefile` (`radar`). `INSTANCE=` is refused if empty, not lowercase
alnum/`_`/`-`, if `instances/<name>/.env` is missing, or if its `INSTANCE_NAME` differs.

What `make` runs, from `instances/<name>/`:

```
docker compose -p <name> --env-file .env -f ../../infra/factory/compose.yaml -f ../../infra/factory/instance.override.yml up -d
```

With `INSTANCE_HOST_DOCKER=1` in `.env`, `make` adds a third file,
`-f ../../infra/factory/host-docker.override.yml` (see "Host Docker access (L61)" below).

## Secrets

- `.env` and `project.env` are git-ignored (`instances/.gitignore`) and left out
  of the image build context (`.dockerignore`). Keep them mode 600.
- Compose reads the three `secrets: environment:` values from `--env-file`; no
  shell export is needed.
- Compose lets a variable **exported in your shell** win over `.env`. A stray
  `FACTORY_GH_TOKEN` from another project would silently go into this instance.
  `make ... INSTANCE=<name>` unsets them for the call. For a hand-typed `docker compose`,
  run in a clean shell or unset them:

```
env -u FACTORY_GH_TOKEN -u FACTORY_CLAUDE_TOKEN -u TELEGRAM_BOT_TOKEN \
  docker compose -p <name> --env-file .env -f ../../infra/factory/compose.yaml -f ../../infra/factory/instance.override.yml up -d
```

- Volumes (`<name>_factory-data`, `_t3-home`, `_claude-projects`, `_codex-state`)
  and the network belong to the project name, so no instance sees another's
  workflow runs, sessions or secrets.
- `make factory.update` (and its host timer) updates `DEFAULT_INSTANCE` only.

## Host Docker access (L61)

Off by default. One line in `.env` gives this instance the host's Docker daemon, so a later
task can start a product's Compose stack from a cf worktree.

**What it grants: root on the host.** Whoever controls the agent controls the machine. Plainly:

- The realistic risk is prompt injection (a page opened in chromium, a dependency README, issue
  text), not a "malicious agent". On a `yolo: true` repo no person stands between the injected
  text and the host.
- The daemon is shared. An agent can destroy unrelated containers and volumes (`system prune`,
  `down -v`), and can reach every other container on it, other factory instances and their secrets
  included. "Never delete what cf does not own" is cf's own code and prompt text, nothing more.
- The agent can read the project env file, cf's own GitHub, Claude and Telegram tokens, and any
  product container's environment. A `project.env` with production or paid credentials makes every
  runtime check a production or paid call. Use dev credentials.
- Use a dedicated machine, a VPS or a VM. A daily laptop does not qualify.

Prepare the host once (the paths are fixed and are the same inside the container):

```
stat -c %g /var/run/docker.sock                          # the socket's group id
sudo install -d -o 1000 -g 1000 /home/factory/.t3/worktrees /home/factory/cf-live
```

Switch on, in `instances/<name>/.env` (the lines are in `.env.example`, commented out):

```
INSTANCE_HOST_DOCKER=1
INSTANCE_DOCKER_GID=<the number from stat>
```

then `make factory.down INSTANCE=<name>` and `make factory.up INSTANCE=<name>`. Only the exact line
`INSTANCE_HOST_DOCKER=1` counts. Any other value except an empty one is refused by the guard, and
`1` without a numeric `INSTANCE_DOCKER_GID` is refused too. A missing host directory or socket
fails `up` (nothing is created root-owned). The entrypoint logs `factory-entrypoint host-docker:
off | on | unreachable: <error>` at every start; `docker logs factory-<name>` shows it.

Switch off: delete the two lines (or set `INSTANCE_HOST_DOCKER=`), then `down` and `up`. The Docker
CLI in the image does nothing without the socket.

An instance that already has data needs a migration first: the guide
`docs/guides/factory-container.md` ("Host Docker access") has the steps.

Only **one** socket-enabled instance per host is supported for now: both would bind the same
host paths. A second one would share worktrees with the first.

Not proven yet: the image build, the socket, the group and the nested binds. The operator's live
test on a separate `spike` instance comes first; keep every real repo's runtime off until then.
