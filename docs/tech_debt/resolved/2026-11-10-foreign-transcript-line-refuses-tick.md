# A malformed foreign transcript line refuses every tick

Severity: must
Effort: high
Status: resolved
Resolved in: T-0047 commit "fix(usage): skip malformed transcript usage lines instead of refusing the tick"
Date: 2026-11-10
Source: 03-VERIFICATION gap 2 (missing item 3) and review CR-02 second paragraph; the operator has not decided
Related files:
- src/code_factory/clients/claude_usage.py:97-101 (`UsageFormatError`)
- src/code_factory/tick.py (spend snapshot)

## Context
The day figure scans every transcript under `~/.claude/projects`, including sessions the factory does not own. An assistant line with a `usage` block but no timestamp, or with a partial `usage` object, raises `UsageFormatError`, which refuses the tick before any write. It keeps refusing until the file ages out of the day window. Plan 03-17 dropped zero-token records but left this case as it was.

## Why it matters
Factory liveness depends on files the factory does not own; one odd line from an interactive session stops the conveyor for up to a day.

## Next step
The operator decides: keep refusing (fail closed) or skip and count the line, as already done for non-JSON lines (the review prefers skip-and-count, logged as one warning with file and line). Then change `_parse_line` and add a test with a missing-timestamp line.
