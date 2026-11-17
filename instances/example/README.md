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
   - `INSTANCE_T3_PORT`, `INSTANCE_DASHBOARD_PORT`: host ports on `127.0.0.1`, a
     pair no other instance uses (the default setup keeps 7331/7332).
   - `CODE_FACTORY_TASKS_DIR`: the store path inside the instance's own volume.
   - `FACTORY_GH_TOKEN`, `FACTORY_CLAUDE_TOKEN`: this project's tokens.
   - `TELEGRAM_BOT_TOKEN`: may stay empty (alerts off).
4. Fill in `project.env` with the project's own credentials. It is mounted
   read-only at `/run/project.env` in this container only. The project reads it
   through its own flag, for example `--env-file /run/project.env`.
5. Build the image once if it is not there yet (`make factory.build REF=<commit>`
   from the repo root). Instances share the image `code-factory/factory:dev`.
6. Start it, from the repo root:

```
make factory.up INSTANCE=<name>
```

Every `factory.*` target takes `INSTANCE=<name>` (command line only): `factory.up`,
`factory.down` (keeps the volumes), `factory.logs`, `factory.shell`, `factory.pair`,
`factory.codex-login`, `factory.daemon`. Editing `.env` or `project.env`, or building a
new image, needs a recreate (`up -d` alone does not remount secrets, L27): run
`make factory.down INSTANCE=<name>` then `make factory.up INSTANCE=<name>`. Without `INSTANCE=`, the targets drive the default
container `factory` as before. `INSTANCE=` is refused if empty, not lowercase
alnum/`_`/`-`, if `instances/<name>/.env` is missing, or if its `INSTANCE_NAME` differs.

What `make` runs, from `instances/<name>/`:

```
docker compose -p <name> --env-file .env -f ../../infra/factory/compose.yaml -f ../../infra/factory/instance.override.yml up -d
```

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
env -u FACTORY_GH_TOKEN -u FACTORY_CLAUDE_TOKEN -u TELEGRAM_BOT_TOKEN -u CODE_FACTORY_TASKS_DIR \
  docker compose -p <name> --env-file .env -f ../../infra/factory/compose.yaml -f ../../infra/factory/instance.override.yml up -d
```

- Volumes (`<name>_factory-data`, `_t3-home`, `_claude-projects`, `_codex-state`)
  and the network belong to the project name, so no instance sees another's
  store, sessions or secrets. The read-only `customizations/` mount is shared by
  design (L14); it holds no secrets.
- `infra/factory/update.sh` drives the default container `factory` only.
