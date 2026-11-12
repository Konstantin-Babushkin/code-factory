# T-0008 plan — invalid UTF-8 in task.yaml, factory.yaml, prompt templates

Base: branch fast-forwarded to origin/main b9b670e (none of the new commits touch
task_store.py, pipeline.py or their tests; only docs/tech_debt/INDEX.md changed).

Pattern to copy: `read_pinned_pipeline` in `src/code_factory/task_store.py`
(`except UnicodeDecodeError` → `TaskUnreadableError(task_dir, f"{PIPELINE_FILE} is not valid UTF-8")`).

## Step 1 — `read_task` turns bad bytes into a per-task load error

File: `src/code_factory/task_store.py`, function `read_task`.

Add between the `except OSError` and `except yaml.YAMLError` branches:

```python
    except UnicodeDecodeError as error:
        raise TaskUnreadableError(task_dir, f"{TASK_FILE} is not valid UTF-8") from error
```

`load_tasks` already turns `TaskUnreadableError` into a `TaskLoadError` and
`operations` already logs it (warning at operations.py ~455), so `status`, `tick`
and `plan_tick` need no change.

Test (`tests/test_task_store.py`, next to
`test_pipeline_yaml_that_is_not_utf8_is_a_load_error`):

```python
def test_task_yaml_that_is_not_utf8_is_a_load_error(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    good, _ = create_queued(store)
    bad_dir = store.tasks_dir / "T-0002-bad"
    bad_dir.mkdir()
    write_pipeline_yaml(bad_dir)
    (bad_dir / "task.yaml").write_bytes(b"\xff\xfe\x00")

    loaded = store.load_tasks()

    assert loaded.tasks == [good]
    assert [error.message for error in loaded.errors] == ["task.yaml is not valid UTF-8"]
```

Proves: spec checks 1, 2, 3.

## Step 2 — `load_config` turns bad bytes into `ConfigError`

File: `src/code_factory/task_store.py`, method `TaskStore.load_config`.

Add before `except yaml.YAMLError`:

```python
        except UnicodeDecodeError as error:
            raise ConfigError(path, "not valid UTF-8") from error
```

The CLI already prints every `StoreError` as `code-factory: <error>` with exit 1.

Test (`tests/test_task_store.py`, next to `test_load_config_invalid_yaml`):

```python
def test_load_config_that_is_not_utf8_is_a_config_error(tmp_path: Path) -> None:
    (tmp_path / "factory.yaml").write_bytes(b"\xff\xfe\x00")

    with pytest.raises(ConfigError) as raised:
        TaskStore(tmp_path).load_config()

    assert raised.value.detail == "not valid UTF-8"
```

Proves: spec check 4.

## Step 3 — an unreadable prompt template is a pipeline problem

File: `src/code_factory/pipeline.py`.

1. New exception next to `PipelineError`:

   ```python
   class PromptUnreadableError(Exception):
       def __init__(self, name: str) -> None:
           super().__init__(f"prompt {name} is not valid UTF-8")
           self.name = name
   ```

2. `read_prompt`: wrap both `read_text` calls (template dirs and shipped file) so
   a `UnicodeDecodeError` becomes `raise PromptUnreadableError(name) from error`.
   It still returns `None` when no file exists. The first existing file in
   `template_dirs` wins as today; a bad file there raises and does NOT fall back
   to a later dir or the shipped prompt.

3. `build_pipeline`: catch it and record a problem, keeping all problems in the
   existing `missing` list so every problem is reported at once:
   - stage prompt: `missing.append(PipelineProblem(stage.name, str(error)))`, then `continue`.
   - gate note: `missing.append(PipelineProblem(None, str(error)))`.
   Shape for the gate note branch:

   ```python
       try:
           note = read_prompt(GATE_NOTE_TEMPLATE, template_dirs)
       except PromptUnreadableError as error:
           missing.append(PipelineProblem(None, str(error)))
           note = ""
       else:
           if note is None:
               missing.append(PipelineProblem(None, f"prompt {GATE_NOTE_TEMPLATE} not found"))
           else:
               gate_note = note
   ```
   (or an equivalent flat form — keep `gate_note` untouched on error; `missing`
   is non-empty so `PipelineError` is raised before it is used).

All callers already catch `PipelineError` (cli main, `Operations.add`,
`check_pipeline`, `plan_tick`, debt_feeder) and log it, so nothing else changes.
`PipelineProblem.__str__` gives `stage discuss: prompt discuss.md is not valid UTF-8`
and `pipeline: prompt gate.md is not valid UTF-8`.

Tests (`tests/test_pipeline.py`, next to `test_resolve_pipeline_reports_every_missing_prompt`):

```python
def test_prompt_template_that_is_not_utf8_is_a_pipeline_problem(tmp_path: Path) -> None:
    (tmp_path / "discuss.md").write_bytes(b"\xff\xfe\x00")

    with pytest.raises(PipelineError) as raised:
        resolve_pipeline(config_with(default_stage_specs()), (tmp_path,))

    assert [str(p) for p in raised.value.problems] == [
        "stage discuss: prompt discuss.md is not valid UTF-8"
    ]


def test_gate_note_that_is_not_utf8_is_a_pipeline_problem(tmp_path: Path) -> None:
    (tmp_path / "gate.md").write_bytes(b"\xff")

    with pytest.raises(PipelineError) as raised:
        resolve_pipeline(config_with(default_stage_specs()), (tmp_path,))

    assert [str(p) for p in raised.value.problems] == [
        "pipeline: prompt gate.md is not valid UTF-8"
    ]
```

(`default_stage_specs` is defined lower in the file; move the new tests below
it or call `default_pipeline().stages` directly.)

Proves: spec checks 5, 6, 7.

## Step 4 — resolve the debt item

- `docs/tech_debt/active/2026-11-09-invalid-utf8-crashes-task-store.md`:
  `Status: active` → `Status: resolved`; add line
  `Resolved in: fix(store): report invalid UTF-8 in task, config and prompt files`
  under it (same format as the resolved git-ref item).
- `git mv` it to `docs/tech_debt/resolved/`.
- `docs/tech_debt/INDEX.md`: delete the row under `## Active`, add
  `- [must] [Invalid-UTF-8 task.yaml or factory.yaml crashes the store](resolved/2026-11-09-invalid-utf8-crashes-task-store.md)`
  as the first row under `## Resolved`.

Proves: spec check 9.

## Step 5 — gate and commit

- `uv run pytest -q -k not_utf8` → 5 passed (existing pipeline.yaml test + 4 new). Check 8.
- Run spec checks 1-7 as written.
- `make verify` → exit 0. Check 10.
- One commit, steps 1-4 together:
  `fix(store): report invalid UTF-8 in task, config and prompt files` with the
  Co-Authored-By trailer.

## Rollback

Code-only change, no task-state or git-behaviour change: `git revert` of the one commit.
