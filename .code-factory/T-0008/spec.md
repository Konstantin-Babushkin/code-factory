# T-0008 — Invalid UTF-8 in task.yaml, factory.yaml or a prompt template must not crash

Source: docs/tech_debt/active/2026-11-09-invalid-utf8-crashes-task-store.md (main 3f6bdfe).

## Problem (reproduced on 3f6bdfe)

`Path.read_text(encoding="utf-8")` raises `UnicodeDecodeError` (a `ValueError`) on bad bytes.
Three readers do not catch it, so the CLI dies with a traceback:

| File | Reader | Today | Effect |
|---|---|---|---|
| `<task>/task.yaml` | `task_store.read_task` (catches OSError/YAMLError/ValidationError only) | traceback | `status`, `tick`, `tick --dry-run` die for the whole store (L22 promises a per-task load error) |
| `<store>/factory.yaml` | `TaskStore.load_config` | traceback | every command that loads config dies with a traceback instead of `code-factory: <path>: ...` exit 1 |
| `<store>/templates/*.md` (and customizations `templates/`) | `pipeline.read_prompt` via `build_pipeline` | traceback | `lifecycle check`, `add`, tick-time pipeline resolution die |

`pipeline.yaml` (`read_pinned_pipeline`) and `read_task_file` already handle it; mirror them.

## Goal

1. `read_task`: catch `UnicodeDecodeError` -> `TaskUnreadableError(task_dir, "task.yaml is not valid UTF-8")`.
   `load_tasks` then reports it as a per-task load error; other tasks keep loading and dispatching.
2. `load_config`: catch `UnicodeDecodeError` -> `ConfigError(path, "not valid UTF-8")`.
   CLI prints `code-factory: <tasks_dir>/factory.yaml: not valid UTF-8`, exit 1.
3. Prompt template read: a template file that exists but is not UTF-8 becomes a pipeline problem
   (not a fallback to the shipped prompt, not a crash):
   - stage prompt: `PipelineProblem(stage.name, "prompt <name> is not valid UTF-8")`
     -> CLI line `code-factory: stage discuss: prompt discuss.md is not valid UTF-8`.
   - gate note: `PipelineProblem(None, "prompt gate.md is not valid UTF-8")`
     -> CLI line `code-factory: pipeline: prompt gate.md is not valid UTF-8`.
   Raised as `PipelineError` from `build_pipeline` (collected with the other "missing" problems), so
   every existing `except PipelineError` caller (cli, operations.add, check_pipeline, plan_tick,
   debt_feeder) handles it unchanged. How `read_prompt` signals it (small exception, result type) is
   the implementer's choice; keep it in `pipeline.py`.
4. Tests (names must contain `not_utf8`, matching the existing
   `test_pipeline_yaml_that_is_not_utf8_is_a_load_error`):
   - task.yaml written as `b"\xff\xfe\x00"` -> `load_tasks` returns the good task and one error
     `"task.yaml is not valid UTF-8"`.
   - factory.yaml `b"\xff\xfe\x00"` -> `load_config` raises `ConfigError` with detail `"not valid UTF-8"`.
   - templates/<stage prompt> `b"\xff\xfe\x00"` -> `build_pipeline`/`resolve_pipeline` raises
     `PipelineError` whose problem is the stage message above.
5. Log line: the existing load-error / pipeline-rejected log paths cover it; no new logging needed
   unless the implementer adds a decision branch.
6. Debt item: flip `Status: resolved`, add the fix commit sha, `git mv` to `docs/tech_debt/resolved/`,
   move its row in `docs/tech_debt/INDEX.md` from `## Active` to `## Resolved` (path `resolved/...`),
   same commit as the fix.

## Non-goals

- Other `read_text` call sites (stage artifacts, journal, verdicts) — already guarded or out of scope.
- Changing message wording for the existing YAML/validation errors.
- Fallback to shipped prompts when an override is unreadable (an unreadable override is an error).
- Guarding shipped package prompts against bad bytes (they are in the wheel and tested).
- Any change to task state, git, or tick dispatch rules.

