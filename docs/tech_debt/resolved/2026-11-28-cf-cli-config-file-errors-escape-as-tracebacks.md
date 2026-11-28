# `cf add` and `cf init` crash with a traceback on an unreadable or unwritable config file

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: f62b947061a7ef74f6d0b48654f39d0a8241aa90 (fix(cf): cf add and cf init report unreadable or unwritable config files as one line)
Date: 2026-11-28
Source: night debt audit 2 (2026-11-28)
Related files:
- t3/bin/cf/cli.py:49
- t3/bin/cf/cli.py:193
- t3/bin/cf/cli.py:195
- t3/bin/cf/cli.py:196
- t3/bin/cf/cli.py:224
- t3/bin/cf/cli.py:37

## Context
`main` (cli.py:224) turns only `CliError`, `ToolError` and `ShapeError` into a one-line error and exit 1. The file I/O of
`cmd_add` and `cmd_init` raises none of them: `cfg_path.read_text()` (cli.py:49), `example.read_text()` (cli.py:193),
`cfg_path.parent.mkdir(...)` and `cfg_path.write_text(...)` (cli.py:195-196) let `OSError` / `UnicodeDecodeError`
escape as a Python traceback. #135 fixed the same gap for the brief file only (`read_brief_file`, cli.py:37).

## Why it matters
An operator-facing CLI that prints a stack trace for a permission error or a non-UTF-8 config, while every sibling
error path prints one line. No test covers these branches.

## Next step
Add one helper next to `read_brief_file` (read text, raise `CliError("cannot read <what> <path>: <error>")`) and a
write helper for `cf init`, use them at the four call sites, and add pytest cases in tests/test_cfpkg_cli.py for an
unreadable repo config, an unreadable example and an unwritable config dir. Gate: `make verify`.
