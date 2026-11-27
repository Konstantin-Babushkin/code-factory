# TypeScript pinned to 6.0.3 because typescript-eslint rejects 7

Severity: nice
Effort: low
Status: active
Date: 2026-11-27
Source: T-0139 (cf-ports task 0, L59)
Related files:
- t3/package.json

## Context
`t3/package.json` pins `typescript` 6.0.3. 7.0.2 is the latest release, but `typescript-eslint` 8.74.0 declares the peer range `>=4.8.4 <6.1.0`, so `npm ci` fails with 7.

## Why it matters
Staying a major behind the compiler we type-check with; the native compiler is much faster on a larger `lib/`.

## Next step
Revisit when a typescript-eslint release lists TypeScript 7 as a peer: bump both pins together and rerun `make verify`.
