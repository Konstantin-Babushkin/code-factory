# Docker fixtures for the product runtime port

Directory `<cli>-compose-<compose>/` names the Docker CLI and Compose plugin of `infra/factory/Dockerfile`
(`DOCKER_CLI_VERSION`, `DOCKER_COMPOSE_VERSION`; `t3/tests/repo/fixture-versions.test.ts` pins it). The inputs of the
recordings are the Compose setups in `t3/tests/fixtures/docker-setups/`.

**This container has no Docker daemon.** Only what needs none is real. Everything else is written by hand from Docker's
documentation and is an `ASSUMPTION` until `make contract.record` runs on a Docker host and a person re-records it
(tech debt `docs/tech_debt/active/2026-11-27-docker-fixtures-are-hand-written.md`). The adapter's parsers ignore unknown
fields and return a typed error that names a missing one, so a wrong shape fails loudly instead of wrongly.

| file | origin |
|---|---|
| `config-<setup>.json` | **real**: `docker compose -p cfrecorded -f compose.yaml --project-directory <setup dir> config --format json` of the pinned CLI 29.10.1 and Compose 5.8.1, run with no daemon (`make contract.record RECORD=docker`). The setup directory is rewritten to `/recorded/<setup>`; the replay (`t3/tests/fakes/docker.ts`) puts back the project name and directory it is asked for, as Compose would |
| `config-broken.{stdout,stderr,exit}` | **real**: the same command on a setup that is not YAML (exit 1) |
| `version-no-daemon.{stderr,exit}` | **real**: `docker version --format {{.Server.Version}}` with `DOCKER_HOST` at a socket that is not there (exit 1, empty stdout) |
| `compose-ls-item.json` | **ASSUMPTION**: one element of `docker compose ls --all --format json` (a list of `{Name, Status, ConfigFiles}`), as the Compose docs show it |
| `network-ls-item.json` | **ASSUMPTION**: one line of `docker network ls --filter label=com.docker.compose.project=<p> --format json` (Docker prints one JSON object per line; the fields are those of `docker network ls`) |
| `up-ok.stderr`, `up-unhealthy.stderr` | **ASSUMPTION**: the plain progress of `docker compose up -d --build --wait` (`COMPOSE_PROGRESS=plain`) and its last line when a service is unhealthy |
| `network-connect-exists.stderr`, `network-disconnect-not-connected.stderr`, `network-not-found.stderr` | **ASSUMPTION**: the daemon's error text (exit 1) for `network connect` on a container that is already connected, `network disconnect` on one that is not, and a network that is gone. The adapter treats the first two as success by matching these sentences |
| `down-network-in-use.stderr` | **ASSUMPTION**: `docker compose down` (exit 1) when a container outside the stack is still attached to its network |

## Every ASSUMPTION about Docker's behaviour

- `docker version --format '{{.Server.Version}}'` exits non-zero when the daemon does not answer and zero when it does (the first half is real, recorded here).
- `up -d --build --wait` exits 0 only when every service is running (and healthy, when it has a healthcheck) and exits non-zero otherwise. **Not known:** what it does with a service that exits 0 (a one-shot job): Compose may report it as failed. The adapter does not special-case it: exit 0 is `started`, anything else is `failed`.
- A `--wait` that outlives cf's own timeout is killed with its process group; the stack is left running and `stop` removes it.
- `network connect` of a container that is already connected fails with `endpoint with name ... already exists in network ...`; `network disconnect` of one that is not connected fails with `... is not connected to network ...`; both are matched by text and turned into success (a Docker wording change fails the live scene, not the pipeline silently).
- A container started without `hostname:` has its short id as hostname, so the content of `/etc/hostname` names it for `docker network connect`. A cf container with a `hostname:` or without a bind-mounted `/etc/hostname` breaks `connect`.
- `docker compose -p <p> down --volumes --remove-orphans` needs no Compose file: it finds the stack by its `com.docker.compose.project` label; on a project that is gone it exits 0.
- `docker compose ls --all --format json` lists stopped projects too and prints `[]` when there are none.
- `docker network ls --filter label=com.docker.compose.project=<p>` lists exactly the networks Compose created for the project; an external network is not labelled with it.
- `docker compose logs --no-color --tail N [service]` prints the services' log lines on stdout, prefixed with the container name.
