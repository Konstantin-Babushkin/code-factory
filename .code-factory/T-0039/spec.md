# T-0039 spec: live gh draft-PR smoke (probes 2 and 4, closed-PR case)

## Goal

Close the last open gh probes from
`docs/tech_debt/active/2026-11-06-gh-telegram-live-smoke-deferred.md` with one
operator-run live smoke against the throwaway repo
`Konstantin-Babushkin/code-factory-smoke`, record real gh output into the two
`derived` fixtures, and resolve the debt item.

Facts to prove against real gh 2.103.3 through `GitHubClient`:

- Probe 2: the text and exit code gh prints when a draft PR for the head branch
  already exists; `GitHubClient.create_draft_pr` turns it into `PrAlreadyExists`
  carrying the existing PR's URL.
- Probe 3 (re-record): `gh pr create` prints only the PR URL on stdout.
- Closed-PR case: after the head's PR is closed, `create_draft_pr` on the same
  head creates a new PR (gh does not block on a closed one).
- Probe 4: `GitHubClient.find_pr(head)` returns the newest PR when the head has
  two (closed old one, open new one).

## Context (read before coding)

- `src/code_factory/clients/github.py` — client under test. Do not change its
  behavior unless the live run disproves an assumption; if it does, fix the
  client with a stub-based unit test in `tests/test_github_client.py` in the same
  change.
- `src/code_factory/clients/git.py` — `GitClient.from_environ(os.environ)` and
  `.push(worktree, branch)`; use them for the push (exercises probe 6 again).
- `tests/test_smoke_telegram.py`, `tests/test_smoke_tick.py` — style of
  existing smokes: `pytestmark = pytest.mark.smoke`, skip on missing env,
  `print("SMOKE PROBE ...")`, env var `CF_SMOKE_TARGET_REPO` (a clone URL).
- `tests/fixtures/gh/README.md` — fixture status table.
- `tests/test_ports_contract.py`, `tests/test_github_client.py` — consume
  `err_pr_exists.txt` / `pr_create_ok.txt` and hard-code
  `https://github.com/o/r/pull/7`.
- `make smoke` runs `pytest -m smoke -rP`; `make verify` deselects smoke tests.

## What to build

### 1. `tests/test_smoke_gh.py` (new)

`pytestmark = pytest.mark.smoke`. Exactly one test function,
`test_gh_draft_pr_lifecycle_against_target_repo`.

- Read `CF_SMOKE_TARGET_REPO`; if empty, `pytest.skip("CF_SMOKE_TARGET_REPO not set")`
  (same text as `test_smoke_tick.py`).
- `git clone --quiet <repo>` into `tmp_path`; create branch
  `cf-smoke-gh-<8 hex chars from uuid4>` off the default branch; commit one new
  file (any name/content, git identity via `-c user.name=cf-smoke -c
  user.email=cf-smoke@invalid`); push with `GitClient.from_environ(os.environ).push`.
- Build `GitHubClient.from_environ(os.environ, checkout=<clone>)`.
- Steps and assertions, in order:
  1. `find_pr(head)` is `None`.
  2. Raw `gh pr create --draft --base=<default> --head=<head> --title=... --body-file=-`
     (body on stdin, same flags as the client, run via `code_factory.process.run`
     with PATH and HOME only) → exit 0; stdout stripped is exactly one line and
     matches `github.PR_URL`. Call it URL A. Print
     `SMOKE PROBE gh_pr_create stdout=<raw stdout, newlines shown as \n>`.
  3. Same raw command again → non-zero exit; stderr contains `already exists`
     and URL A. Print
     `SMOKE PROBE gh_pr_exists exit=<code> stderr=<raw stderr, newlines as \n>`.
  4. `client.create_draft_pr(...)` on the same head → raises `PrAlreadyExists`
     whose `.url == A`.
  5. `gh pr close <A>` (raw) → exit 0. `client.pr_state(A) == PrState.CLOSED`.
  6. `client.create_draft_pr(...)` → returns URL B with B != A. Print
     `SMOKE PROBE gh_closed_pr_does_not_block new_url=<B>`.
  7. `client.find_pr(head) == PrRef(url=B)`. Print
     `SMOKE PROBE gh_pr_list_newest_first ok`.
- Cleanup in `finally`, best effort, each failure printed as
  `SMOKE CLEANUP ... failed: <detail>` and not raised over the real failure:
  close every open PR on the head (`gh pr close`), delete the remote branch
  (`git push origin --delete <head>`). After a passing run no open PR and no
  remote branch with prefix `cf-smoke-gh-` remain.
- No token or secret in printed lines (gh prints none; do not print env).

### 2. Run it live once and record fixtures

Run:
`CF_SMOKE_TARGET_REPO=https://github.com/Konstantin-Babushkin/code-factory-smoke.git uv run pytest -m smoke tests/test_smoke_gh.py -rP`

