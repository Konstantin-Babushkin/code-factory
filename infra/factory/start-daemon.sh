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

# Supervised: a dead daemon stops tick and watchdog together, and t3 serve keeps the container up.
delay="${FACTORY_DAEMON_RESTART_DELAY_SECONDS:-30}"
max_restarts="${FACTORY_DAEMON_MAX_RESTARTS:-5}"
stable_seconds="${FACTORY_DAEMON_STABLE_SECONDS:-600}"
restarts_log="$CODE_FACTORY_TASKS_DIR/daemon_restarts.log"
lock_held=3
child=""
restarts=0

stop_on_signal() {
  echo "factory-daemon: stopping on signal; not restarting" >&2
  if [ -n "$child" ]; then
    kill -TERM "$child" 2>/dev/null || true
    wait "$child" || true
  fi
  exit 0
}
trap stop_on_signal TERM INT

while :; do
  started=$(date +%s)
  code-factory daemon &
  child=$!
  code=0
  wait "$child" || code=$?
  child=""
  if [ "$code" -eq 0 ]; then
    echo "factory-daemon: daemon stopped (code 0); not restarting" >&2
    exit 0
  fi
  if [ "$code" -eq "$lock_held" ]; then
    echo "factory-daemon: another daemon holds the lock (code $lock_held); not restarting" >&2
    exit "$lock_held"
  fi
  if [ $(($(date +%s) - started)) -ge "$stable_seconds" ]; then
    restarts=0
  fi
  if [ "$restarts" -ge "$max_restarts" ]; then
    echo "factory-daemon: daemon exited with code $code; giving up after $max_restarts restarts" >&2
    exit 1
  fi
  restarts=$((restarts + 1))
  if ! echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) exit=$code" >>"$restarts_log"; then
    echo "factory-daemon: cannot write $restarts_log" >&2
  fi
  echo "factory-daemon: daemon exited with code $code; restart $restarts of $max_restarts in ${delay}s" >&2
  sleep "$delay"
done
