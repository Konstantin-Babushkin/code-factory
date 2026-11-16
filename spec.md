# T-0036 spec: token scoping wording matches what it actually guarantees

## Goal
Comments, a test name and two docs claim the Telegram token never reaches
`t3 serve` or its agents. True only for the process environment. Same-uid agents
can still read `/run/secrets/telegram_token` and `/proc/<daemon pid>/environ`.
Reword to "not in the environment", list both residual paths, resolve the debt item.

## Changes (exact)
1. `infra/factory/entrypoint.sh` line 33 comment. Replace with one comment line that
   contains `Telegram token` and `environment` and not `never`, e.g.
   `# Only the daemon's environment gets the Telegram token; t3 serve and its agents' environments do not (same-uid file and /proc reads remain, L26 D-14).`
2. `infra/factory/start-daemon.sh` line 4 header comment. Same rule, e.g.
   `# Only this process's environment and its watchdog runs get the Telegram token; t3 serve and its agents' environments do not (L26 D-14).`
   Only comment lines change in both scripts; no behavior change.
3. `tests/test_infra_daemon_start.py`: rename
   `test_daemon_gets_the_telegram_token_and_no_claude_token` to
   `test_daemon_env_has_the_telegram_token_and_no_claude_token`. Body unchanged.
4. `docs/architecture/decision_log.md`, L26 bullet "Token scoping (D-14)":
   - "`t3 serve` never has it" -> "`t3 serve`'s environment never has it".
   - Residual names both paths: agents run as the same uid and can read
     `/run/secrets/telegram_token` and `/proc/<daemon pid>/environ`, as they can
     read `claude_token` and `gh_token`. Add: a real boundary needs a separate uid
     or service for the alert sender (not decided).
5. `docs/design/v0.md` paragraph "The Telegram token is the `telegram_token`
   container secret ...": add `/proc/<daemon pid>/environ` next to
   `/run/secrets/telegram_token` in the residual sentence.
6. Debt item: `Status: resolved` + fix commit sha, `git mv` from
   `docs/tech_debt/active/` to `docs/tech_debt/resolved/`, move its INDEX row from
   `## Active` to `## Resolved` (path prefix `resolved/`). Same commit as the fix.

## Non-goals
- No separate uid / separate service for the alert sender (needs a new decision).
- No change to how the token is read, exported or stripped (scripts, daemon.py).
- No other test renames or test body edits.
- No rewording of claude/gh token comments.

## Acceptance checks
See report.json `acceptance_checks` (identical list).
