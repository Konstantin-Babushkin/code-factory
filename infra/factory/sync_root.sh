#!/bin/sh
# Fast-forwards the root checkout's local main to origin/main (L66). Run by update.sh right after its
# fetch, from the root checkout, so the Makefile, AGENTS.md and .ai_skills/ read from the root stay current.
# Leaves the root untouched, and logs why, unless every guard holds. Always exits 0: a sync problem
# never changes what update.sh does next.
set -u

scope_awk="$(dirname "$0")/makefile_scope.awk"

log() {
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) factory-update root: $1"
}

skip() {
  log "skip: $1"
  exit 0
}

branch=$(git symbolic-ref -q --short HEAD) || skip "root is on a detached HEAD"
[ "$branch" = main ] || skip "root is on $branch, not main"

head=$(git rev-parse HEAD) || skip "cannot read root HEAD"
target=$(git rev-parse origin/main) || skip "cannot read origin/main"
if [ "$head" = "$target" ]; then
  log "root already current at $head"
  exit 0
fi

dirty=$(git status --porcelain --untracked-files=no) || skip "cannot read root status"
[ -z "$dirty" ] || skip "root has uncommitted changes"

git merge-base --is-ancestor "$head" "$target"
case $? in
  0) ;;
  1) skip "diverged: root main has commits that origin/main lacks" ;;
  *) skip "cannot compare root main with origin/main" ;;
esac

changed=$(git diff --name-only "$head" "$target") || skip "cannot diff $head..$target"
if printf '%s\n' "$changed" | grep -qE '^infra/factory/'; then
  skip "rule infra/factory/: diff touches infra/factory/; pull the root by hand"
fi
if printf '%s\n' "$changed" | grep -qx Makefile; then
  makefile_diff=$(git diff -U0 "$head" "$target" -- Makefile) || skip "cannot diff Makefile $head..$target"
  new_makefile=$(git show "$target:Makefile") || skip "cannot read Makefile at $target"
  makefile_scope=$(printf '%s\n=== new Makefile ===\n%s\n' "$makefile_diff" "$new_makefile" | awk -f "$scope_awk")
  [ "$makefile_scope" = t3-only ] || skip "rule Makefile: diff changes more than the t3.* targets; pull the root by hand"
fi

git merge --ff-only -q "$target" || skip "git merge --ff-only $target failed"
log "fast-forwarded root main $head -> $target"
