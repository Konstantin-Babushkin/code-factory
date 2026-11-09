# t3 fixtures

Outputs of the `t3` CLI (v0.1.7). Ids are replaced with fixed placeholders and
message text is trimmed to one line. A `derived` file was edited by hand or
built from the t3 source, never produced by a real run: replace it with a
recorded one when the command can be run (see docs/tech_debt/active).

| File | Status | Producing command |
|------|--------|-------------------|
| thread_list.json | recorded 2026-11-09 | `docker exec factory t3 thread list --project=/factory/repos/spike --json` |
| thread_show_idle.json | recorded 2026-11-09 | `docker exec factory t3 thread show <listed threadId> --json --messages=1` |
| thread_show_busy.json | derived | thread_show_idle.json with status `running` and a non-null `activeRunId` |
| thread_show_waiting.json | derived | thread_show_idle.json with status `waiting` and `pendingRequestCount` 1 |
| thread_show_failed.json | derived | thread_show_idle.json with status `failed` |
| thread_show_preparing.json | derived | thread_show_idle.json with status `preparing` and null `branch` and `worktreePath` |
| err_thread_gone.txt | recorded 2026-11-09 | `docker exec factory t3 thread show nope --json` (stderr, exit 1) |
| err_server_down.txt | recorded 2026-11-06 | stderr text when no T3 server runs for the data dir (exit 1) |
| thread_start.json | derived | built from the t3 0.1.7 source: `t3 thread start <checkout> - --title=T --json` |
| thread_send.json | derived | built from the t3 0.1.7 source: `t3 thread send <id> - --json` |
| (project add twice) | recorded 2026-11-09 | `docker exec factory t3 project add <path>` run twice: exit 1, `ProjectAlreadyExistsError` on **stdout**, empty stderr |
| err_send_not_found.txt | recorded 2026-11-09 | `echo hi \| docker exec -i factory t3 thread send nope - --json` (stderr, exit 1) |
| err_project_missing.txt | recorded 2026-11-09 | `docker exec factory t3 thread list --project=/nonexistent --json` (stderr, exit 1) |
