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

# The host T3 desktop links this server as an environment; both sides must enable it (Labs).
python3 - <<'EOF'
import json
import pathlib

settings_path = pathlib.Path.home() / ".t3/userdata/settings.json"
settings_path.parent.mkdir(parents=True, exist_ok=True)
settings = json.loads(settings_path.read_text()) if settings_path.exists() else {}
settings["linkedEnvironmentsEnabled"] = True
settings_path.write_text(json.dumps(settings, indent=2))
EOF

git config --global user.name "${FACTORY_GIT_NAME:-code-factory}"
git config --global user.email "${FACTORY_GIT_EMAIL:-code-factory@localhost}"

# Only the daemon's environment gets the Telegram token; t3 serve and its agents' environments do not (same-uid file and /proc reads remain, L26 D-14).
factory-daemon &
# Read-only task dashboard on 7332 (L30); its start script drops every token.
factory-dashboard &

exec "$@"
