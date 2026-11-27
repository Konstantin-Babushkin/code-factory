# npm audit reports moderate advisories in t3 dev tooling

Severity: nice
Effort: low
Status: active
Date: 2026-11-27
Source: T-0139 (cf-ports task 0, L59)
Related files:
- t3/package.json

## Context
`npm audit` in `t3/` lists moderate advisories in transitive dev dependencies (`glob`, `minimatch` via Stryker and dependency-cruiser; `qs`, fixable with an override). None is deployed or sees untrusted input: they run only in `make verify`.

## Why it matters
Noise in every audit, and a real exposure if the tooling ever ran on untrusted input.

## Next step
Revisit when Stryker or dependency-cruiser ships a release that moves off the affected ranges, or add an npm `overrides` entry for `qs`.
