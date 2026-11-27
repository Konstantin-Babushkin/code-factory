# ports/engine-t3.ts: what the real T3 runtime does with the effects is checked by no test

Severity: nice
Effort: high
Status: resolved
Resolved in: b6640b1203e617481315a3309e42bfd74758f68e (the engine scene; 1e4883ea6669878a66a24f7aa2c4e71643a7830e makes it skip on a host that cannot run a second server; this move is the next commit)
Date: 2026-11-27
Source: T-0161 (resolved 2026-11-27-repo-ops-untested-and-unmutated)
Related files:
- t3/workflows/lib/ports/engine-t3.ts
- t3/tests/engine-t3.test.ts
- t3/tests/fakes/t3-globals.ts
- t3/tests/live/scenes.ts

## Context
`engine-t3.test.ts` checks every mapping of the adapter (arguments to T3, Option to null, step outcomes, runs) against a typed fake of `T3`, `Effect`, `Option` and `Schema`, and Stryker kills all its mutants. The fake cannot show that the real `Effect.gen` drives the adapter's generators the way the fake does (the `as unknown as` casts of `effectOf` and `agentTry`), or that T3 accepts the argument shapes (`returns`, `{ channel }, null`, `until: "checks"`). `tsc` against `types/t3.d.ts` checks the shapes only as far as that hand-written file is right. `make contract.live` cannot reach the adapter: the T3 globals exist only inside a workflow run (`tests/live/scenes.ts` uses `bareEngine`). The only live check is the post-merge one, where a real run loads `cf.ts`.

## Why it matters
A T3 bump that changes the runtime but not what `types/t3.d.ts` says shows up in a live run, not in `make verify`.

## Next step
A live scene that starts a throwaway workflow through `t3 workflow` using `createT3Engine` (one step, one store entry, one wait with a timeout), run by `make contract.live`; needs a T3 server on the host and a decision on where the throwaway workflow file lives.

Update (T-0173): the `engine` scene of `make contract.live` runs the adapter in a probe workflow on a throwaway second T3 server (`t3/tests/live/engine-scene.ts`). The throwaway workflow file lives in `t3/tests/live/engine-probe.ts`, copied into that server's own `workflows/`, never into the live one. `T3.pullRequests.act` and `wait` are not reached by it: see 2026-11-27-engine-t3-pull-requests-act-wait-unprobed.md.
