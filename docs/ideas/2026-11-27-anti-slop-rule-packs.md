# Off-the-shelf anti-slop lint rules in `make verify`

Date: 2026-11-27
Source: Dex Horthy "12 rules for a software factory" (SlopCodeBench rules, Factory ESLint plugin,
Cloudflare anti-slop rules)
Related files:
- t3/eslint.config.js
- pyproject.toml (ruff config)
- Makefile (`verify`, `t3.lint`)

## Context
The talk measures that unattended models drift codebase quality down over many features (high
complexity, worse library design, old-style idioms). Ready-made rule sets exist per language:
an ESLint plugin from Factory, about 100 anti-slop rules from a Cloudflare engineer, and the
Python quality rules from SlopCodeBench.

## Why it matters
Adds back-pressure on slop with standard tools, not a home-made checker. Risk: a new dev dependency
(ask first) and a noisy first run on the existing code.

## Next step
Try enabling more ruff rule groups (complexity `C90`, `SIM`, `PL`) first, since ruff is already
installed; evaluate an ESLint anti-slop plugin as a new dependency only after that.
