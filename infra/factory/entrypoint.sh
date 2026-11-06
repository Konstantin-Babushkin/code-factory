#!/bin/sh
set -eu

# gh stores the token in its config so `docker exec` sessions (tick, operator CLI) share it.
if [ -r /run/secrets/gh_token ]; then
  gh auth login --with-token < /run/secrets/gh_token
  gh auth setup-git
fi

# Only the t3 server process tree needs Claude auth; it spawns every agent session.
if [ -r /run/secrets/claude_token ]; then
  CLAUDE_CODE_OAUTH_TOKEN="$(cat /run/secrets/claude_token)"
  export CLAUDE_CODE_OAUTH_TOKEN
fi

mkdir -p "$CODEX_HOME"

git config --global user.name "${FACTORY_GIT_NAME:-code-factory}"
git config --global user.email "${FACTORY_GIT_EMAIL:-code-factory@localhost}"

exec "$@"
