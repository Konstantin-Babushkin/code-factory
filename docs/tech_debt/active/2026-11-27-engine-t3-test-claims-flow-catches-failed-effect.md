# engine-t3.test.ts says a flow catches a failing effect, but a failing T3 effect is not caught by try/catch on the real runtime

Severity: nice
Effort: low
Status: active
Date: 2026-11-27
Source: T-0182 (probe of a refused `T3.pullRequests.act`, cf@8)
Related files:
- t3/tests/engine-t3.test.ts (`effectOf: a failing effect inside the flow can be caught by the flow`)
- t3/tests/fakes/t3-globals.ts (`gen`: throws a failed effect into the generator)
- t3/tests/fakes/engine.ts (`driveFlow`: the same)

## Context
The fake T3 globals and the fake engine throw a failed effect into the flow, so a `try`/`catch` around `yield*` catches it. The real T3 0.1.12 runtime does not: probed on a throwaway server, a try/catch around a refused `T3.pullRequests.act` leaves the step failed; only `Effect.match`/`exit`/`result`/`catch` catch it (docs/design/cf-ports.md). A test and a fake that say otherwise invite code that works in the fakes and fails live.

## Why it matters
Code written as try/catch around an effect passes every fake-engine scenario and fails on the real runtime. `engine.attempt` is the one sanctioned way to catch; nothing stops a new try/catch.

## Next step
Make the fakes' `gen`/`driveFlow` not throw a failed effect into the flow (a failed effect ends the flow unless it goes through `attempt`/`stepTry`), fix the test's title and claim, and fix the scenarios that relied on the throw. Check with a scenario that a try/catch around a refused merge fails the step.
