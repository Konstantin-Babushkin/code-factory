# code-factory

Task conveyor for AI coding agents. A senior engineer queues tasks; agents align
on a spec, implement in git worktrees, get verified by a different model, and
hand finished work back for human review — around the clock, falling back to
tech debt when the queue is empty.

Status: design stage. See `docs/design/v0.md`.

## Develop

```
make install      # uv sync
make hooks        # pre-commit install
make verify       # the gate: lint + format + mypy + import-linter + markers + tests
```

Agents: start at `AGENTS.md`. Humans: `docs/HOW_TO_DEVELOP.md`.
