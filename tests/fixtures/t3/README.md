# t3 fixtures

Outputs of the `t3` CLI (v0.1.7). Ids are replaced with fixed placeholders and
message text is trimmed to one line. A `derived` file was edited by hand or
built from the t3 source, never produced by a real run: replace it with a
recorded one when the command can be run (see docs/tech_debt/active).

| File | Status | Producing command |
|------|--------|-------------------|
| thread_list.json | recorded 2026-11-09 | `docker exec factory t3 thread list --project=/factory/repos/spike --json` |
| thread_show_idle.json | recorded 2026-11-09 | `docker exec factory t3 thread show <listed threadId> --json --messages=1` |
