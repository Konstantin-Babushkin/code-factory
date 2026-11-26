#!/usr/bin/env bash
# code-factory's postMerge.command (L54): run from a fresh worktree of the new origin/main, it checks
# that main loads and runs in the live T3 server. Exit 0 only if everything passed.
#   1. deploy this tree (`make t3.deploy`) unless the deployed files already equal it
#   2. wait for the "Workflows registered" log event of that load
#   3. every name@version defined in t3/workflows/*.ts is registered, no file failed to load
#   4. a manual cf-watch and a manual cf-debt run end completed or skipped
# Idempotent: a deploy reloads the T3 runtime, which interrupts the cf step running this script and
# runs it again; the second run finds the deploy done and the runs under the same key.
# The T3 loader reloads only when cf.ts's bytes change: a deploy that leaves them equal (only bin/cf or
# prompts differ) gets no new event, so the latest one is used instead of waiting for one.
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

fail() { echo "FAIL: $*"; exit 1; }
now_ms() { date +%s%3N; }

# The decisions are lib/policy.ts's (table-tested); this only feeds them files.
policy() {
  node --input-type=module -e '
import { readFileSync, readdirSync } from "node:fs";
import { pathToFileURL } from "node:url";
const [cmd, ...a] = process.argv.slice(1);
const p = await import(pathToFileURL(`${process.env.LIVE_CHECK_SRC}/workflows/lib/policy.ts`).href);
const read = (f) => { try { return readFileSync(f, "utf8"); } catch { return ""; } };
// All rotated files (10 MB each, a rotation every few minutes under load), so a registration
// from before the last rotations is still found when this run skipped the deploy.
const logs = (dir) => readdirSync(dir).filter((f) => f.startsWith("server.trace.ndjson")).sort().map((f) => read(`${dir}/${f}`)).join("\n");
if (cmd === "expected") {
  const src = readdirSync(`${a[0]}/workflows`).filter((f) => f.endsWith(".ts")).map((f) => read(`${a[0]}/workflows/${f}`)).join("\n");
  console.log(p.workflowVersions(src).join("\n"));
} else if (cmd === "registered") {
  const at = p.latestRegistered(p.parseRegistered(logs(a[0])), Number(a[1]));
  if (at !== null) console.log(`${at.atMs}\n${at.workflows.join("\n")}`);
} else if (cmd === "missing") {
  console.log(p.missingWorkflows(a[0].split("\n").filter(Boolean), a[1].split("\n").filter(Boolean)).join("\n"));
} else if (cmd === "load-failures") {
  console.log(p.parseLoadFailures(logs(a[0]), Number(a[1])).map((f) => `${f.file}: ${f.reason}`).join("\n"));
} else if (cmd === "since") {
  console.log(p.registerSince(a[0], a[1], Number(a[2])));
} else if (cmd === "field") {
  console.log(a[1].split(".").reduce((o, k) => (o == null ? o : o[k]), JSON.parse(a[0])) ?? "");
}
' -- "$@"
}
export LIVE_CHECK_SRC=$SRC

echo "live-check: tree $(git -C "$ROOT" rev-parse --short HEAD), deployed files in $W"

# 1. deploy unless the deployed files already equal this tree's
same_as_tree() {
  [ -f "$W/cf.ts" ] || return 1
  cmp -s <(grep -v '^// lib [0-9a-f]\{16\}$' "$W/cf.ts") "$SRC/workflows/cf.ts" || return 1
  local f
  for f in "$SRC"/workflows/lib/*.ts; do cmp -s "$f" "$W/lib/$(basename "$f")" || return 1; done
  for f in "$SRC"/workflows/prompts/*.md; do cmp -s "$f" "$W/prompts/$(basename "$f")" || return 1; done
  cmp -s "$SRC/bin/cf.py" "$W/bin/cf" || return 1
}
cf_hash() { sha256sum "$W/cf.ts" 2>/dev/null | cut -d" " -f1; }
SINCE=0
if same_as_tree; then
  echo "1. deploy: skipped, the deployed cf.ts, lib/, prompts and bin/cf equal this tree's"
  make -C "$ROOT" t3.mark || fail "make t3.mark"
else
  DEPLOY_MS=$(now_ms)
  before=$(cf_hash)
  echo "1. deploy: files differ, running make t3.deploy"
  make -C "$ROOT" t3.deploy >/dev/null || fail "make t3.deploy"
  SINCE=$(policy since "$before" "$(cf_hash)" "$DEPLOY_MS")
  [ "$SINCE" -gt 0 ] || echo "   deployed cf.ts is byte-identical: the server will not reload, the latest registration stands"
fi

# 2. the registration event of that load
echo "2. waiting up to ${REGISTER_WAIT}s for a 'Workflows registered' event$([ "$SINCE" -gt 0 ] && echo " after the deploy")"
registered=""
deadline=$(( $(date +%s) + REGISTER_WAIT ))
while :; do
  registered=$(policy registered "$LOGS" "$SINCE")
  [ -n "$registered" ] && break
  [ "$(date +%s)" -ge "$deadline" ] && fail "no 'Workflows registered' event in $LOGS"
  sleep 3
done
EVENT_MS=$(echo "$registered" | head -1)
LIST=$(echo "$registered" | tail -n +2)
echo "   registered: $(echo "$LIST" | tr '\n' ' ')"

# 3. everything this tree defines is registered, nothing failed to load
EXPECTED=$(policy expected "$ROOT/t3")
echo "3. defined in t3/workflows/*.ts: $(echo "$EXPECTED" | tr '\n' ' ')"
MISSING=$(policy missing "$EXPECTED" "$LIST")
[ -z "$MISSING" ] || fail "not registered: $(echo "$MISSING" | tr '\n' ' ')"
FAILED=$(policy load-failures "$LOGS" "$([ "$SINCE" -gt 0 ] && echo "$SINCE" || echo "$EVENT_MS")")
[ -z "$FAILED" ] || fail "a workflow file was not loaded: $FAILED"
echo "   all registered, no load failure"

# 4. manual cf-watch and cf-debt runs; the key makes a re-run of this script reuse them
SHA=$(git -C "$ROOT" rev-parse HEAD)
AT=$(date -u +%Y-%m-%dT%H:%M:%S.000Z)
RUNS=""
for name in cf-watch cf-debt; do
  out=$(t3 workflow start "$name" --input "{\"scheduledAt\":\"$AT\"}" --key "live-check/$SHA/$name/" --json) \
    || fail "t3 workflow start $name: $out"
  RUNS="$RUNS $name=$(policy field "$out" run.runId)"
done
for pair in $RUNS; do
  name=${pair%%=*}
  id=${pair#*=}
  [ -n "$id" ] || fail "no run id for $name"
  deadline=$(( $(date +%s) + RUN_WAIT ))
  while :; do
    status=$(policy field "$(t3 workflow show "$id" --json)" run.status)
    case "$status" in
      completed|skipped) echo "4. $name run $id: $status"; break ;;
      running|waiting|"") ;;
      *) fail "$name run $id ended $status (t3 workflow show $id)" ;;
    esac
    [ "$(date +%s)" -ge "$deadline" ] && fail "$name run $id still $status after ${RUN_WAIT}s"
    sleep 5
  done
done
echo "live-check: OK"
