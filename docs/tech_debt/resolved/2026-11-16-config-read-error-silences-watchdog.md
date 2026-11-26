# A config read error still silences watchdog alerts

Severity: must
Effort: low
Status: wontfix
Closed: 2026-11-26, the v1 Python runner this describes was removed (L52); re-file against t3/ if the problem also exists in cf@2
Date: 2026-11-16
Source: code audit of T-0001 through T-0053, operator requested logging before continuing
Related files:
- src/code_factory/task_store.py:311
- src/code_factory/watchdog.py:121
- tests/test_task_store.py:517

## Context
`TaskStore.load_config` checks that `factory.yaml` is a file, then reads it, but does not map a read-time `OSError` to `ConfigError`. `Watchdog.run` catches only `ConfigError` to use the saved alert destination. A simulated `EIO` from `Path.read_text` escaped as `OSError`, so the T-0044 invalid-config fallback does not run for read failures.

## Why it matters
An unreadable config prevents both tick and watchdog from working, with no Telegram alert despite the saved destination. This is the same silent-failure class T-0044 intended to close.

## Next step
Map read-time `OSError` to `ConfigError` in `load_config` and test watchdog delivery through the saved destination on that error.
