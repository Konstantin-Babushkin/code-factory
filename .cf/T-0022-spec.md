# T-0022 spec: `make factory.daemon` keeps daemon logs; `init` warns on empty prices

Backlog item: docs/tech_debt/active/2026-11-11-factory-image-lacks-code-factory-and-daemon-logs.md
(main 03d0f5e). Rebase the branch onto main before starting; main has moved.

## Goal

1. `make factory.daemon` sends the daemon's stdout and stderr to the container's
   PID 1 stdout/stderr (`/proc/1/fd/1`, `/proc/1/fd/2`), so a daemon started by hand
   shows up in `docker logs factory` like the one the entrypoint starts.
   Recipe shape (exact quoting is the implementer's choice):
   `$(FACTORY_COMPOSE) exec -d factory sh -c 'exec factory-daemon >/proc/1/fd/1 2>/proc/1/fd/2'`
   Both run as user `factory` (Dockerfile `USER factory`), same as PID 1 (tini), so the
   fds are writable.
2. `code-factory init` still writes `factory.yaml` and exits 0, and prints one warning line
   to stderr, because the written config always has `prices: {}` and every tick will then
   refuse with "no price in factory.yaml prices for model(s)". Exact line:
   `code-factory: warning: factory.yaml has no prices; tick refuses until prices are set for every model the agents use`
   Also log it (`logger.warning`, event `init wrote no prices`).
   Why warn, not fail: `init` has no way to take prices, and failing would leave no way to
   create a store. The warning is printed when the written config has empty `prices`
   (decide on `config.prices`, not unconditionally), so a future default-prices change
   turns it off by itself.
3. Docs: in `docs/HOW_TO_DEVELOP.md` setup steps, say that after `init` the operator
   must add a `prices:` block to `factory.yaml` (one entry per model, fields
   `input`, `output`, `cache_write`, `cache_read`) before the daemon's ticks will run.
4. Debt: the image part was fixed by L28 and this change fixes the rest, so flip the
   backlog item to `Status: resolved` with the fix commit sha, `git mv` it into
   `docs/tech_debt/resolved/`, and move its row in `docs/tech_debt/INDEX.md`, in the
   same commit as the fix.

Tests: a CLI test that `init` prints the warning on stderr, `created <path>` on stdout,
exits 0 and writes a loadable config (extend tests/test_cli.py).

## Non-goals

- Shipping default prices in `init`, or a `--prices` flag.
- Alerting on a tick refused for missing prices (watchdog changes).
- Changing `start-daemon.sh`, the entrypoint, or the image (L28 already installs code-factory).
- Rewording the stale "образ пока не содержит code-factory" line in HOW_TO_DEVELOP.md
  beyond what goal 3 touches (allowed if trivially adjacent, not required).

## Acceptance checks

Run from the repo root.

1. `make -n factory.daemon | grep -F 'exec -d factory' | grep -F 'factory-daemon' | grep -E '(^|[^2])>[[:space:]]*/proc/1/fd/1' | grep -cE '2>[[:space:]]*/proc/1/fd/2'`
   -> expected: 1

2. `d=$(mktemp -d); uv run -q python -c "import sys; sys.path.insert(0,'tests'); from fakes import FakeAgentIDE; from code_factory import cli; sys.exit(cli.main(['--tasks-dir', sys.argv[1], 'init', '--target', 'git@github.com:o/r.git', '--checkout', '/factory/repos/r'], ide=FakeAgentIDE()))" "$d" >"$d/out" 2>"$d/err"; echo "exit=$?"; cat "$d/out"; grep -qF 'code-factory: warning: factory.yaml has no prices; tick refuses until prices are set for every model the agents use' "$d/err" && echo found || echo missing`
   -> expected: three lines: `exit=0`, `created <that temp dir>/factory.yaml`, `found`

3. `f=docs/tech_debt/resolved/2026-11-11-factory-image-lacks-code-factory-and-daemon-logs.md; test -f $f && ! test -e docs/tech_debt/active/2026-11-11-factory-image-lacks-code-factory-and-daemon-logs.md && grep -c '^Status: resolved' $f || echo notyet`
   -> expected: 1

4. `f=docs/tech_debt/resolved/2026-11-11-factory-image-lacks-code-factory-and-daemon-logs.md; test -f $f && ! test -e docs/tech_debt/active/2026-11-11-factory-image-lacks-code-factory-and-daemon-logs.md && test ! -e docs/tech_debt/INDEX.md && echo ok` -> expected: ok (L35: no index file exists).
   -> expected: first line 1 or more, second line 0

5. `grep -c 'prices:' docs/HOW_TO_DEVELOP.md; grep -c 'cache_read' docs/HOW_TO_DEVELOP.md`
   -> expected: both numbers 1 or more (the setup steps tell the operator to add a prices: block with input/output/cache_write/cache_read after init)

6. `make verify; echo "verify_exit=$?"`
   -> expected: last line `verify_exit=0`

## Open questions

None. ASSUMPTION: warning text and "warn, not fail" are chosen here; reviewer can veto.
