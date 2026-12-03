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

# ~/.claude is image layer, ~/.t3 is a volume: the operator's global rules live in the volume
# and are linked in on every start (L58).
mkdir -p "$HOME/.claude"
if [ -f "$HOME/.t3/CLAUDE.md" ]; then
  ln -sf "$HOME/.t3/CLAUDE.md" "$HOME/.claude/CLAUDE.md"
  echo "factory-entrypoint claude-md: linked ~/.t3/CLAUDE.md"
fi
if [ -f "$HOME/.t3/strict-realistic-agent.md" ]; then
  mkdir -p "$HOME/.claude/output-styles"
  ln -sf "$HOME/.t3/strict-realistic-agent.md" "$HOME/.claude/output-styles/strict-realistic-agent.md"
  echo "factory-entrypoint output-style: linked ~/.t3/strict-realistic-agent.md"
fi

# The host T3 desktop links this server as an environment; both sides must enable it (Labs).
# The cf pipeline is a T3 workflow, also a Labs feature (L51).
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

# Install the cf workflow from the image's commit (L52) unless the volume holds a deploy that is not older
# (L56). `make t3.deploy` records "<sha> <commit time>" in DEPLOYED; ~/.t3 is a volume, so a newer
# deploy from main survives a restart. Repo configs under ~/.t3/workflows/config are kept.
CF_DIR=${CF_IMAGE_DIR:-/home/factory/code-factory}
MARK=${T3_WORKFLOWS:-$HOME/.t3/workflows}/DEPLOYED

is_number() {
  case $1 in '' | *[!0-9]*) return 1 ;; *) return 0 ;; esac
}

log_deploy() {
  echo "factory-entrypoint deploy: $1 (image ${image_sha:-?} ${image_time:-?}, deployed ${deployed_sha:-none} ${deployed_time:-none})"
}

image_sha=$(cat "$CF_DIR/t3/REVISION")
image_time=$(cat "$CF_DIR/t3/REVISION_TIME")
deployed_sha=
deployed_time=
if [ -r "$MARK" ]; then
  read -r deployed_sha deployed_time extra < "$MARK" || true
fi

if [ -z "$deployed_sha" ] && [ -z "$deployed_time" ]; then
  verdict=deploy-no-marker
elif ! is_number "$deployed_time" || [ -z "$deployed_sha" ] || [ -n "${extra:-}" ]; then
  verdict=deploy-bad-marker
elif ! is_number "$image_time"; then
  verdict=deploy-bad-image-time
elif [ "$image_time" -gt "$deployed_time" ]; then
  verdict=deploy-older
elif [ "$image_time" -eq "$deployed_time" ]; then
  verdict=skip-equal
else
  verdict=skip-newer
fi

log_deploy "$verdict"
case $verdict in
  deploy-*) make -C "$CF_DIR" t3.deploy ;;
esac

# Reports whether the host Docker socket (L61) is mounted and answers; it never fails the start.
DOCKER_SOCKET=${DOCKER_SOCKET_PATH:-/var/run/docker.sock}
DOCKER_TIMEOUT=${HOST_DOCKER_TIMEOUT:-5}

host_docker_verdict() {
  if [ ! -S "$DOCKER_SOCKET" ]; then
    echo off
    return 0
  fi
  if docker_error=$(timeout "$DOCKER_TIMEOUT" docker version --format '{{.Server.Version}}' 2>&1 > /dev/null); then
    echo on
    return 0
  fi
  docker_error=$(printf '%s\n' "$docker_error" | head -n 1)
  echo "unreachable: ${docker_error:-no answer within ${DOCKER_TIMEOUT}s}"
}

echo "factory-entrypoint host-docker: $(host_docker_verdict)"

# PR walkthrough pages of every repo (L80). Bound to 0.0.0.0 in the container; compose publishes it on the host's
# 127.0.0.1 only. A failed server never fails the start; tini reaps it.
if command -v factory-walkthroughs > /dev/null 2>&1; then
  factory-walkthroughs &
  echo "factory-entrypoint walkthroughs: started on :8765"
else
  echo "factory-entrypoint walkthroughs: off (factory-walkthroughs not installed)"
fi

exec "$@"
