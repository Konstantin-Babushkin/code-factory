#!/bin/sh
set -eu

# Only this process's environment and its watchdog runs get the Telegram token; t3 serve and its agents' environments do not (L26 D-14).
secrets_dir="${FACTORY_SECRETS_DIR:-/run/secrets}"
unset CLAUDE_CODE_OAUTH_TOKEN

if [ -z "${CODE_FACTORY_TASKS_DIR:-}" ]; then
  echo "factory-daemon: CODE_FACTORY_TASKS_DIR is not set; daemon not started" >&2
  exit 0
fi
if ! command -v code-factory >/dev/null 2>&1; then
  echo "factory-daemon: code-factory is not installed; daemon not started" >&2
  exit 0
fi
if [ ! -f "$CODE_FACTORY_TASKS_DIR/factory.yaml" ]; then
  echo "factory-daemon: $CODE_FACTORY_TASKS_DIR/factory.yaml is missing; run code-factory init first" >&2
  exit 0
fi

token=""
if [ -s "$secrets_dir/telegram_token" ]; then
  IFS= read -r token < "$secrets_dir/telegram_token" || true
fi
if [ -n "$token" ]; then
  TELEGRAM_BOT_TOKEN="$token"
  export TELEGRAM_BOT_TOKEN
fi

exec code-factory daemon
