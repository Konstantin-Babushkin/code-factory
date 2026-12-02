#!/bin/sh
# Host-side auto-update of the pinned cf image (L31, L52). Run by a host timer every 5 minutes.
# Usage: update.sh <instance>; `make factory.update` passes the Makefile's DEFAULT_INSTANCE (L46).
# Changes no workflow run and sends no Telegram (L27). The one write to the host working tree is
# sync_root.sh, a fast-forward of the root checkout's main under its guards (L66).
set -eu

cd "$(dirname "$0")/../.."

state_script=infra/factory/update_state.py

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
PAUSE_REASON=factory-update
# Backstop only: the script unpauses itself. A run that sleeps on the pause wakes at its end.
PAUSE_MINUTES=$(((QUIET_TIMEOUT + HEALTH_TIMEOUT) / 60 + 5))

log() {
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) factory-update $1: $2"
}

in_container() {
  docker exec "$container" "$@"
}

# The image holds only Makefile and t3/, so the module is piped to the container's python3.
update_state() {
  docker exec -i "$container" python3 - "$@" < "$state_script"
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
  runs=$(update_state busy-runs) || return 1
  [ "$runs" = quiet ]
}

pause_state() {
  update_state pause-state "$PAUSE_REASON"
}

# Idempotent; run before every quiet check. Never overwrites a live pause that is not ours:
# setting ours would replace it and could shorten a later one (usage limit, budget, operator).
fence_agents() {
  state=$(pause_state) || return 1
  case $state in
    none)
      owns_pause=1
      in_container cf pause "$PAUSE_MINUTES" "$PAUSE_REASON" >/dev/null || return 1
      state=$(pause_state) || return 1
      case $state in
        "ours "*) own_until=${state#ours } ;;
        *) return 1 ;;
      esac
      log pause "paused agent turns for $PAUSE_MINUTES min, until $own_until"
      ;;
    "ours "*)
      # A leftover of a crashed run with our reason is adopted; once we hold one, a different
      # expiry means someone replaced it.
      if [ -z "$own_until" ]; then
        owns_pause=1
        own_until=${state#ours }
      elif [ "${state#ours }" != "$own_until" ]; then
        note_other_pause
      fi
      ;;
    other) note_other_pause ;;
    *) return 1 ;;
  esac
}

note_other_pause() {
  if [ "$fenced_by_other" -eq 0 ]; then
    log pause "another pause is active; left as is"
    fenced_by_other=1
  fi
}

# Removes only the pause this script set (same reason and same expiry); one set or replaced by
# someone else stays.
release_pause() {
  [ "$owns_pause" -eq 1 ] || return 0
  owns_pause=0
  state=$(pause_state) || state=unknown
  if [ "$state" = "ours $own_until" ]; then
    if in_container cf unpause >/dev/null; then
      log pause "unpaused agent turns"
    else
      log pause "error: unpause failed; the pause ends by itself within $PAUSE_MINUTES min"
    fi
  else
    log pause "unpause skipped: the pause is not ours ($state)"
  fi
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

owns_pause=0
own_until=
fenced_by_other=0
trap release_pause EXIT
trap 'exit 1' HUP INT TERM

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

if ! sh infra/factory/sync_root.sh; then
  log root "error: sync_root.sh failed; the root is left as is"
fi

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
if printf '%s\n' "$changed" | grep -qE '^infra/factory/'; then
  log decide "skip: rule infra/factory/: diff touches infra/factory/; update by hand"
  exit 0
fi
# The t3.* targets run inside the container from the image's own archive; the factory.* ones
# run here from this checkout, so only a Makefile change beyond the t3.* targets needs a person.
if printf '%s\n' "$changed" | grep -qx Makefile; then
  if ! makefile_diff=$(git diff -U0 "$pin" "$new" -- Makefile); then
    log decide "error: cannot diff Makefile $pin..$new"
    exit 1
  fi
  if ! new_makefile=$(git show "$new:Makefile"); then
    log decide "error: cannot read Makefile at $new"
    exit 1
  fi
  makefile_scope=$(printf '%s\n=== new Makefile ===\n%s\n' "$makefile_diff" "$new_makefile" | awk -f infra/factory/makefile_scope.awk)
  if [ "$makefile_scope" != t3-only ]; then
    log decide "skip: rule Makefile: diff changes more than the t3.* targets; update by hand"
    exit 0
  fi
  log decide "Makefile diff touches only t3.* targets"
fi
if ! printf '%s\n' "$changed" | grep -qE '^t3/'; then
  log decide "skip: no cf change"
  exit 0
fi
log decide "cf changed, updating $pin -> $new"

docker tag "$running_image" "$IMAGE:previous"
log tag "tagged :previous at $pin"

# Build while runs go on; only the restart below needs quiet and a pause on new agent turns.
if make factory.build REF="$new"; then
  log build "built $new"
else
  rollback "build failed"
fi

deadline=$(($(date +%s) + QUIET_TIMEOUT))
while :; do
  if ! fence_agents; then
    log pause "skip: cannot pause agent turns (pause store unreadable or pause failed)"
    restore_previous_tag pause
    exit 0
  fi
  is_quiet && break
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
release_pause
rm -f "$failed_marker"
log done "done: image at $new, t3 and cf respond"
