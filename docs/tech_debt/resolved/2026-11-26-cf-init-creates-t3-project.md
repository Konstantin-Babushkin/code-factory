# No cf command creates the T3 project for a new repo (v1 init, L17)

Severity: nice
Effort: low
<!-- Effort low = one focused change finishable in one run (a few files, existing patterns, no new decision, no operator action); high = anything else (a design choice or decision-log entry, several modules, infra or the container, an external account or an operator step). The filing agent sets both labels, never a human. -->
Status: resolved
Resolved in: ed77a63, T-0126 commit "feat(cf): cf init clones a new repo, adds the T3 project and writes its config (L17)" (`cf init <repo-url> [<name>]` in t3/bin/cf.py; `make t3.deploy` installs config.example)
Date: 2026-11-26
Source: v1 runner removal (L52); not ported to cf@2 (L51 "Not ported yet")
Related files (v1, at cacac3dac5adbba4f6778e0a14eb7d65443c8785; read with `git show cacac3dac5adbba4f6778e0a14eb7d65443c8785:<path>`):
- src/code_factory/operations.py:276 (`init`: clone, `ensure_project`, seed config)
- src/code_factory/clients/t3.py:371 (`ensure_project`)
- src/code_factory/init_defaults.py (seeded agents and prices, L50)

## Context
v1 `code-factory init <repo-url> <checkout>` cloned the repo, created the T3 project and seeded `factory.yaml`. With cf@2 the operator runs `t3 project add`, clones by hand and copies `config.example/repos/example.json`.

## Why it matters
Three manual steps per new repo; a missed `t3 project add` fails the first run.

## Next step
Add `cf init <repo-url>` to `t3/bin/cf.py`: clone under `/factory/repos`, `t3 project add`, write the repo config from the example.
