#!/usr/bin/env bash
# code-factory's postMerge.command (L54): run from a fresh worktree of the new origin/main, it checks
# that main loads and runs in the live T3 server. Exit 0 only if everything passed.
#   1. deploy this tree (`make t3.deploy`) unless the deployed files already equal it
#   2. wait for a "Workflows registered" log event of that load that lists every name@version defined
#      in t3/workflows/*.ts (a deploy writes cf.ts, then cf-watch.ts: the event in between lacks cf-watch@1)
#   3. none of them is registered twice (the loader accepts a duplicate), no file failed to load
#   4. a manual cf-watch and a manual cf-debt run end completed or skipped
#   5. `make contract.live`: each port's contract against the live systems (T3 CLI and server log, config and disk, Claude
#      transcripts, git, one [TEST] Telegram message, the docker scene (a throwaway Compose stack) and the smoke-product
#      scene (the smoke repo's own Compose product, checked out from its base under CF_LIVE_ROOT, started, reached, stopped), a PR round trip on code-factory-smoke (its ready, merge and checks wait in a probe workflow on a throwaway second T3 server), the engine adapter in a probe workflow on a
#      throwaway second T3 server). A scene whose secret is absent
#      prints `skipped: ...` and passes; a failed scene (bounded retries, last error printed) fails this script
# Idempotent: a deploy reloads the T3 runtime, which interrupts the cf step running this script and
# runs it again; the second run finds the deploy done and the runs under the same key.
# The T3 loader reloads only when the bytes of a top-level workflow file change: a deploy that leaves them
# all equal (only bin/cf or prompts differ) gets no new event, so the latest one is used instead of waiting.
# A skipped deploy gets no new event, and the server log rotates (10 MB, 10 files, about two hours under load), so
# the event may be gone. Steps 2 and 3 therefore leave $T3_WORKFLOWS/REGISTERED next to DEPLOYED: the hash of the
# deployed top-level workflow files, the event time and the registered list. With no reload expected and no event
# in the log, a record of the same hash stands in for the event; after a reload only a newer event counts.
# No T3 restart: lib/ hot-reloads (T-0105). Overrides for tests: T3_WORKFLOWS, LIVE_CHECK_LOGS,
# LIVE_CHECK_REGISTER_WAIT (s, 90), LIVE_CHECK_RUN_WAIT (s, 300).
set -u

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
SRC=$ROOT/t3
W=${T3_WORKFLOWS:-$HOME/.t3/workflows}
LOGS=${LIVE_CHECK_LOGS:-$HOME/.t3/userdata/logs}
REGISTER_WAIT=${LIVE_CHECK_REGISTER_WAIT:-90}
RUN_WAIT=${LIVE_CHECK_RUN_WAIT:-300}
export T3_WORKFLOWS=$W
RECORD=$W/REGISTERED

fail() { echo "FAIL: $*"; exit 1; }
now_ms() { date +%s%3N; }

# The decisions are lib/livecheck.ts's and lib/watch.ts's (table-tested); the CLI only feeds them files.
livecheck() { node "$SRC/workflows/lib/livecheck-cli.ts" "$@"; }

echo "live-check: tree $(git -C "$ROOT" rev-parse --short HEAD), deployed files in $W"

