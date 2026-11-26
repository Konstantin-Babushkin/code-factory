#!/bin/sh
set -eu

# gh stores the token in its config so `docker exec` sessions (cf, agents) share it.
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
# cf@2 is a T3 workflow, also a Labs feature (L51).
python3 - <<'EOF'
import json
import pathlib

settings_path = pathlib.Path.home() / ".t3/userdata/settings.json"
settings_path.parent.mkdir(parents=True, exist_ok=True)
settings = json.loads(settings_path.read_text()) if settings_path.exists() else {}
settings["linkedEnvironmentsEnabled"] = True
settings["workflowsEnabled"] = True
settings_path.write_text(json.dumps(settings, indent=2))
EOF

git config --global user.name "${FACTORY_GIT_NAME:-code-factory}"
git config --global user.email "${FACTORY_GIT_EMAIL:-code-factory@localhost}"

# Install cf@2 from the image's commit (L52). ~/.t3 is a volume, so this runs at every start;
# repo configs under ~/.t3/workflows/config are kept.
make -C /home/factory/code-factory t3.deploy

exec "$@"
