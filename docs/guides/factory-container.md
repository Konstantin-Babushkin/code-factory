# Factory container: setup and linking

The `factory` container (L10) runs `t3 serve` with Claude Code, Codex and gsd.
Agents and worktrees live only inside it.

## Secrets (once)

Files under `infra/factory/secrets/` (gitignored, mode 600):

- `gh_token` — fine-grained GitHub token, only the target repos, Contents +
  Pull requests read/write.
- `claude_token` — output of `claude setup-token` (subscription OAuth token,
  valid ~1 year).

## Run

```
make factory.build REF=$(git rev-parse origin/main)   # the image does not build without REF
make factory.up        # refuses to start without both secrets
make factory.logs
```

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
working tree. Move the pin:

1. `docker compose -f infra/factory/compose.yaml exec factory code-factory stop`
2. Wait until `code-factory status` shows no running task.
3. `make factory.build REF=<sha>`
4. `make factory.up`
5. `code-factory start`

After an upgrade that renames stages (L28), rename the stage keys in
factory.yaml `stage_caps` and `stage_timeout_minutes`; `code-factory lifecycle
check` names any key it does not know. Tasks created before the upgrade keep
their pinned stage names (L21).

Roll back with the same steps and the old sha. Skipping the drain is safe
(reconcile, L24) but costs a retry attempt.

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
Each tick rewrites `<tasks_dir>/dashboard.html`; the page reloads itself every 30 s.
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
