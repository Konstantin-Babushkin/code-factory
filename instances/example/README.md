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
