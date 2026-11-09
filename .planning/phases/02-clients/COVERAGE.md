# API Coverage — Phase 2 clients

> Full coverage by default. Opt-outs are explicit, reasoned decisions.
> Surfaces: t3 0.1.7 CLI (T3Client), gh 2.103.3 CLI (GitHubClient), Telegram Bot API (TelegramClient). Git is a local tool, covered by CLIENT-01 in plan 02-05.

## t3 CLI (`clients/t3.py`, plans 02-02, 02-03)

| capability | decision | reason |
|---|---|---|
| t3 project add | INTEGRATE | |
| t3 project remove | OPT-OUT | runner never removes projects; only the operator-run smoke uses it, through raw argv in tests |
| t3 project rename | OPT-OUT | not needed: code-factory never renames a project |
| t3 thread list | INTEGRATE | |
| t3 thread start | INTEGRATE | |
| t3 thread send | INTEGRATE | |
| t3 thread show | INTEGRATE | |
| t3 thread start/send --wait | OPT-OUT | explicitly out of scope (O7): first-run return is not completion; tick polls show instead |
| t3 thread archive | OPT-OUT | does not exist in t3 0.1.7 (02-RESEARCH Finding 1); plain git cleanup instead |
| t3 pending request detail | OPT-OUT | not exposed by any 0.1.7 CLI command; alerts use last_message plus the thread link |
| t3 serve / pair / environment link | OPT-OUT | container infrastructure (L10, infra/factory), not a runner call |

## gh CLI (`clients/github.py`, plan 02-04)

| capability | decision | reason |
|---|---|---|
| gh pr create (draft) | INTEGRATE | |
| gh pr list (by head branch) | INTEGRATE | |
| gh pr view (state, reviewDecision) | INTEGRATE | |
| gh pr merge | OPT-OUT | explicitly out of scope (L12): code-factory never merges |
| gh pr close / reopen | OPT-OUT | not needed: the operator closes PRs; tick only reads the closed state |
| gh pr edit / ready / comment / review | OPT-OUT | not needed yet: Phase 3 publish_pr decides whether it updates a PR body |
| gh auth login / status | OPT-OUT | container entrypoint logs gh in (amendment 1); runner uses the stored login |

## Telegram Bot API (`clients/telegram.py`, plan 02-04)

| capability | decision | reason |
|---|---|---|
| sendMessage | INTEGRATE | |
| getUpdates / setWebhook | OPT-OUT | explicitly out of scope: two-way bot is v2 TG-01 (docs/ideas/2026-11-06-telegram-two-way-bot.md) |
| editMessageText / deleteMessage | OPT-OUT | not needed yet: Phase 4 alert dedup sends once per task+status |
| sendDocument / media methods | OPT-OUT | not needed: alerts are plain text with links |