## Acceptance checks

All run from the repo root. `SETUP` below is a literal prefix used by checks 1-6:

```
D=$(mktemp -d) && mkdir $D/s && printf 'target:\n  repo_url: git@github.com:o/r.git\n' > $D/s/factory.yaml && uv run code-factory --tasks-dir $D/s add "Good task" >/dev/null 2>&1 && uv run code-factory --tasks-dir $D/s add "Bad task" >/dev/null 2>&1
```

(Creates a store with `T-0001-good-task` and `T-0002-bad-task`, both `discuss:queued`.)
1. `D=$(mktemp -d) && mkdir $D/s && printf 'target:\n  repo_url: git@github.com:o/r.git\n' > $D/s/factory.yaml && uv run code-factory --tasks-dir $D/s add "Good task" >/dev/null 2>&1 && uv run code-factory --tasks-dir $D/s add "Bad task" >/dev/null 2>&1 && printf '\xff\xfe\x00' > $D/s/T-0002-bad-task/task.yaml && uv run code-factory --tasks-dir $D/s status > $D/out 2>&1; echo "exit=$?"; grep -c Traceback $D/out; grep -xF 'T-0002-bad-task load error (failed): task.yaml is not valid UTF-8' $D/out; grep -c '^T-0001 discuss:queued .*Good task$' $D/out`
   -> expected: four lines, exactly: exit=0 / 0 / T-0002-bad-task load error (failed): task.yaml is not valid UTF-8 / 1 (status lists the good task and reports the corrupt one as a load error, no traceback)

2. `D=$(mktemp -d) && mkdir $D/s && printf 'target:\n  repo_url: git@github.com:o/r.git\n' > $D/s/factory.yaml && uv run code-factory --tasks-dir $D/s add "Good task" >/dev/null 2>&1 && uv run code-factory --tasks-dir $D/s add "Bad task" >/dev/null 2>&1 && printf '\xff\xfe\x00' > $D/s/T-0002-bad-task/task.yaml && uv run code-factory --tasks-dir $D/s tick --dry-run > $D/out 2>&1; echo "exit=$?"; grep -c Traceback $D/out; grep -xF 'T-0001  dispatch  discuss  slot_free' $D/out; grep -xF 'T-0002-bad-task  skip  -  load_error: task.yaml is not valid UTF-8' $D/out`
   -> expected: four lines, exactly: exit=0 / 0 / T-0001  dispatch  discuss  slot_free / T-0002-bad-task  skip  -  load_error: task.yaml is not valid UTF-8 (the good task still dispatches)

3. `D=$(mktemp -d) && mkdir $D/s && printf 'target:\n  repo_url: git@github.com:o/r.git\n' > $D/s/factory.yaml && uv run code-factory --tasks-dir $D/s add "Good task" >/dev/null 2>&1 && uv run code-factory --tasks-dir $D/s add "Bad task" >/dev/null 2>&1 && printf '\xff\xfe\x00' > $D/s/T-0002-bad-task/task.yaml && uv run code-factory --tasks-dir $D/s status --json 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print([t["id"] for t in d["tasks"]], [(e["message"], e["status"]) for e in d["errors"]])'`
   -> expected: exactly: ['T-0001'] [('task.yaml is not valid UTF-8', 'failed')]

4. `D=$(mktemp -d) && mkdir $D/s && printf 'target:\n  repo_url: git@github.com:o/r.git\n' > $D/s/factory.yaml && uv run code-factory --tasks-dir $D/s add "Good task" >/dev/null 2>&1 && uv run code-factory --tasks-dir $D/s add "Bad task" >/dev/null 2>&1 && printf '\xff\xfe\x00' > $D/s/factory.yaml && uv run code-factory --tasks-dir $D/s status > $D/out 2>&1; echo "exit=$?"; grep -c Traceback $D/out; grep -xF "code-factory: $D/s/factory.yaml: not valid UTF-8" $D/out | sed "s|$D|TMP|" `
   -> expected: three lines, exactly: exit=1 / 0 / code-factory: TMP/s/factory.yaml: not valid UTF-8

