# T-0039 plan: live gh draft-PR smoke, recorded fixtures, resolve debt

Spec: `.code-factory/T-0039/spec.md`. Smoke repo:
`https://github.com/Konstantin-Babushkin/code-factory-smoke.git` (default branch `main`).
This checkout already runs inside the `factory` container; gh is logged in.

## Step 1 — write `tests/test_smoke_gh.py`

Files: `tests/test_smoke_gh.py` (new).

- Module: `pytestmark = pytest.mark.smoke`. Constants: `TARGET_ENV =
  "CF_SMOKE_TARGET_REPO"`, `BRANCH_PREFIX = "cf-smoke-gh-"`, `BASE = "main"`,
  `CALL_TIMEOUT_SECONDS = 120.0`, `GIT_IDENTITY = ("-c", "user.name=cf-smoke",
  "-c", "user.email=cf-smoke@invalid")`.
- Helpers (one operation each):
  - `target_repo() -> str`: env value or `pytest.skip("CF_SMOKE_TARGET_REPO not set")`.
  - `child_env() -> dict[str, str]`: `PATH`, `HOME` from `os.environ`, plus
    `GIT_TERMINAL_PROMPT=0`.
  - `sh(*argv, cwd, stdin_text=None) -> ProcessResult`: `code_factory.process.run`
    with `child_env()` and `CALL_TIMEOUT_SECONDS`.
  - `must(*argv, cwd) -> ProcessResult`: `sh`, assert `returncode == 0` with
    stderr in the message.
  - `raw_create(checkout, head) -> ProcessResult`: `sh("gh", "pr", "create",
    "--draft", f"--base={BASE}", f"--head={head}", f"--title={head} smoke",
    "--body-file=-", cwd=checkout, stdin_text="cf-smoke body\n")` — same flags
    as `GitHubClient.create_draft_pr`.
  - `escaped(text) -> str`: `text.replace("\n", "\\n")`.
  - `clean_up(checkout, head)`: for each URL in `gh pr list --head=<head>
    --state=open --json=url --jq '.[].url'` run `gh pr close <url>`; then
    `git push origin --delete <head>`. Each step in its own `try`; on non-zero
    exit or exception print `SMOKE CLEANUP <step> failed: <stderr or error>`;
    never raise.
- `test_gh_draft_pr_lifecycle_against_target_repo(tmp_path)`:
  1. `repo = target_repo()`; `checkout = tmp_path / "repo"`;
     `must("git", "clone", "--quiet", repo, str(checkout), cwd=tmp_path)`.
  2. `head = BRANCH_PREFIX + uuid.uuid4().hex[:8]`;
     `must("git", "switch", "-c", head)`; write `smoke-<head>.md`; `git add`;
     `must("git", *GIT_IDENTITY, "commit", "-m", "cf smoke", ...)`.
  3. `try:` block:
     - `GitClient.from_environ(os.environ).push(checkout, head)`.
     - `client = GitHubClient.from_environ(os.environ, checkout=checkout)`.
     - `assert client.find_pr(head) is None`.
     - `created = raw_create(checkout, head)`; assert `returncode == 0`;
       `lines = created.stdout.strip().splitlines()`; assert `len(lines) == 1`
       and `github.PR_URL.fullmatch(lines[0])`; `url_a = lines[0]`;
       `print(f"SMOKE PROBE gh_pr_create stdout={escaped(created.stdout)}")`.
     - `again = raw_create(checkout, head)`; assert `returncode != 0`,
       `"already exists" in again.stderr`, `url_a in again.stderr`;
       `print(f"SMOKE PROBE gh_pr_exists exit={again.returncode} stderr={escaped(again.stderr)}")`.
     - `with pytest.raises(PrAlreadyExists) as exists: client.create_draft_pr(base=BASE, head=head, title=..., body=...)`;
       assert `exists.value.url == url_a`.
     - `must("gh", "pr", "close", url_a, cwd=checkout)`;
       assert `client.pr_state(url_a) == PrState.CLOSED`.
     - `url_b = client.create_draft_pr(...).url`; assert `url_b != url_a`;
       `print(f"SMOKE PROBE gh_closed_pr_does_not_block new_url={url_b}")`.
     - assert `client.find_pr(head) == PrRef(url=url_b)`;
       `print("SMOKE PROBE gh_pr_list_newest_first ok")`.
  4. `finally: clean_up(checkout, head)`.
- Types: full annotations, no `Any`; mypy strict covers tests (it runs in
  `make verify`). No comments/docstrings.

Check: `env -u CF_SMOKE_TARGET_REPO uv run pytest -m smoke tests/test_smoke_gh.py -rs`
→ `1 skipped` with `CF_SMOKE_TARGET_REPO not set` (spec check 1);
`uv run ruff check tests/test_smoke_gh.py && uv run mypy tests/test_smoke_gh.py` clean.

## Step 2 — run the smoke live once

