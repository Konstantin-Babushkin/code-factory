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
make factory.build
make factory.up        # refuses to start without both secrets
make factory.logs
```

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
`codex-state` volume. See tech debt `2026-11-06-codex-verifier-deferred`.
