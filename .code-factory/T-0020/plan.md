# T-0020 plan: redact secrets in alert text

Spec: `.code-factory/T-0020/spec.md`. All design choices are fixed there; this plan only orders them.

Why the shape: `alerts` and `watchdog` are pure modules (import-linter ARCH-02 plus
"watchdog composes nothing"), and both contracts break if `alerts` imports `process`
(I checked this in discuss). So `redact` moves to a new pure module, and the secret list
reaches the watchdog as data from `cli`.

## Step 1: move `redact` into a pure module

Files: `src/code_factory/redaction.py` (new), `src/code_factory/process.py`, `pyproject.toml`.

- New `redaction.py` holds `REDACTED = "***"` and `redact(text, secrets: Iterable[str]) -> str`,
  moved verbatim from `process.py` (same body: longest first, empty skipped).
- `process.py`: delete both definitions and add `from code_factory.redaction import REDACTED, redact`.
  `process.py` has no `__all__` and mypy strict forbids implicit re-exports, so use
  `from code_factory.redaction import REDACTED as REDACTED, redact as redact`. The existing importers
  (`tick.py`, `clients/telegram.py`, `stages/command.py`) keep importing from `process` unchanged.
- `pyproject.toml`: add `"code_factory.redaction",` to the ARCH-02 `source_modules` list between `code_factory.ports` and `code_factory.render` (the list is alphabetical).

Check: `uv run lint-imports 2>&1 | tail -1` -> `Contracts: 14 kept, 0 broken.`; `grep -c "code_factory.redaction" pyproject.toml` -> ≥1;
`uv run pytest tests -q -k "redact" 2>&1 | tail -1` -> passes (existing redaction tests are untouched).

## Step 2: redact in `render_alert` and thread `secrets` through `deliver`

Files: `src/code_factory/alerts.py`, `tests/test_alerts.py`.

- `from collections.abc import Sequence`; `from code_factory.redaction import redact`.
- `render_alert(alert: Alert, secrets: Sequence[str]) -> str`:
  `raw_subject = redact(alert.subject, secrets)`, `raw_evidence = redact(alert.evidence, secrets)`;
  if either differs from the original, `logger.info("alert redacted", extra={"alert_key": alert.key})`
  (once per alert, key only). Then `_one_line` and `_clipped_logged` exactly as now, on the redacted text.
  Keep the decision in one small helper (`_redacted(alert, secrets) -> tuple[str, str]`) so `render_alert` still reads as format-only.
- `deliver(alerts, channel, ledger, now, max_attempts, *, secrets: Sequence[str])` -> pass to
  `_deliver_locked(..., secrets)` -> `channel.send(render_alert(alert, secrets))`. `_report_undeliverable` is unchanged (it never renders).
- `tests/test_alerts.py`: update every existing `render_alert(x)` to `render_alert(x, ())` and every
  `deliver(...)` to add `secrets=()` (21 call sites, mechanical). Add:
  - `test_a_secret_in_the_evidence_is_redacted_before_sending`: `secret = "ghp_" + "a" * 20`;
    `deliver([alert(evidence=f"see {secret} here")], fake, ledger_in(tmp_path), NOW, MAX_ATTEMPTS, secrets=(secret,))`;
    assert `secret not in fake.sent[0]` and `"see *** here" in fake.sent[0]`.
  - `test_a_secret_cut_by_the_clip_leaves_no_prefix`: same secret; evidence `"x" * (MAX_DETAIL_CHARS - 10) + secret`;
    `text = render_alert(alert(evidence=evidence), (secret,))`; assert `secret[:8] not in text`.
  - `test_a_secret_in_the_subject_is_redacted`: `render_alert(alert(subject=f"t-1 {secret}"), (secret,)).splitlines()[0] == "t-1 ***"`.
  - `test_redaction_is_logged_with_the_key_only` (caplog INFO): one record with message `"alert redacted"`, `alert_key == "k1"`, and `secret not in caplog.text`.

Check: `uv run pytest tests/test_alerts.py -q 2>&1 | tail -1` -> `N passed`;
acceptance 1 (`uv run python -c "...render_alert(Alert(...), ('ghp_abcdefgh12345678',))"`) prints `T-1 ***` / `leak *** end`.

## Step 3: watchdog carries secrets from the environment

Files: `src/code_factory/watchdog.py`, `src/code_factory/cli.py`, `tests/factories.py`, `tests/test_watchdog.py`.

- `WatchdogCollaborators` gains required field `secrets: tuple[str, ...]` (last field).
- `Watchdog.run`: `deliver(..., max_attempts, secrets=self._collaborators.secrets)`.
- `cli.default_watchdog_collaborators`: add `secrets=secret_values(environ)`; extend the existing `from code_factory.process import ProcessError, run_attached` with `secret_values`.
- `tests/factories.watchdog_collaborators`: new param `secrets: tuple[str, ...] = ()`, forwarded.
- Any other direct `WatchdogCollaborators(...)` construction in tests: add `secrets=()` (grep finds them; mypy flags any miss).
- `tests/test_watchdog.py`: add
  - `test_a_secret_in_questions_md_never_reaches_the_sent_text`: as `test_a_blocked_task_alerts_with_the_questions_text`,
    but `token = "tok-" + "z" * 24`, `store.write_questions("T-0001", f"Is {token} the right key?")`, and build
    `Watchdog(store, watchdog_collaborators(fake, secrets=(token,)), AlertLedger(store.tasks_dir / ALERTS_LEDGER_FILE), lambda: FIXED_NOW).run()`.
    Assert `fake.sent` is non-empty, `all(token not in text for text in fake.sent)`, and `"Is *** the right key?" in fake.sent[0]`.
  - `test_default_collaborators_carry_env_secret_values`: `default_watchdog_collaborators({"X_TOKEN": "tok-123456789", "PATH": "/bin"}, tmp_path).secrets == ("tok-123456789",)`.
    (`T3Client.from_environ` needs no keys, so this constructs offline.)

Check: acceptance 2 (the five named tests) -> `5 passed`.

## Step 4: resolve the debt item

Files: `docs/tech_debt/active/2026-11-11-alert-text-is-unredacted-agent-output.md` -> `docs/tech_debt/resolved/...`, `docs/tech_debt/INDEX.md`.

- `git mv` the file to `resolved/`; set `Status: resolved`; add `Resolved in: commit "fix(alerts): redact env secrets from alert text before sending"` (same convention as other resolved items, since the sha isn't known before the commit).
- In INDEX, remove the `active/...` row and add `- [must] [Alert text carries agent-written text to Telegram unredacted](resolved/2026-11-11-alert-text-is-unredacted-agent-output.md)` under Resolved.

Check: acceptance 5 -> `1`; acceptance 6 -> `1`.

## Step 5: gate and commit

- `make verify; echo "exit=$?"` -> `exit=0` (acceptance 7; baseline on main was 2438 passed, exit=0).
- One commit (one concern): `fix(alerts): redact env secrets from alert text before sending`, with the
  attribution trailer. Contents: steps 1-4 plus `.code-factory/T-0020/`.

Rollback: one revert of that commit. No task-state or git-state behaviour changes.

## Acceptance coverage

| Check | Step |
|---|---|
| 1 render_alert one-liner | 2 |
| 2 five named tests | 2, 3 |
| 3 lint-imports 0 BROKEN | 1 |
| 4 redaction in pyproject | 1 |
| 5 debt file resolved | 4 |
| 6 INDEX row | 4 |
| 7 make verify | 5 |