Command (spec check 2):
`out=$(mktemp); CF_SMOKE_TARGET_REPO=https://github.com/Konstantin-Babushkin/code-factory-smoke.git uv run pytest -m smoke tests/test_smoke_gh.py -rP >"$out" 2>&1; echo "exit=$?"; cat "$out"`

- Must give `exit=0` and the four `SMOKE PROBE gh_*` lines.
- If an assertion fails because real gh disagrees with the client (e.g.
  `find_pr` returns the old PR, stdout has extra lines, already-exists text has
  no URL): stop, fix `src/code_factory/clients/github.py` minimally, add a stub
  unit test in `tests/test_github_client.py` reproducing the recorded output,
  re-run. If the fix needs a design decision, stop and ask the human.
- Keep `$out`; it is the source for step 3.

Check: spec check 3 (`0` and `0`: no leftover `cf-smoke-gh-*` branch or open PR).

## Step 3 — record fixtures from the probe lines

Files: `tests/fixtures/gh/err_pr_exists.txt`, `tests/fixtures/gh/pr_create_ok.txt`,
`tests/fixtures/gh/README.md`.

- `pr_create_ok.txt` ← `gh_pr_create` stdout with `\n` unescaped (one URL line,
  trailing newline as gh printed it).
- `err_pr_exists.txt` ← `gh_pr_exists` stderr unescaped, verbatim.
  Extract with e.g.
  `grep '^SMOKE PROBE gh_pr_exists' "$out" | sed 's/^.* stderr=//' | sed 's/\\n/\n/g'`
  (`printf` for the trailing newline). Confirm no token text in either file.
- README rows for both files: Status `recorded <today> (T-0039 smoke)`;
  command cell: `` `gh pr create --draft --base=main --head=<head> --title=... --body-file=-` on code-factory-smoke (stdout) `` and,
  for err, the same command run a second time `(stderr, exit <n>)` with the
  observed `<n>`. Leave the intro paragraph as is.

Check: spec checks 4, 5, 6.

## Step 4 — point unit/contract tests at the recorded URLs

Files: `tests/test_github_client.py`, `tests/test_ports_contract.py`.

- `tests/test_github_client.py`: `CREATED_URL` = the URL in the recorded
  `pr_create_ok.txt`. Tests asserting `raised.value.url == CREATED_URL` on
  `err_pr_exists.txt` need the URL in the err fixture; it equals URL A, which
  is also the `pr_create_ok.txt` URL, so one constant works. If they differ,
  add `EXISTING_URL` for the err-fixture asserts.
- `tests/test_ports_contract.py`: `OPEN_PR_URL` = the URL in
  `err_pr_exists.txt`. Keep `CLOSED_PR_URL`/`UNKNOWN_PR_URL` distinct from it
  (use other PR numbers on the same smoke repo or leave `o/r` ones; they only
  need to differ). If observed exit code ≠ 1, change the `exit_code=1` on the
  `pr create` route (line ~400) and in `test_create_draft_pr_reports_an_existing_pull_request`
  to the observed code.

Check: `uv run pytest tests/test_github_client.py tests/test_ports_contract.py -q` → all pass.

## Step 5 — resolve the debt item and fix the docs pointer

Files: `docs/tech_debt/active/2026-11-06-gh-telegram-live-smoke-deferred.md` →
`docs/tech_debt/resolved/`, `docs/HOW_TO_DEVELOP.md`.

- `git mv` the file to `docs/tech_debt/resolved/`. Set `Status: resolved`;
  add `Resolved in: T-0039 commit "test(gh): record live gh draft-PR smoke and resolve probe debt"`
  (repo convention, see other files in `resolved/`). Keep `Severity`/`Effort` labels.
- Append `## Update <today> (T-0039)`: probe 2 text + `exit <n>`; probe 3
  stdout is one URL line; closed PR does not block a new create; probe 4
  `find_pr` returns the newest; fixtures now recorded; probe 7 stays covered by
  `tests/test_smoke_telegram.py`, not re-run here.
- `docs/HOW_TO_DEVELOP.md` line ~70: keep the sentence about daemon start,
  token isolation and live alert (this task did not run those), but drop the
  pointer to the resolved debt item, e.g. end the sentence after «ещё не прогнаны.»

Check: spec check 7 (`1`); `make debt.list` shows the item under `## resolved`.

## Step 6 — gate and commit

- `make verify` → exits 0, pytest line `passed`, no `failed`/`error` (spec check 8).
- One commit: `test(gh): record live gh draft-PR smoke and resolve probe debt`
  with the attribution trailer (message must match the `Resolved in:` line).
- Re-run spec checks 1-8 in order.

## Rollback

All changes are test, fixture and doc files: `git revert <sha>`. Live side
effects are limited to `cf-smoke-gh-*` branches/PRs on the throwaway repo;
`clean_up` closes the PRs and deletes the branch; if cleanup prints
`SMOKE CLEANUP ... failed`, close/delete by hand with `gh pr close` and
`git push origin --delete`.
