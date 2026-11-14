# T-0036 plan: token scoping wording

One commit, docs/comments/test-name only. Do not commit `spec.md` or `plan.md`
(untracked stage artifacts in the worktree root).

## Step 1. entrypoint.sh comment (infra/factory/entrypoint.sh:33)
Replace the line
`# The daemon gets the Telegram token; t3 serve and the agents it spawns never do.`
with exactly
`# Only the daemon's environment gets the Telegram token; t3 serve and its agents' environments do not (same-uid file and /proc reads remain, L26 D-14).`
Touch nothing else in the file.
Check: `grep -n never infra/factory/entrypoint.sh` -> no output.

## Step 2. start-daemon.sh header (infra/factory/start-daemon.sh:4)
Replace
`# Only this process and its watchdog runs get the Telegram token; t3 serve and its agents never do.`
with exactly
`# Only this process's environment and its watchdog runs get the Telegram token; t3 serve and its agents' environments do not (L26 D-14).`
Check: `grep -n never infra/factory/start-daemon.sh` -> no output;
`git diff main -- infra/factory/*.sh | grep -E '^[+-]' | grep -vE '^(\+\+\+|---) ' | grep -vE '^[+-]#'` -> no output.

## Step 3. test rename (tests/test_infra_daemon_start.py:56)
`test_daemon_gets_the_telegram_token_and_no_claude_token` ->
`test_daemon_env_has_the_telegram_token_and_no_claude_token`. Body unchanged.
Check: `uv run pytest tests/test_infra_daemon_start.py -q -p no:cacheprovider` -> all pass.

## Step 4. decision_log L26 D-14 (docs/architecture/decision_log.md ~1091-1095)
Replace the bullet's last three lines
```
  receive it, tick runs have it stripped, `t3 serve` never has it. Residual
  (L10): agents run as the same uid and can read `/run/secrets/telegram_token`,
  as they can read `claude_token` and `gh_token`.
```
with
```
  receive it, tick runs have it stripped, `t3 serve`'s environment never has
  it. Residual (L10): agents run as the same uid and can read
  `/run/secrets/telegram_token` and `/proc/<daemon pid>/environ`, as they can
  read `claude_token` and `gh_token`. A real boundary needs a separate uid or
  service for the alert sender (not decided).
```
Check: spec checks 5 and 6 (two paths present, "`t3 serve` never has it" count 0).

## Step 5. design v0 (docs/design/v0.md ~590)
Replace
`  the same user and can read `/run/secrets/telegram_token`, exactly as they can`
with
```
  the same user and can read `/run/secrets/telegram_token` and the daemon's
  `/proc/<daemon pid>/environ`, exactly as they can
```
(next line `read the claude and gh secrets: the L10 residual.` stays).
Check: spec check 7.

## Step 6. resolve debt item
- In `docs/tech_debt/active/2026-11-11-token-isolation-claims-overstate-scoping.md`:
  `Status: active` -> `Status: resolved`, and add the next line
  `Resolved in: docs(security): scope token isolation claims to the environment`
  (repo convention: commit subject, see resolved/2026-11-09-git-ref-guard-allows-refspecs.md).
- `git mv` it to `docs/tech_debt/resolved/`.
- `docs/tech_debt/INDEX.md`: delete the `[nice] [Comments and a test name ...](active/...)`
  row from `## Active`; insert it as the first row under `## Resolved` with
  `(resolved/2026-11-11-token-isolation-claims-overstate-scoping.md)`.
Check: spec checks 8 and 9.

## Step 7. gate + commit
`make verify` -> rc 0 (exit status, not output). Then one commit:
`docs(security): scope token isolation claims to the environment`
with body naming L26 D-14 and the two residual paths, plus the attribution line.
Rollback: `git revert <sha>` (text-only change).
Then run all 10 spec acceptance checks verbatim.
