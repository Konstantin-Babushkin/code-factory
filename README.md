# code-factory

Task conveyor for AI coding agents. A senior engineer queues tasks; agents align
on a spec, implement in git worktrees, get verified by a different model, and
hand finished work back for human review — around the clock, falling back to
tech debt when the queue is empty.

The pipeline is the cf T3 Code workflow (`t3/`, L51); the factory container runs
only `t3 serve` (L52). Design: `docs/design/t3-workflows.md`. Operator guide:
`docs/guides/t3-workflows.md`. Container: `docs/guides/factory-container.md`.

## Develop

```
make install      # uv sync (dev tools only)
make hooks        # pre-commit install
make verify       # the gate: ruff + mypy (tests) + markers + pytest (infra, debt labels) + t3.test
make t3.deploy    # inside the container: install the cf workflow into ~/.t3/workflows
```

Agents: start at `AGENTS.md`. Humans: `docs/HOW_TO_DEVELOP.md`.
