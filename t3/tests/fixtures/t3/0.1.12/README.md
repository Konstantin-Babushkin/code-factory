# T3 0.1.12 fixtures for the t3cli and t3log ports

Recorded on the factory's T3 0.1.12 on 2026-11-27; `make contract.record` re-records the real ones. The directory name must equal `T3_VERSION` in
`infra/factory/Dockerfile` (`t3/tests/repo/fixture-versions.test.ts`); a bump re-records these.

| file | origin |
|---|---|
| `workflow-questions.json` | real: `t3 workflow questions --json` with no open question |
| `workflow-list.json`, `workflow-show.json`, `workflow-show-missing.{stdout,stderr,exit}` | real: `t3 workflow list --json` (the newest three completed runs), `t3 workflow show <first of them> --json`, and `t3 workflow show no-such-run --json` (exit 1, the sentence is on stderr). Recorded by `make contract.record` |
| `thread-start.json`, `thread-show.json`, `thread-show-missing.{stdout,stderr,exit}` | real: `t3 thread start --json`, `t3 thread show <id> --json --messages 1` of a throwaway thread (the L64 spike, 2026-11-28; `completed`, `full-access`) and `t3 thread show no-such-thread --json` (exit 1, the sentence is on stderr). Recorded by hand, not by `make contract.record` |
| `thread-show-turns.json`, `thread-send.json` | real, 2026-11-29 (T-0226), on a throwaway haiku thread in the live server: `t3 thread show <id> --json --messages 100` after four turns (every message, user and assistant, has `role`, `runId` and `text`; a user message and its reply share the `runId`) and `t3 thread send <id> --json "[telegram] ..."` to an idle thread (prints the `runId` it started and `"delivery":"started"`; a send to a busy thread was not observed, so cf-tg does not rely on this run id). Recorded by hand |
| `pull-request-read-{merged,conflicting,failing-checks}.json` | real: what `T3.pullRequests.read` returned for code-factory#108, cli/cli#13982 (CONFLICTING, four reviews on GitHub) and cli/cli#14927 (draft, failing check), via the probe below on a throwaway T3 server (`t3 serve --base-dir <tmp> --port 7399`, `workflowsEnabled` true, `t3 project add` of the checkout, never the live instance). Trimmed: capabilities, body, people and the check list cut |
| `server-registered.ndjson` | real: one `Workflows registered` line copied unchanged from `~/.t3/userdata/logs/server.trace.ndjson*` |
| `workflow-questions-open.json` | **synthetic**: no question was open when recording; built to the entry shape the cf-watch tests have always used (`runId`, `name`, `request.{title,choices,links,data}`) |
| `server-load-failure.ndjson` | **synthetic**: no `A workflow definitions file was not loaded` line exists in the logs, and a broken file is never written to the live `~/.t3/workflows` to get one; built to the shape documented in `lib/ports/t3log.ts` |

Replace a synthetic file with a real recording when one is captured (an open question; a load failure in an old log).

## The `T3.pullRequests.read` probe

Run on a second T3 server with its own base dir, so no file was written to the live `~/.t3/workflows`:

```ts
const { workflow, step, pullRequests } = T3;
workflow("probe", { version: 1, payload: Schema.Struct({ project: Schema.String, url: Schema.String }) },
  Effect.fn(function* (p) {
    return yield* step("read", { returns: Schema.Unknown }, pullRequests.read({ project: p.project, url: p.url }));
  }));
```

`t3 workflow start probe --base-dir <tmp> --key <k> --input '{"project":"<checkout>","url":"<pr url>"}'`; the run's `result` is the read.
