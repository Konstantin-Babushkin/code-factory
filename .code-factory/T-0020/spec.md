# T-0020 spec: redact secrets in alert text before it goes to Telegram

Source: docs/tech_debt/active/2026-11-11-alert-text-is-unredacted-agent-output.md

## Goal

Every alert the watchdog sends (via `deliver` → `channel.send(render_alert(...))`)
has env secret values replaced with `***` in both the subject and the evidence,
**before** whitespace collapse and clipping, so a secret an agent echoes into
`questions.md`, a task's `last_error`, or an unreadable-task message never
reaches the operator chat, not even as a clipped prefix.

## Grounding (read, not assumed)

- `src/code_factory/alerts.py:render_alert` collapses whitespace and clips subject
  (200) and evidence (300); no redaction.
- `src/code_factory/watchdog_checks.py:_evidence` feeds `questions.md` text and
  `task.last_error` into `Alert.evidence`; `_unreadable_alert` feeds the load error
  message.
- `src/code_factory/process.py` holds `redact(text, secrets)`, `REDACTED = "***"`,
  `secret_values(environ)`.
- Import-linter contract ARCH-02 lists `code_factory.alerts` and
  `code_factory.watchdog` as pure (no `subprocess`, checked transitively), and the
  "watchdog composes nothing" contract (L19/L03) forbids `watchdog → process`.
  Checked: adding `from code_factory.process import redact` to `alerts.py` breaks
  both contracts. So `alerts.py` cannot import from `process.py`.

## Design (decided here; implementer follows it)

1. New pure module `src/code_factory/redaction.py` holding `REDACTED` and
   `redact(text, secrets)` moved verbatim from `process.py`. `process.py` imports
   both from it (so existing `from code_factory.process import redact` callers keep
   working, no other call site changes). Add `code_factory.redaction` to the ARCH-02
   pure-module list in `pyproject.toml`. `secret_values` stays in `process.py`.
2. `render_alert(alert: Alert, secrets: Sequence[str]) -> str` — second positional
   parameter, required. It applies `redact(..., secrets)` to subject and evidence
   first, then `_one_line`, then clipping (order matters: clipping first could leave
   a secret prefix visible).
3. `deliver(..., max_attempts, *, secrets: Sequence[str])` — required keyword-only;
   passes `secrets` to `render_alert`. No default (no silent fallback). Update every
   existing caller/test.
4. `WatchdogCollaborators` gains a required field `secrets: tuple[str, ...]`;
   `Watchdog.run` passes it to `deliver`. `cli.default_watchdog_collaborators` sets
   `secrets=secret_values(environ)`. `tests/factories.watchdog_collaborators` takes
   an optional `secrets: tuple[str, ...] = ()` and forwards it.
5. Log line: when redaction changed the text, `render_alert` logs at info
   `"alert redacted"` with `extra={"alert_key": alert.key}` only (never text or
   lengths of the secret).
6. Debt item: set `Status: resolved`, add `Resolved in: <sha>`, `git mv` to
   `docs/tech_debt/resolved/`, move the INDEX row to the Resolved section — same
   commit as the fix.

Tests to add (exact names, used by acceptance checks):

- `tests/test_alerts.py::test_a_secret_in_the_evidence_is_redacted_before_sending`
  — `deliver` with a `FakeNotifier`, evidence containing the secret, `secrets=(secret,)`;
  sent text contains `***` and not the secret.
- `tests/test_alerts.py::test_a_secret_cut_by_the_clip_leaves_no_prefix` — evidence
  is `"x" * (MAX_DETAIL_CHARS - 10) + secret` with a 20+ char secret; rendered text
  does not contain `secret[:8]`.
- `tests/test_alerts.py::test_a_secret_in_the_subject_is_redacted`.
- `tests/test_watchdog.py::test_a_secret_in_questions_md_never_reaches_the_sent_text`
  — a blocked task whose `questions.md` holds a token-shaped value, watchdog run with
  `watchdog_collaborators(notifier=FakeNotifier(), secrets=(value,))`; no sent text
  contains the value, one contains `***`.
- `tests/test_watchdog.py::test_default_collaborators_carry_env_secret_values` —
  `default_watchdog_collaborators({"X_TOKEN": "tok-123456789"}, tmp_path).secrets`
  contains `"tok-123456789"`.

## Non-goals

- Widening what counts as a secret (other env-name suffixes, gh config tokens,
  repr/URL-encoded forms, short-value handling): tracked in
  `docs/tech_debt/active/2026-11-09-redaction-env-only-substring-only.md`.
- Changing clip limits, the alert key/digest, ledger format, or the Telegram client.
- Redacting at the source (`questions.md`, `task.yaml`): the file contents stay as written.

## Acceptance checks

1. `uv run python -c "from code_factory.alerts import Alert, render_alert; print(render_alert(Alert(key='k', subject='T-1 ghp_abcdefgh12345678', evidence='leak ghp_abcdefgh12345678 end'), ('ghp_abcdefgh12345678',)))"` -> expected: exactly two lines, `T-1 ***` then `leak *** end`.
2. `uv run pytest "tests/test_alerts.py::test_a_secret_in_the_evidence_is_redacted_before_sending" "tests/test_alerts.py::test_a_secret_cut_by_the_clip_leaves_no_prefix" "tests/test_alerts.py::test_a_secret_in_the_subject_is_redacted" "tests/test_watchdog.py::test_a_secret_in_questions_md_never_reaches_the_sent_text" "tests/test_watchdog.py::test_default_collaborators_carry_env_secret_values" -q 2>&1 | tail -1` -> expected: line starts with `5 passed`.
3. `uv run lint-imports 2>&1 | grep -c "BROKEN"` -> expected: `0`.
4. `grep -c "code_factory.redaction" pyproject.toml` -> expected: `1` or more.
5. `test -f docs/tech_debt/resolved/2026-11-11-alert-text-is-unredacted-agent-output.md && test ! -e docs/tech_debt/active/2026-11-11-alert-text-is-unredacted-agent-output.md && grep -c "^Status: resolved" docs/tech_debt/resolved/2026-11-11-alert-text-is-unredacted-agent-output.md` -> expected: `1`.
6. `grep -c "resolved/2026-11-11-alert-text-is-unredacted-agent-output.md" docs/tech_debt/INDEX.md` -> expected: `1`.
7. `make verify; echo "exit=$?"` -> expected: last line `exit=0`.

## Open questions

None blocking.
