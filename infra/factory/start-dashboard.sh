#!/bin/sh
set -eu

# The dashboard only reads dashboard.html; it never needs a token (L30).
unset CLAUDE_CODE_OAUTH_TOKEN TELEGRAM_BOT_TOKEN GH_TOKEN GITHUB_TOKEN

if [ -z "${CODE_FACTORY_TASKS_DIR:-}" ]; then
  echo "factory-dashboard: CODE_FACTORY_TASKS_DIR is not set; dashboard not started" >&2
  exit 0
fi
if ! command -v code-factory >/dev/null 2>&1; then
  echo "factory-dashboard: code-factory is not installed; dashboard not started" >&2
  exit 0
fi

exec code-factory dashboard --host 0.0.0.0 --port 7332