# 1. deploy unless the deployed files already equal this tree's: every top-level workflow file (minus
# its lib stamp), no extra one, lib/, prompts/, and bin/cf with the bin/cf_pkg package
same_as_tree() {
  local f
  for f in "$SRC"/workflows/*.ts; do
    [ -f "$W/$(basename "$f")" ] || return 1
    cmp -s <(grep -v '^// lib [0-9a-f]\{16\}$' "$W/$(basename "$f")") "$f" || return 1
  done
  for f in "$W"/*.ts; do [ ! -e "$f" ] || [ -e "$SRC/workflows/$(basename "$f")" ] || return 1; done
  for f in "$SRC"/workflows/lib/*.ts; do cmp -s "$f" "$W/lib/$(basename "$f")" || return 1; done
  for f in "$SRC"/workflows/lib/ports/*.ts; do [ -e "$f" ] || continue; cmp -s "$f" "$W/lib/ports/$(basename "$f")" || return 1; done
  for f in "$SRC"/workflows/prompts/*.md; do cmp -s "$f" "$W/prompts/$(basename "$f")" || return 1; done
  cmp -s "$SRC/bin/launcher.py" "$W/bin/cf" || return 1
  for f in "$SRC"/bin/cf/*.py "$SRC"/bin/cf/ports/*.py; do
    cmp -s "$f" "$W/bin/cf_pkg/${f#"$SRC"/bin/}" || return 1
  done
  for f in "$W"/bin/cf_pkg/cf/*.py "$W"/bin/cf_pkg/cf/ports/*.py; do
    [ -e "$SRC/bin/${f#"$W"/bin/cf_pkg/}" ] || return 1
  done
}
# One hash over every deployed top-level workflow file; empty when there is none.
workflows_hash() {
  local files=("$W"/*.ts)
  [ -e "${files[0]}" ] || return 0
  cat "${files[@]}" | sha256sum | cut -d" " -f1
}
EXPECTED=$(livecheck expected "$ROOT/t3") || fail "livecheck expected: $EXPECTED"
SINCE=0
if same_as_tree; then
  echo "1. deploy: skipped, the deployed workflow files, lib/, prompts and bin/cf equal this tree's"
  make -C "$ROOT" t3.mark || fail "make t3.mark"
else
  DEPLOY_MS=$(now_ms)
  before=$(workflows_hash)
  echo "1. deploy: files differ, running make t3.deploy"
  make -C "$ROOT" t3.deploy >/dev/null || fail "make t3.deploy"
  SINCE=$(livecheck since "$before" "$(workflows_hash)" "$DEPLOY_MS") || fail "livecheck since: $SINCE"
  [ "$SINCE" -gt 0 ] || echo "   the deployed workflow files are byte-identical: the server will not reload, the latest registration stands"
fi

# 2. the registration event of that load, listing everything this tree defines
echo "2. waiting up to ${REGISTER_WAIT}s for a 'Workflows registered' event$([ "$SINCE" -gt 0 ] && echo " after the deploy") listing: $(echo "$EXPECTED" | tr '\n' ' ')"
registered=""
MISSING=""
source=none
reason=""
deadline=$(( $(date +%s) + REGISTER_WAIT ))
while :; do
  evidence=$(livecheck evidence "$LOGS" "$SINCE" "$(workflows_hash)" "$RECORD") || fail "livecheck evidence: $evidence"
  source=$(echo "$evidence" | head -1)
  if [ "$source" = none ]; then
    registered=""
    reason=$(echo "$evidence" | tail -n +2)
  else
    registered=$(echo "$evidence" | tail -n +2)
    MISSING=$(livecheck missing "$EXPECTED" "$(echo "$registered" | tail -n +2)") || fail "livecheck missing: $MISSING"
    # Without a deploy-triggered reload no later event is coming, so the latest one is the answer.
    { [ -z "$MISSING" ] || [ "$SINCE" -eq 0 ]; } && break
  fi
  [ "$(date +%s)" -ge "$deadline" ] && break
  sleep 3
done
if [ -z "$registered" ]; then
  case "$reason" in
    no-record) fail "no 'Workflows registered' event in $LOGS and no saved registration record $RECORD" ;;
    unreadable-record) fail "no 'Workflows registered' event in $LOGS and the saved registration record $RECORD is unreadable" ;;
    other-hash) fail "no 'Workflows registered' event in $LOGS and the saved registration record $RECORD is for other workflow files than the deployed ones" ;;
    *) fail "no 'Workflows registered' event in $LOGS" ;;
  esac
fi
EVENT_MS=$(echo "$registered" | head -1)
LIST=$(echo "$registered" | tail -n +2)
if [ "$source" = record ]; then
  echo "   evidence: saved registration record from $EVENT_MS ($RECORD); the log holds no event and the deployed workflow files are the ones it was saved for"
else
  echo "   evidence: log event from $EVENT_MS"
fi
echo "   registered: $(echo "$LIST" | tr '\n' ' ')"

# 3. everything this tree defines is registered once, nothing failed to load
[ -z "$MISSING" ] || fail "not registered: $(echo "$MISSING" | tr '\n' ' ')"
DUPLICATES=$(livecheck duplicates "$LIST") || fail "livecheck duplicates: $DUPLICATES"
[ -z "$DUPLICATES" ] || fail "defined by more than one file: $(echo "$DUPLICATES" | tr '\n' ' ')"
FAILED=$(livecheck load-failures "$LOGS" "$([ "$SINCE" -gt 0 ] && echo "$SINCE" || echo "$EVENT_MS")") || fail "livecheck load-failures: $FAILED"
[ -z "$FAILED" ] || fail "a workflow file was not loaded: $FAILED"
echo "3. all of t3/workflows/*.ts registered once, no load failure"
livecheck save-record "$RECORD" "$(workflows_hash)" "$EVENT_MS" "$LIST" || fail "livecheck save-record $RECORD"
echo "   saved the registration record $RECORD"

# 4. manual cf-watch and cf-debt runs; the key makes a re-run of this script reuse them
SHA=$(git -C "$ROOT" rev-parse HEAD)
AT=$(date -u +%Y-%m-%dT%H:%M:%S.000Z)
RUNS=""
for name in cf-watch cf-debt; do
  out=$(t3 workflow start "$name" --input "{\"scheduledAt\":\"$AT\"}" --key "live-check/$SHA/$name/" --json) \
    || fail "t3 workflow start $name: $out"
  RUNS="$RUNS $name=$(livecheck field "$out" run.runId)"
done
for pair in $RUNS; do
  name=${pair%%=*}
  id=${pair#*=}
  [ -n "$id" ] || fail "no run id for $name"
  deadline=$(( $(date +%s) + RUN_WAIT ))
  while :; do
    status=$(livecheck field "$(t3 workflow show "$id" --json)" run.status)
    case "$status" in
      completed|skipped) echo "4. $name run $id: $status"; break ;;
      running|waiting|"") ;;
      *) fail "$name run $id ended $status (t3 workflow show $id)" ;;
    esac
    [ "$(date +%s)" -ge "$deadline" ] && fail "$name run $id still $status after ${RUN_WAIT}s"
    sleep 5
  done
done

# 5. the ports' contracts against the live systems; its scene lines (attempts, last error, skips) are the output
echo "5. contract.live"
make -C "$ROOT" contract.live || fail "contract.live: a port does not behave live as its contract says (the scene lines above)"
echo "live-check: OK"