- Write the probe-2 stderr verbatim into `tests/fixtures/gh/err_pr_exists.txt`
  and the probe-3 stdout verbatim into `tests/fixtures/gh/pr_create_ok.txt`
  (real URLs on `code-factory-smoke`; public, no tokens).
- In `tests/fixtures/gh/README.md`, change both rows' Status cell to
  `recorded 2026-11-DD (T-0039 smoke)` (actual date) and the Producing command
  cell to the real command; the `err_pr_exists.txt` row states the observed
  `exit <n>`.
- Update tests that hard-code `https://github.com/o/r/pull/7` as the URL parsed
  from these two fixtures (`tests/test_ports_contract.py` `OPEN_PR_URL`,
  `tests/test_github_client.py` `CREATED_URL` and any similar) so they match the
  recorded URLs. If the observed exit code is not 1, update the contract stub
  route `exit_code=1` to the observed code.

### 3. Resolve the debt item

`git mv` `docs/tech_debt/active/2026-11-06-gh-telegram-live-smoke-deferred.md`
to `docs/tech_debt/resolved/`, set `Status: resolved`, add `Resolved in:
<commit sha>`, and add an `## Update` section recording: probe 2 exit code and
text, probe 4 result, closed-PR result, the run date, and that probe 7
(Telegram) stays covered by `tests/test_smoke_telegram.py` (not re-run here).
Also update the mention in `docs/HOW_TO_DEVELOP.md` (line ~70) that says the
live gh probes are not yet run, if it is still stale.

## Non-goals

- No new `GitHubClient` methods (no `close_pr`); close PRs with raw `gh` in the test.
- No change to `make smoke`, the Makefile, or `make verify` composition.
- No re-run or change of the Telegram smoke (probe 7) or the t3/tick smokes.
- No container/docker exec wrapping: this checkout already runs inside the
  `factory` container where probes 5 and 6 passed (SC7).
- No change to publish-stage logic (`stages/publish_pr.py`).

## Acceptance checks

1. `env -u CF_SMOKE_TARGET_REPO uv run pytest -m smoke tests/test_smoke_gh.py -rs 2>&1 | grep -E 'CF_SMOKE_TARGET_REPO not set|[0-9]+ (skipped|passed|failed)'`
   -> expected: a `SKIPPED` line containing `CF_SMOKE_TARGET_REPO not set` and a
   summary containing `1 skipped`, with no `passed` or `failed` count.
2. `out=$(mktemp); CF_SMOKE_TARGET_REPO=https://github.com/Konstantin-Babushkin/code-factory-smoke.git uv run pytest -m smoke tests/test_smoke_gh.py -rP >"$out" 2>&1; echo "exit=$?"; grep -E '^SMOKE PROBE gh_' "$out" | cut -d' ' -f3`
   -> expected: `exit=0`, then exactly these four lines in this order:
   `gh_pr_create`, `gh_pr_exists`, `gh_closed_pr_does_not_block`,
   `gh_pr_list_newest_first`.
3. After check 2: `git ls-remote --heads https://github.com/Konstantin-Babushkin/code-factory-smoke.git | grep -c 'refs/heads/cf-smoke-gh-'; gh pr list --repo Konstantin-Babushkin/code-factory-smoke --state open --json headRefName --jq '[.[] | select(.headRefName | startswith("cf-smoke-gh-"))] | length'`
   -> expected: two lines, `0` and `0` (smoke cleaned up its branch and PRs).
4. `grep -E '^\| (err_pr_exists|pr_create_ok)\.txt \|' tests/fixtures/gh/README.md | grep -c '| recorded'`
   -> expected: `2`.
5. `grep -E '^\| err_pr_exists\.txt \|' tests/fixtures/gh/README.md | grep -Eo 'exit [0-9]+'`
   -> expected: one line `exit <n>` with a number.
6. `grep -c 'already exists' tests/fixtures/gh/err_pr_exists.txt; grep -Ec '^https://github\.com/Konstantin-Babushkin/code-factory-smoke/pull/[0-9]+$' tests/fixtures/gh/pr_create_ok.txt`
   -> expected: two lines, each `1` (recorded text mentions the existing PR;
   create output is one real smoke-repo URL).
7. `test -f docs/tech_debt/resolved/2026-11-06-gh-telegram-live-smoke-deferred.md && test ! -e docs/tech_debt/active/2026-11-06-gh-telegram-live-smoke-deferred.md && grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-06-gh-telegram-live-smoke-deferred.md`
   -> expected: `1`.
8. `make verify 2>&1 | tail -3`
   -> expected: make exits 0; the pytest result line shows `passed` and no
   `failed` or `error` (smoke tests stay deselected).

## Open questions

None blocking. ASSUMPTION: the implement and acceptance stages may open and
close draft PRs on the public throwaway repo `code-factory-smoke` with the
container's gh login (it is the repo SC7 used; it already holds smoke PRs #1-#3).
