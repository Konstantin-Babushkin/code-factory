# T3 0.1.12 fixtures for the t3cli and t3log ports

Recorded on the factory's T3 0.1.12 on 2026-11-27; `make contract.record` re-records the real ones. The directory name must equal `T3_VERSION` in
`infra/factory/Dockerfile` (`t3/tests/repo/fixture-versions.test.ts`); a bump re-records these.

| file | origin |
|---|---|
| `workflow-questions.json` | real: `t3 workflow questions --json` with no open question |
| `workflow-list.json`, `workflow-show.json`, `workflow-show-missing.{stdout,stderr,exit}` | real: `t3 workflow list --json` (the newest three completed runs), `t3 workflow show <first of them> --json`, and `t3 workflow show no-such-run --json` (exit 1, the sentence is on stderr). Recorded by `make contract.record` |
| `server-registered.ndjson` | real: one `Workflows registered` line copied unchanged from `~/.t3/userdata/logs/server.trace.ndjson*` |
| `workflow-questions-open.json` | **synthetic**: no question was open when recording; built to the entry shape the cf-watch tests have always used (`runId`, `name`, `request.{title,choices,links,data}`) |
| `server-load-failure.ndjson` | **synthetic**: no `A workflow definitions file was not loaded` line exists in the logs, and a broken file is never written to the live `~/.t3/workflows` to get one; built to the shape documented in `lib/ports/t3log.ts` |

Replace a synthetic file with a real recording when one is captured (an open question; a load failure in an old log).
