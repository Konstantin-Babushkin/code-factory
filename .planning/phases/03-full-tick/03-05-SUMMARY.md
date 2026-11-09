---
phase: 03-full-tick
plan: 05
subsystem: clients
tags: [claude-transcripts, token-usage, gsd-version, pydantic, python-3.14]
requires:
  - phase: 03-full-tick
    provides: "models.TokenUsage, ports.UsageSource, ports.UsageFormatError (plan 03-02)"
provides:
  - "clients/claude_usage.ClaudeUsageReader: usage_for(cwd, since), usage_since(since), from_environ, PROJECTS_SUBDIR"
  - "clients/gsd.GsdInstall: installed_version, from_environ, VERSION_PATH"
  - "tests/fixtures/claude/session_sample.jsonl (derived) with README"
affects: [03-09, 03-11, 03-14]
actuals:
  tokens: 11000
  tasks: 2
  commits: 2
tech-stack:
  added: []
  patterns:
    - "vendor transcript line shape is private pydantic models with extra=ignore; callers see only TokenUsage and UsageFormatError"
    - "errors name file name and line number only, never record content or pydantic input values"
key-files:
  created:
    - src/code_factory/clients/claude_usage.py
    - src/code_factory/clients/gsd.py
    - tests/test_claude_usage.py
    - tests/test_gsd_client.py
    - tests/fixtures/claude/session_sample.jsonl
    - tests/fixtures/claude/README.md
    - docs/tech_debt/active/2026-11-09-claude-transcript-fixture-derived.md
  modified:
    - docs/tech_debt/INDEX.md
key-decisions:
  - "Fixture is derived: the factory container was down, so the lines follow the shape probed at planning time; filed as a must-severity debt item with the re-record trigger"
  - "Each task is one commit holding tests and implementation: the pre-commit hook runs make verify and the run was told not to use --no-verify, so separate failing RED commits were impossible"
  - "GsdInstall.from_environ reads environ[HOME] directly (KeyError when unset); the plan named no error type there and tick builds it at the entry point"
requirements-completed: [TICK-02, TICK-08]
coverage:
  - id: D1
    description: "usage_for returns one TokenUsage per assistant message id for the cwd and since, token fields mapped from the transcript usage block, subagent transcripts included"
    requirement: TICK-08
    verification:
      - kind: unit
        ref: "tests/test_claude_usage.py::test_fixture_usage_maps_every_token_field"
        status: pass
      - kind: unit
        ref: "tests/test_claude_usage.py::test_repeated_message_id_yields_one_usage_last_line_wins"
        status: pass
      - kind: unit
        ref: "tests/test_claude_usage.py::test_subagent_transcript_with_same_cwd_counts"
        status: pass
    human_judgment: false
  - id: D2
    description: "usage_since counts every cwd; non-usage lines ignored; lines before since dropped; stale files not opened"
    requirement: TICK-08
    verification:
      - kind: unit
        ref: "tests/test_claude_usage.py::test_usage_for_excludes_other_cwd_and_usage_since_includes_all"
        status: pass
      - kind: unit
        ref: "tests/test_claude_usage.py::test_file_older_than_since_is_not_opened"
        status: pass
    human_judgment: false
  - id: D3
    description: "money path fails loud: unparseable usage raises UsageFormatError with file and line, no content; non-JSON lines skipped and counted in one warning; missing dir gives []"
    requirement: TICK-08
    verification:
      - kind: unit
        ref: "tests/test_claude_usage.py::test_unparseable_usage_raises_with_file_and_line_but_no_content"
        status: pass
      - kind: unit
        ref: "tests/test_claude_usage.py::test_non_json_line_is_skipped_and_counted"
        status: pass
      - kind: unit
        ref: "tests/test_claude_usage.py::test_missing_projects_dir_yields_empty"
        status: pass
    human_judgment: false
  - id: D4
    description: "GsdInstall.installed_version returns the stripped VERSION content, None when missing"
    requirement: TICK-02
    verification:
      - kind: unit
        ref: "tests/test_gsd_client.py::test_installed_version_is_stripped_file_content"
        status: pass
      - kind: unit
        ref: "tests/test_gsd_client.py::test_missing_version_file_is_none"
        status: pass
    human_judgment: false
duration: 20min
completed: 2026-11-09
status: complete
---

# Phase 3 Plan 05: Claude Usage and gsd Version Readers Summary

**Two small clients give tick the container facts T3 cannot: `ClaudeUsageReader` turns Claude transcripts into deduplicated `TokenUsage` records (tokens only, never a cost field) and `GsdInstall` reads the installed gsd version.**

## Accomplishments

- `ClaudeUsageReader(projects_dir)` scans `*.jsonl` recursively (subagent transcripts count), skips files whose mtime is before `since`, keeps assistant lines with usage, filters by cwd (`usage_for`) or not (`usage_since`), deduplicates by `message.id` (last line wins), and sorts by time.
- Failure handling follows the money-path rule: an assistant usage line that does not validate (bad type, negative count, no timestamp) raises `UsageFormatError` naming file and line only; non-JSON lines (for example a half-written last line) are skipped and reported in one `transcript lines skipped` warning with a count.
- `GsdInstall(home).installed_version()` returns the stripped `VERSION` content, or None when the file is missing; an empty file gives `""`. No comparison logic (tick decides).

## Task Commits

1. **Task 1: transcript fixture and Claude usage reader** - `a7d9caf` (feat)
2. **Task 2: installed gsd version reader** - `99eebd2` (feat)

## Verification

`make verify`: 1208 passed, 4 deselected (ruff, format, mypy strict, import-linter, marker scan all clean). The RED step was run before each implementation (collection failed on the missing module).

## Deviations from Plan

### Process

**1. [Process] RED and GREEN committed together per task**
- **Found during:** Task 1
- **Issue:** the plan asks for a `--no-verify` RED commit; this run forbids `--no-verify` and the pre-commit hook runs `make verify`, which a failing-test commit cannot pass.
- **Fix:** wrote and ran the failing tests first, then committed tests and implementation as one `feat` commit per task. Plan-level TDD gate: no standalone `test(...)` commit exists.
- **Commits:** a7d9caf, 99eebd2

**2. [Rule 3 - Blocking] Fixture derived instead of recorded**
- **Found during:** Task 1
- **Issue:** no `factory` container was running, so nothing could be recorded.
- **Fix:** derived the three lines from the planning-time shape, marked `derived` in the README, filed `docs/tech_debt/active/2026-11-09-claude-transcript-fixture-derived.md` (must).

Also: execution ran on the main tree as the sequential executor, not in a worktree.

## Known Stubs

None.

## Threat Flags

None. T-03-05-01 mitigated: the reader keeps ids, model, timestamp and counts only, and errors never carry content (tested).

## Debt Filed

`/home/kb/Documents/workspace/mad_devs/code-factory/docs/tech_debt/active/2026-11-09-claude-transcript-fixture-derived.md` (must), with its INDEX row.

## Self-Check: PASSED

Files and commits a7d9caf, 99eebd2 verified present.
