# T-0017 — JSON log formatter drops extras outside LOG_FIELDS

## Goal
Every key that runner code passes as a logging `extra=` reaches the JSON log line.
Today five keys are silently dropped by `JsonLogFormatter` (src/code_factory/cli.py):

| key | where logged |
|-----|--------------|
| `worktree` | src/code_factory/stages/worktree.py:13 `leftovers skipped during rebase` |
| `base_ref`, `base_sha` | src/code_factory/clients/git.py:174 `base fetched` |
| `operation` | src/code_factory/clients/git.py:447 `git lock file left behind` |
| `error` | src/code_factory/clients/t3.py:372 `t3 thread unreadable` |

(`path`, used by stages/agent.py `_release_session`, is already in `LOG_FIELDS`.)

## Decision: extend the allowlist (option B), not emit-all (option A)
The decision log locks the allowlist: Phase 2 "CLI JSON logs stay an allowlist
(`LOG_FIELDS`) with the client keys added", and OBS-02 "Extras outside the allowlist
are still dropped". Tests pin it on purpose (`tests/test_tick_tracer.py`
`test_log_formatter_keeps_every_key_the_phase_logs_and_drops_the_rest` drops `prompt`;
`tests/test_init.py` drops `token`). Emit-all would reverse that safety property, so it
is out of scope.

## Changes
1. Add `worktree`, `base_ref`, `base_sha`, `operation`, `error` to `LOG_FIELDS` in
   src/code_factory/cli.py. No other formatter change.
2. Add a guard test so this cannot recur: walk `src/code_factory/**/*.py` with `ast`,
   collect every string-constant key of a dict literal that is (a) the value of an
   `extra=` keyword argument, or (b) assigned to a name `extra`, or (c) returned by a
   function whose name ends in `_log_extra`; assert each key is in `cli.LOG_FIELDS`.
   `**splat` entries are skipped. The test must fail on main today (it would report
   the five keys above).
3. Add a formatter test: a record carrying all five keys emits them with their values,
   and an unknown key (`prompt`) is still dropped.
4. Docs: in docs/architecture/decision_log.md, OBS-02 amendment line ending
   "(debt `2026-11-10-json-log-formatter-drops-extras`)", note that the five keys were
   added and that a guard test keeps `extra=` keys and `LOG_FIELDS` in sync.
5. Debt: set `Status: resolved` and the fix commit sha in the debt file, `git mv` it to
   docs/tech_debt/resolved/, and change its INDEX.md row link from `active/` to
   `resolved/` (move the row to the resolved section), in the same commit as the fix.

## Non-goals
- Emitting arbitrary `record.__dict__` keys (option A); changing the allowlist design.
- Adding redaction inside the formatter (call sites redact today; unchanged).
- Renaming existing extra keys or changing any log message text.
- Logging keys for libraries outside the `code_factory` logger.

## Acceptance checks
See the report JSON; each is `<steps> -> expected: <result>`.

## Open questions
None blocking. ASSUMPTION: `error` values at t3.py:372 are `str(AgentIDEError)`, whose
details are already redacted where built (t3.py:347), so emitting them leaks no secret;
the existing observability secret test still covers it.
