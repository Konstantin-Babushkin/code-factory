#!/usr/bin/env bash
# Serve the main checkout's .pr-walkthroughs/ (shared by every worktree) for a browser on another machine.
# Usage: serve.sh [port]   (default 8765; PR_WALKTHROUGH_BIND overrides the 0.0.0.0 bind address)
# In a container, publish the port on the docker host's loopback only (e.g. 127.0.0.1:7765:8765) and
# forward it over SSH from the workstation (LocalForward 8765 127.0.0.1:7765), then open
# http://localhost:8765/<n>.html.
set -euo pipefail
port="${1:-8765}"
root="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")/.pr-walkthroughs"
bind="${PR_WALKTHROUGH_BIND:-0.0.0.0}"
mkdir -p "$root"
echo "serving $root on $bind:$port"
exec python3 -m http.server "$port" --bind "$bind" --directory "$root"