5. `D=$(mktemp -d) && mkdir $D/s && printf 'target:\n  repo_url: git@github.com:o/r.git\n' > $D/s/factory.yaml && uv run code-factory --tasks-dir $D/s add "Good task" >/dev/null 2>&1 && uv run code-factory --tasks-dir $D/s add "Bad task" >/dev/null 2>&1 && mkdir $D/s/templates && printf '\xff\xfe\x00' > $D/s/templates/discuss.md && uv run code-factory --tasks-dir $D/s lifecycle check > $D/out 2>&1; echo "exit=$?"; grep -c Traceback $D/out; grep -xF 'code-factory: stage discuss: prompt discuss.md is not valid UTF-8' $D/out`
   -> expected: three lines, exactly: exit=1 / 0 / code-factory: stage discuss: prompt discuss.md is not valid UTF-8 (no fallback to the shipped prompt)

6. `D=$(mktemp -d) && mkdir $D/s && printf 'target:\n  repo_url: git@github.com:o/r.git\n' > $D/s/factory.yaml && uv run code-factory --tasks-dir $D/s add "Good task" >/dev/null 2>&1 && uv run code-factory --tasks-dir $D/s add "Bad task" >/dev/null 2>&1 && mkdir $D/s/templates && printf '\xff' > $D/s/templates/gate.md && uv run code-factory --tasks-dir $D/s lifecycle check > $D/out 2>&1; echo "exit=$?"; grep -c Traceback $D/out; grep -xF 'code-factory: pipeline: prompt gate.md is not valid UTF-8' $D/out`
   -> expected: three lines, exactly: exit=1 / 0 / code-factory: pipeline: prompt gate.md is not valid UTF-8

7. `D=$(mktemp -d) && mkdir $D/s && printf 'target:\n  repo_url: git@github.com:o/r.git\n' > $D/s/factory.yaml && uv run code-factory --tasks-dir $D/s add "Good task" >/dev/null 2>&1 && uv run code-factory --tasks-dir $D/s add "Bad task" >/dev/null 2>&1 && mkdir $D/s/templates && printf '\xff\xfe\x00' > $D/s/templates/discuss.md && uv run code-factory --tasks-dir $D/s add "Third task" > $D/out 2>&1; echo "exit=$?"; grep -c Traceback $D/out; grep -xF 'code-factory: stage discuss: prompt discuss.md is not valid UTF-8' $D/out; ls $D/s | grep -c '^T-'`
   -> expected: four lines, exactly: exit=1 / 0 / code-factory: stage discuss: prompt discuss.md is not valid UTF-8 / 2 (add refuses and creates no task directory)

8. `D=$(mktemp -d); uv run pytest -q -k not_utf8 > $D/out 2>&1; echo "exit=$?"; tail -1 $D/out | grep -oE '^[0-9]+ passed'; grep -cE '[0-9]+ failed' $D/out`
   -> expected: three lines: exit=0 / '<N> passed' with N >= 4 (existing pipeline.yaml test plus new task.yaml, factory.yaml and template tests) / 0

9. `test -e docs/tech_debt/active/2026-11-09-invalid-utf8-crashes-task-store.md; echo "active=$?"; grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-09-invalid-utf8-crashes-task-store.md; grep -c '(resolved/2026-11-09-invalid-utf8-crashes-task-store.md)' docs/tech_debt/INDEX.md; grep -c '(active/2026-11-09-invalid-utf8-crashes-task-store.md)' docs/tech_debt/INDEX.md`
   -> expected: four lines, exactly: active=1 / 1 / 1 / 0 (debt item moved to resolved/ with Status: resolved and its INDEX row moved)

10. `make verify > /dev/null 2>&1; echo "exit=$?" `
   -> expected: exactly: exit=0

## Open questions

None.
