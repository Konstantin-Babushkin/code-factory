# `cf add` skips the repo-name check and crashes on an unreadable `--brief` file

Severity: must
Effort: low
Status: active
Date: 2026-11-27
Source: night debt audit 2026-11-27
Related files:
- t3/bin/cf/cli.py:37
- t3/bin/cf/cli.py:39
- t3/bin/cf/cli.py:46
- t3/bin/cf/cli.py:217
- t3/bin/cf/add.py:17
- tests/test_cfpkg_cli.py:270

## Context
`cmd_add` (cli.py:37) takes `argv[0]` as the repo with `need_args` only. `cmd_hold`, `cmd_unhold` and `cmd_init`
validate the name with `repos.is_valid_repo_name` (via `repo_arg`, cli.py:31). `cf add ../x T --brief -` builds
`config/repos/../x.json` (cli.py:39) and puts the raw name into the payload and the run key `cf/<repo>/<digest>/`
(add.py:57).

The brief file is read with a bare `Path(args.brief_source).read_text()` (cli.py:46). A missing or unreadable file
raises `FileNotFoundError`/`PermissionError`/`UnicodeDecodeError`. `main` catches only `CliError`, `ToolError` and
`ShapeError` (cli.py:217), so the operator gets a Python traceback, not a one-line error and exit 1. The tests
(tests/test_cfpkg_cli.py:270-320) cover an unknown config and an empty brief, but not these two branches.

## Why it matters
The CLI is the operator's only write path into the journal. A path-shaped repo name reads a config outside
`config/repos/` and starts a run under a key no other command (`hold`, `unhold`, the feeder) can address. A traceback
on a typo in a path is the "no silent/ugly failure at the boundary" rule broken.

## Next step
In `cmd_add`, use `repo_arg(argv, 2)` (or validate in `add.parse_add_args`), and turn an `OSError`/`UnicodeDecodeError`
from reading the brief into `CliError(f"cannot read brief {path}: {error}")`. Add two tests in
tests/test_cfpkg_cli.py: `cf add ../x T --brief -` exits 1 with usage and starts nothing; `--brief <missing file>`
exits 1 with the one-line error and starts nothing. `make verify` (incl. `py.mutation`) stays green.
