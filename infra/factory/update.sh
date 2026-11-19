#!/bin/sh
# Host-side auto-update of the pinned runner (L31). Run by a host timer every 5 minutes.
# Usage: update.sh <instance>; `make factory.update` passes the Makefile's DEFAULT_INSTANCE (L46).
# Never changes the host working tree or the task store; sends no Telegram (L27).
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
drained_by_us=0

log() {
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) factory-update $1: $2"
}

cf() {
  docker exec "$container" code-factory "$@"
}

factory_up() {
  make factory.up INSTANCE="$instance"
}

json_value() {
  sed -n "s/^  \"$1\": \"\{0,1\}\([^\",]*\)\"\{0,1\},\{0,1\}\$/\1/p"
}

undrain_conveyor() {
  if cf undrain >/dev/null; then
    log undrain "conveyor undrained"
  else
    log undrain "error: code-factory undrain failed"
  fi
  drained_by_us=0
}

is_quiet() {
  current=$(cf status --json) || return 1
  ! printf '%s\n' "$current" | grep -q '"status": "running"'
}

on_exit() {
  if [ "$drained_by_us" = 1 ]; then
    undrain_conveyor
  fi
}

rollback() {
  log rollback "rollback: $1"
  if printf '%s\n' "$new" > "$failed_marker"; then
    log rollback "rollback: recorded $new as failed"
  else
    log rollback "rollback: error: cannot record failed sha"
  fi
  if docker tag "$IMAGE:previous" "$IMAGE:dev"; then
    log rollback "rollback: retag :previous as :dev"
  else
    log rollback "rollback: retag failed"
  fi
  if factory_up; then
    log rollback "rollback: up"
  else
    log rollback "rollback: up failed"
  fi
  undrain_conveyor
  log rollback "rollback: done, runner stays at $pin"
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
pin=$(docker image inspect "$running_image" \
  --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' 2>/dev/null || true)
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
if ! printf '%s\n' "$changed" | grep -qE '^(src/|pyproject\.toml$|uv\.lock$)'; then
  log decide "skip: no runner change"
  exit 0
fi
log decide "runner changed, updating $pin -> $new"

drain_output=$(cf drain)
case $drain_output in
  *"already draining"*)
    log drain "skip: conveyor drained by hand"
    exit 0
    ;;
esac
drained_by_us=1
trap on_exit EXIT
trap 'exit 1' INT TERM
log drain "conveyor draining"

deadline=$(($(date +%s) + QUIET_TIMEOUT))
while ! is_quiet; do
  if [ "$(date +%s)" -ge "$deadline" ]; then
    log quiet "skip: conveyor not quiet after $QUIET_TIMEOUT s"
    undrain_conveyor
    exit 0
  fi
  sleep "$POLL"
done
log quiet "no task running"

docker tag "$running_image" "$IMAGE:previous"
log tag "tagged :previous at $pin"

if make factory.build REF="$new"; then
  log build "built $new"
else
  rollback "build failed"
fi
if factory_up; then
  log up "$container up"
else
  rollback "up failed"
fi

baseline=$(cf status --json | json_value last_tick_at)
log baseline "last_tick_at ${baseline:-null}"
undrain_conveyor

deadline=$(($(date +%s) + HEALTH_TIMEOUT))
while :; do
  status=$(cf status --json || true)
  sha=$(printf '%s\n' "$status" | json_value runner_sha)
  tick=$(printf '%s\n' "$status" | json_value last_tick_at)
  if [ "$sha" = "$new" ] && [ -n "$tick" ] && [ "$tick" != null ] && [ "$tick" != "$baseline" ]; then
    rm -f "$failed_marker"
    log done "done: runner at $new, tick at $tick"
    exit 0
  fi
  if [ "$(date +%s)" -ge "$deadline" ]; then
    rollback "no healthy tick in $HEALTH_TIMEOUT s"
  fi
  sleep "$POLL"
done
