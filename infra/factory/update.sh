#!/bin/sh
# Host-side auto-update of the pinned cf@2 image (L31, L52). Run by a host timer every 5 minutes.
# Usage: update.sh <instance>; `make factory.update` passes the Makefile's DEFAULT_INSTANCE (L46).
# Never changes the host working tree or any workflow run; sends no Telegram (L27).
set -eu

cd "$(dirname "$0")/../.."

IMAGE=code-factory/factory
instance=${1:-}
case $instance in
  '' | *[!a-z0-9_-]* | [!a-z0-9]*)
    echo "factory-update: bad instance name: '$instance'" >&2
    exit 2
    ;;
esac
container=factory-$instance
POLL=${UPDATE_POLL_SECONDS:-30}
QUIET_TIMEOUT=${UPDATE_QUIET_TIMEOUT_SECONDS:-3600}
HEALTH_TIMEOUT=${UPDATE_HEALTH_TIMEOUT_SECONDS:-600}

# A cf run is busy while a code step runs or while it waits on an agent turn: a restart would cut
# either short. Runs waiting on a person, a PR or a sleep replay after the restart (L51).
# ASSUMPTION: T3 reports an agent wait as status "waiting" with detail "agent <step>".
BUSY_RUNS='
import json, subprocess
out = subprocess.run(["t3", "workflow", "list", "--json"], check=True, capture_output=True, text=True)
busy = [
    run["runId"]
    for run in json.loads(out.stdout)
    if run["workflow"] == "cf"
    and (run["status"] == "running"
         or (run["status"] == "waiting" and (run.get("detail") or "").startswith("agent ")))
]
print("busy: " + " ".join(busy) if busy else "quiet")
'

log() {
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) factory-update $1: $2"
}

in_container() {
  docker exec "$container" "$@"
}

factory_up() {
  make factory.up INSTANCE="$instance"
}

image_revision() {
  docker image inspect "$1" \
    --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' 2>/dev/null || true
}

running_revision() {
  image=$(docker inspect "$container" --format '{{.Image}}' 2>/dev/null) || return 0
  image_revision "$image"
}

is_quiet() {
  runs=$(in_container python3 -c "$BUSY_RUNS") || return 1
  [ "$runs" = quiet ]
}

is_healthy() {
  [ "$(running_revision)" = "$new" ] || return 1
  in_container t3 workflow list --json >/dev/null || return 1
  in_container cf status >/dev/null
}

restore_previous_tag() {
  if docker tag "$IMAGE:previous" "$IMAGE:dev"; then
    log "$1" "$1: retag :previous as :dev"
  else
    log "$1" "$1: retag failed"
  fi
}

rollback() {
  log rollback "rollback: $1"
  if printf '%s\n' "$new" > "$failed_marker"; then
    log rollback "rollback: recorded $new as failed"
  else
    log rollback "rollback: error: cannot record failed sha"
  fi
  restore_previous_tag rollback
  if factory_up; then
    log rollback "rollback: up"
  else
    log rollback "rollback: up failed"
  fi
  log rollback "rollback: done, image stays at $pin"
  exit 1
}

state_dir=$(git rev-parse --path-format=absolute --git-common-dir)
failed_marker="$state_dir/factory-update.failed"
exec 9>"$state_dir/factory-update.lock"
if ! flock -n 9; then
  log lock "skip: another update is running"
  exit 0
fi

if ! git fetch -q origin main; then
  log fetch "error: git fetch origin main failed"
  exit 1
fi
new=$(git rev-parse origin/main)
log fetch "origin/main at $new"

running_image=$(docker inspect "$container" --format '{{.Image}}' 2>/dev/null || true)
if [ -z "$running_image" ]; then
  log pin "error: container $container not found"
  exit 1
fi
pin=$(image_revision "$running_image")
if [ -z "$pin" ]; then
  log pin "error: image revision unknown"
  exit 1
fi
log pin "$container runs image at $pin"

if [ "$pin" = "$new" ]; then
  log decide "skip: image is current"
  exit 0
fi
if [ -f "$failed_marker" ] && [ "$(head -n 1 "$failed_marker")" = "$new" ]; then
  log decide "skip: $new failed before; delete $failed_marker to retry"
  exit 0
fi
if ! changed=$(git diff --name-only "$pin" "$new"); then
  log decide "error: cannot diff $pin..$new"
  exit 1
fi
if printf '%s\n' "$changed" | grep -qE '^(infra/factory/|Makefile$)'; then
  log decide "skip: diff touches infra/factory/ or Makefile; update by hand"
  exit 0
fi
if ! printf '%s\n' "$changed" | grep -qE '^t3/'; then
  log decide "skip: no cf change"
  exit 0
fi
log decide "cf changed, updating $pin -> $new"

docker tag "$running_image" "$IMAGE:previous"
log tag "tagged :previous at $pin"

# Build while runs go on; only the restart below needs quiet, so the window for a new turn is short.
if make factory.build REF="$new"; then
  log build "built $new"
else
  rollback "build failed"
fi

deadline=$(($(date +%s) + QUIET_TIMEOUT))
while ! is_quiet; do
  if [ "$(date +%s)" -ge "$deadline" ]; then
    log quiet "skip: a cf run is still busy after $QUIET_TIMEOUT s"
    restore_previous_tag quiet
    exit 0
  fi
  sleep "$POLL"
done
log quiet "no cf run busy"

if factory_up; then
  log up "$container up"
else
  rollback "up failed"
fi

deadline=$(($(date +%s) + HEALTH_TIMEOUT))
while ! is_healthy; do
  if [ "$(date +%s)" -ge "$deadline" ]; then
    rollback "not healthy in $HEALTH_TIMEOUT s"
  fi
  sleep "$POLL"
done
rm -f "$failed_marker"
log done "done: image at $new, t3 and cf respond"
