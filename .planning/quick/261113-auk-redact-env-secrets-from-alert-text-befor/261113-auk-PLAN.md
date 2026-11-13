---
phase: quick-261113-auk
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - src/code_factory/redaction.py
  - src/code_factory/process.py
  - src/code_factory/alerts.py
  - src/code_factory/watchdog.py
  - src/code_factory/cli.py
  - pyproject.toml
  - tests/test_alerts.py
  - tests/test_watchdog.py
  - tests/factories.py
  - docs/tech_debt/active/2026-11-11-alert-text-is-unredacted-agent-output.md
  - docs/tech_debt/resolved/2026-11-11-alert-text-is-unredacted-agent-output.md
  - docs/tech_debt/INDEX.md
  - .code-factory/T-0020/
autonomous: true
requirements: [T-0020]

estimate:
  tokens: 60000
  raw_tokens: 60000
  tasks: 3
  confidence: low

must_haves:
  truths:
    - |-
      Acceptance check 1: `uv run python -c "from code_factory.alerts import Alert, render_alert; print(render_alert(Alert(key='k', subject='T-1 ghp_abcdefgh12345678', evidence='leak ghp_abcdefgh12345678 end'), ('ghp_abcdefgh12345678',)))"` prints exactly two lines, `T-1 ***` then `leak *** end`
    - |-
      Acceptance check 2: `uv run pytest "tests/test_alerts.py::test_a_secret_in_the_evidence_is_redacted_before_sending" "tests/test_alerts.py::test_a_secret_cut_by_the_clip_leaves_no_prefix" "tests/test_alerts.py::test_a_secret_in_the_subject_is_redacted" "tests/test_watchdog.py::test_a_secret_in_questions_md_never_reaches_the_sent_text" "tests/test_watchdog.py::test_default_collaborators_carry_env_secret_values" -q 2>&1 | tail -1` prints a line starting with `5 passed`
    - |-
      Acceptance check 3: `uv run lint-imports 2>&1 | grep -c "BROKEN"` prints `0` (alerts and watchdog stay pure; watchdog never imports process, L19/L03)
    - |-
      Acceptance check 4: `grep -c "code_factory.redaction" pyproject.toml` prints `1` or more (baseline at HEAD 8011a7d: 0)
    - |-
      Acceptance check 5: `test -f docs/tech_debt/resolved/2026-11-11-alert-text-is-unredacted-agent-output.md && test ! -e docs/tech_debt/active/2026-11-11-alert-text-is-unredacted-agent-output.md && grep -c "^Status: resolved" docs/tech_debt/resolved/2026-11-11-alert-text-is-unredacted-agent-output.md` prints `1`
    - |-
      Acceptance check 6: `grep -c "resolved/2026-11-11-alert-text-is-unredacted-agent-output.md" docs/tech_debt/INDEX.md` prints `1` (baseline at HEAD: 0)
    - |-
      Acceptance check 7: `make verify; echo "exit=$?"` ends with `exit=0`
    - "Redaction runs on subject and evidence BEFORE whitespace collapse and clipping, so a secret cut by the 300-char clip leaves no visible prefix (spec Design 2)"
    - "deliver has no default for secrets and WatchdogCollaborators.secrets is a required field: no silent fallback to unredacted text (spec Design 3, 4)"
    - "When redaction changed an alert, one info record 'alert redacted' is logged carrying only alert_key, never the text or secret lengths (spec Design 5)"
    - "The whole change lands as ONE commit `fix(alerts): redact env secrets from alert text before sending` containing steps 1-4 plus .code-factory/T-0020/, ending with the trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, with no .planning/ path staged"
  artifacts:
    - path: "src/code_factory/redaction.py"
      provides: "REDACTED = \"***\" and redact(text, secrets: Iterable[str]) -> str, moved verbatim from process.py"
      contains: "def redact"
    - path: "src/code_factory/process.py"
      provides: "explicit re-export `from code_factory.redaction import REDACTED as REDACTED, redact as redact`; secret_values stays here"
      contains: "from code_factory.redaction import"
    - path: "src/code_factory/alerts.py"
      provides: "render_alert(alert, secrets) redacts then collapses then clips; deliver(..., max_attempts, *, secrets)"
      contains: "def _redacted"
    - path: "src/code_factory/watchdog.py"
      provides: "WatchdogCollaborators.secrets: tuple[str, ...]; Watchdog.run passes it to deliver"
      contains: "secrets: tuple[str, ...]"
    - path: "src/code_factory/cli.py"
      provides: "default_watchdog_collaborators sets secrets=secret_values(environ)"
      contains: "secrets=secret_values(environ)"
    - path: "tests/test_alerts.py"
      provides: "three spec-named redaction tests plus the key-only log test"
      contains: "test_a_secret_cut_by_the_clip_leaves_no_prefix"
    - path: "tests/test_watchdog.py"
      provides: "questions.md end-to-end redaction test and env-secret collaborator test"
      contains: "test_a_secret_in_questions_md_never_reaches_the_sent_text"
    - path: "docs/tech_debt/resolved/2026-11-11-alert-text-is-unredacted-agent-output.md"
      provides: "resolved debt item (git mv from active/)"
      contains: "Status: resolved"
  key_links:
    - from: "src/code_factory/alerts.py"
      to: "src/code_factory/redaction.py"
      via: "from code_factory.redaction import redact (NOT from process: that breaks ARCH-02 and the watchdog-composes-nothing contract)"
      pattern: "from code_factory.redaction import redact"
    - from: "src/code_factory/watchdog.py Watchdog.run"
      to: "src/code_factory/alerts.py deliver"
      via: "secrets=self._collaborators.secrets keyword"
      pattern: "secrets=self._collaborators.secrets"
    - from: "src/code_factory/cli.py default_watchdog_collaborators"
      to: "src/code_factory/process.py secret_values"
      via: "secrets=secret_values(environ)"
      pattern: "secret_values\\(environ\\)"
    - from: "pyproject.toml ARCH-02 source_modules"
      to: "src/code_factory/redaction.py"
      via: "\"code_factory.redaction\", between code_factory.ports and code_factory.render"
      pattern: "code_factory.redaction"
---

<objective>
Redact env secret values from every alert the watchdog sends to Telegram, in subject and evidence, before whitespace collapse and clipping (T-0020). Transcribes the APPROVED human-gated plan `.code-factory/T-0020/plan.md` (steps 1-5) and the APPROVED spec `.code-factory/T-0020/spec.md` (Design 1-6) faithfully. Do not redesign, rename, widen what counts as a secret, or add features.

Purpose: an agent that echoes a secret into `questions.md`, a task's `last_error`, or an unreadable-task message must never put it into operator chat history, not even as a clipped prefix.
Output: new pure module `src/code_factory/redaction.py`, redacting `render_alert`/`deliver`, watchdog collaborators carrying env secrets, five spec-named tests plus one log test, the debt item resolved, ONE commit.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@CLAUDE.md
@docs/CODING_VALUES.md
@.code-factory/T-0020/spec.md
@.code-factory/T-0020/plan.md
@src/code_factory/alerts.py
@docs/tech_debt/active/2026-11-11-alert-text-is-unredacted-agent-output.md

<interfaces>
Facts extracted at planning time (HEAD 8011a7d, branch cf/T-0020-2026-11-11-alert-text-is-unredacted-agen). Use these; do not re-explore.

src/code_factory/process.py
- line 12: `REDACTED = "***"`; line 164: `def redact(text: str, secrets: Iterable[str]) -> str` (sorts non-empty secrets longest first, replaces each with REDACTED).
- line 170: `def secret_values(environ: Mapping[str, str]) -> tuple[str, ...]` (env names ending in _TOKEN/_KEY/_SECRET/_PASSWORD, non-empty, sorted by name). It STAYS in process.py.
- `failure_detail` (line 178) still calls `redact` and uses `Iterable`, so keep the `Iterable` import.
- Importers of `redact` from process: `src/code_factory/tick.py:53`, `src/code_factory/clients/telegram.py:14`. They stay unchanged. Nothing outside process.py uses REDACTED today; re-export it anyway (plan step 1).

src/code_factory/alerts.py (current)
- `render_alert(alert: Alert) -> str`: `subject = _clipped_logged(_one_line(alert.subject), MAX_SUBJECT_CHARS, alert.key)`, same for evidence with MAX_DETAIL_CHARS (300); then `position` (stage + status) prefix, returns `f"{subject}\n{detail}"`.
- `deliver(alerts, channel, ledger, now, max_attempts) -> DeliveryReport` -> `_deliver_locked(alerts, channel, ledger, now, max_attempts)` -> `channel.send(render_alert(alert))`. `_report_undeliverable` never renders.
- logger is `logging.getLogger(__name__)`; existing log calls use `extra={"alert_key": alert.key, ...}`.

src/code_factory/watchdog.py
- `@dataclass(frozen=True) class WatchdogCollaborators` fields: `notifier_for`, `run_tick`, `ide`, `free_disk_mb`.
- `Watchdog.run` calls `deliver(alerts_to_send(...), self._collaborators.notifier_for(config), self._ledger, snapshot.now, max_attempts)`.

src/code_factory/cli.py
- line 50: `from code_factory.process import ProcessError, run_attached`.
- line 658: `default_watchdog_collaborators(environ: Mapping[str, str], tasks_dir: Path) -> WatchdogCollaborators`; the only src construction of WatchdogCollaborators (line 680), with `notifier_for=`, `run_tick=`, `ide=T3Client.from_environ(environ, token_file=tasks_dir / T3_TOKEN_FILE)`, `free_disk_mb=`.

tests/factories.py
- line 155: `watchdog_collaborators(notifier=None, run_tick=None, ide=None, free_disk_mb=lambda _path: PLENTY_OF_DISK_MB)` builds `WatchdogCollaborators(...)`; the ONLY test construction of that dataclass (grep confirmed). tests/test_watchdog.py `offline()` uses `dataclasses.replace`, which keeps `secrets`.

tests/test_alerts.py
- imports ELLIPSIS, MAX_DETAIL_CHARS, MAX_SUBJECT_CHARS, Alert, AlertLedger, NoNotifier, clip, deliver, render_alert; helpers `alert(key="k1", evidence="evidence", subject="t-1 title")` (stage="plan", so line 2 renders `plan: <evidence>`), `ledger_in(tmp_path)`, constants `NOW`, `MAX_ATTEMPTS = 5`.
- 21 call sites of `render_alert(...)` / `deliver(...)`. Log-test pattern to mirror: `test_truncation_is_logged_with_lengths_only` (`[record] = [r for r in caplog.records if r.getMessage() == "..."]`, `vars(record)["alert_key"] == "k1"`).

tests/test_watchdog.py
- helpers: `fresh_store(tmp_path)` (alerting store, last tick at FIXED_NOW), `seed_task`, `make_task`, `Status`, `FakeNotifier`, `AlertLedger`, `ALERTS_LEDGER_FILE`, `FIXED_NOW`, `watchdog_collaborators`, `Watchdog`, `default_watchdog_collaborators` are already imported.
- model test to copy: `test_a_blocked_task_alerts_with_the_questions_text` (line 342): `seed_task(store, make_task(Status.BLOCKED, stage="discuss", resume_status=Status.RUNNING))`, `store.write_questions("T-0001", ...)`.
- `default_watchdog_collaborators({}, Path("/unused"))` already constructs offline in existing tests (T3Client.from_environ needs no keys).

pyproject.toml ARCH-02 (line 106) `source_modules`: models, lifecycle, alerts, debt_feeder, health, pipeline, ports, render, reports, ... Insert `"code_factory.redaction",` between `"code_factory.ports",` and `"code_factory.render",`.

Baselines at HEAD: `uv run lint-imports | tail -1` = `Contracts: 14 kept, 0 broken.`; acceptance 4 prints 0; acceptance 6 prints 0; resolved debt file absent. `-k redact` selects tests only in test_git_client, test_init, test_process, test_stage_command (none in test_watchdog). No git hooks installed (core.hooksPath unset, no non-sample hooks). make verify on main: 2438 passed, exit=0, takes about 4-5 minutes.
</interfaces>

<source_audit>
| Source | Item | Covered by |
|---|---|---|
| GOAL | Every watchdog alert has env secrets replaced with *** in subject and evidence before collapse and clip | Task 1, Task 2 |
| REQ | T-0020 | Tasks 1-3 |
| CONTEXT (spec Design 1 / plan step 1) | redaction.py pure module, process.py re-export, ARCH-02 entry | Task 1 |
| CONTEXT (spec Design 2, 3, 5 / plan step 2) | render_alert(alert, secrets) order, deliver keyword-only secrets, "alert redacted" log | Task 1 |
| CONTEXT (spec Design 4 / plan step 3) | WatchdogCollaborators.secrets, Watchdog.run, cli default, factories param | Task 2 |
| CONTEXT (spec Design 6 / plan step 4) | debt item resolved, git mv, INDEX row moved | Task 3 |
| CONTEXT (plan step 5) | make verify gate, one commit with .code-factory/T-0020/ | Task 3 |
| RESEARCH | none (no research phase) | n/a |
| Excluded (spec Non-goals) | widening secret detection, clip limits, key/ledger/Telegram client, redacting at source | not planned |
</source_audit>
</context>

<tasks>

<task type="tracer" tdd="true">
  <name>Task 1 (plan steps 1+2): redact module and redacting alert send path, Alert -> deliver -> render_alert -> channel.send</name>
  <files>src/code_factory/redaction.py, src/code_factory/process.py, pyproject.toml, src/code_factory/alerts.py, tests/test_alerts.py</files>
  <behavior>
    - test_a_secret_in_the_evidence_is_redacted_before_sending: secret = "ghp_" + "a" * 20; fake = FakeNotifier(); deliver([alert(evidence=f"see {secret} here")], fake, ledger_in(tmp_path), NOW, MAX_ATTEMPTS, secrets=(secret,)); assert secret not in fake.sent[0] and "see *** here" in fake.sent[0]
    - test_a_secret_cut_by_the_clip_leaves_no_prefix: same secret; evidence = "x" * (MAX_DETAIL_CHARS - 10) + secret; text = render_alert(alert(evidence=evidence), (secret,)); assert secret[:8] not in text
    - test_a_secret_in_the_subject_is_redacted: render_alert(alert(subject=f"t-1 {secret}"), (secret,)).splitlines()[0] == "t-1 ***"
    - test_redaction_is_logged_with_the_key_only (caplog at INFO, same secret, via deliver or render_alert): exactly one record whose getMessage() is "alert redacted", vars(record)["alert_key"] == "k1", and secret not in caplog.text
  </behavior>
  <action>
Implements spec Design 1, 2, 3 (alerts side) and 5; plan steps 1 and 2. Do NOT commit in this task (the single commit happens in Task 3).

Step 1, move redact into a pure module (spec Design 1):
- Create src/code_factory/redaction.py holding REDACTED = "***" and redact(text: str, secrets: Iterable[str]) -> str, moved VERBATIM from src/code_factory/process.py (same body: non-empty secrets, longest first, replace with REDACTED). Import Iterable from collections.abc. No docstrings, no comments.
- In src/code_factory/process.py delete both definitions and add the explicit re-export `from code_factory.redaction import REDACTED as REDACTED, redact as redact` (process.py has no __all__ and mypy strict forbids implicit re-exports). Keep secret_values and failure_detail where they are; keep the Iterable import (failure_detail uses it). Do not touch tick.py, clients/telegram.py or stages/command.py: they keep importing from process.
- In pyproject.toml add "code_factory.redaction", to the ARCH-02 source_modules list between "code_factory.ports", and "code_factory.render",.

Step 2, RED first (tdd_mode): add the four tests from the behavior block to tests/test_alerts.py, then run them and observe them fail (a TypeError on the new secrets parameter counts as RED evidence; record it for the SUMMARY). Do not commit the RED state.

Step 2, GREEN (spec Design 2, 3, 5):
- In src/code_factory/alerts.py import Sequence from collections.abc and `from code_factory.redaction import redact`. NEVER import from code_factory.process here: that breaks ARCH-02 (subprocess transitively) and the watchdog-composes-nothing contract (L19/L03), as checked in the spec.
- Add a small helper _redacted(alert: Alert, secrets: Sequence[str]) -> tuple[str, str] that returns redact(alert.subject, secrets) and redact(alert.evidence, secrets), and if either differs from the original logs logger.info("alert redacted", extra={"alert_key": alert.key}) once per alert (key only: never the text, never secret lengths).
- Change render_alert to render_alert(alert: Alert, secrets: Sequence[str]) -> str (second positional, required, no default). It calls _redacted first, then applies _one_line and _clipped_logged to the redacted subject and evidence exactly as today. Order is redact, then collapse, then clip: clipping first could leave a secret prefix visible.
- Change deliver to deliver(alerts, channel, ledger, now, max_attempts, *, secrets: Sequence[str]) with no default (no silent fallback); pass secrets to _deliver_locked(..., secrets), which calls channel.send(render_alert(alert, secrets)). _report_undeliverable is unchanged (it never renders).
- In tests/test_alerts.py update every existing render_alert(x) call to render_alert(x, ()) and every existing deliver(...) call to add secrets=() (21 call sites, mechanical; do not change their assertions).

Mid-state note: after this task src/code_factory/watchdog.py still calls deliver without secrets, so mypy and tests/test_watchdog.py fail until Task 2. That is expected; verify this task with the scoped commands below, not make verify.
  </action>
  <verify>
    <automated>uv run python -c "from code_factory.alerts import Alert, render_alert; print(render_alert(Alert(key='k', subject='T-1 ghp_abcdefgh12345678', evidence='leak ghp_abcdefgh12345678 end'), ('ghp_abcdefgh12345678',)))" | diff - <(printf 'T-1 ***\nleak *** end\n') && echo ACCEPT1_OK</automated>
    <automated>uv run pytest tests/test_alerts.py -q 2>&1 | tail -1</automated>
    <automated>uv run pytest tests -q -k "redact" 2>&1 | tail -1</automated>
    <automated>uv run lint-imports 2>&1 | tail -1</automated>
    <automated>grep -c "code_factory.redaction" pyproject.toml</automated>
  </verify>
  <done>
- Acceptance 1 one-liner prints exactly `T-1 ***` then `leak *** end` (ACCEPT1_OK printed).
- `uv run pytest tests/test_alerts.py -q` ends with `N passed` and no failures (includes the three spec-named alerts tests and test_redaction_is_logged_with_the_key_only).
- `uv run pytest tests -q -k "redact"` passes (existing redaction tests untouched).
- `uv run lint-imports 2>&1 | tail -1` prints `Contracts: 14 kept, 0 broken.`
- `grep -c "code_factory.redaction" pyproject.toml` prints 1 or more.
- RED evidence for the four new tests recorded for the SUMMARY.
  </done>
</task>

<task type="auto" tdd="true">
  <name>Task 2 (plan step 3): watchdog carries secrets from the environment, questions.md -> Watchdog.run -> deliver -> sent text</name>
  <files>src/code_factory/watchdog.py, src/code_factory/cli.py, tests/factories.py, tests/test_watchdog.py</files>
  <behavior>
    - test_a_secret_in_questions_md_never_reaches_the_sent_text: store = fresh_store(tmp_path); seed_task(store, make_task(Status.BLOCKED, stage="discuss", resume_status=Status.RUNNING)); token = "tok-" + "z" * 24; store.write_questions("T-0001", f"Is {token} the right key?"); fake = FakeNotifier(); Watchdog(store, watchdog_collaborators(fake, secrets=(token,)), AlertLedger(store.tasks_dir / ALERTS_LEDGER_FILE), lambda: FIXED_NOW).run(); assert fake.sent is non-empty, all(token not in text for text in fake.sent), and "Is *** the right key?" in fake.sent[0]
    - test_default_collaborators_carry_env_secret_values: default_watchdog_collaborators({"X_TOKEN": "tok-123456789", "PATH": "/bin"}, tmp_path).secrets == ("tok-123456789",)
  </behavior>
  <action>
Implements spec Design 4 (and the watchdog side of Design 3); plan step 3. Do NOT commit in this task.

RED first (tdd_mode): add the two tests from the behavior block to tests/test_watchdog.py, run them, observe them fail (TypeError on the unknown secrets argument or missing attribute counts), record it for the SUMMARY. Do not commit the RED state.

GREEN:
- src/code_factory/watchdog.py: add the required field secrets: tuple[str, ...] as the LAST field of WatchdogCollaborators (no default). In Watchdog.run pass secrets=self._collaborators.secrets as the keyword argument to deliver(..., max_attempts, secrets=...). Do not import code_factory.process or code_factory.redaction in watchdog.py: secrets reach it as data from cli (L19/L03).
- src/code_factory/cli.py: extend the existing line-50 import to `from code_factory.process import ProcessError, run_attached, secret_values` and add secrets=secret_values(environ) to the WatchdogCollaborators(...) construction in default_watchdog_collaborators.
- tests/factories.py: watchdog_collaborators gains a new last parameter secrets: tuple[str, ...] = () and forwards it as secrets=secrets. It is the only test construction of WatchdogCollaborators; if mypy flags any other direct construction, add secrets=() there.
- Existing call sites of watchdog_collaborators stay unchanged (the default is ()).
  </action>
  <verify>
    <automated>uv run pytest "tests/test_alerts.py::test_a_secret_in_the_evidence_is_redacted_before_sending" "tests/test_alerts.py::test_a_secret_cut_by_the_clip_leaves_no_prefix" "tests/test_alerts.py::test_a_secret_in_the_subject_is_redacted" "tests/test_watchdog.py::test_a_secret_in_questions_md_never_reaches_the_sent_text" "tests/test_watchdog.py::test_default_collaborators_carry_env_secret_values" -q 2>&1 | tail -1</automated>
    <automated>uv run pytest tests/test_watchdog.py tests/test_alerts.py tests/test_cli.py -q 2>&1 | tail -1</automated>
    <automated>make typecheck</automated>
    <automated>uv run lint-imports 2>&1 | grep -c "BROKEN"</automated>
  </verify>
  <done>
- Acceptance 2: the five spec-named tests line starts with `5 passed`.
- tests/test_watchdog.py, tests/test_alerts.py and tests/test_cli.py all pass.
- `make typecheck` exits 0 (mypy strict, no missed WatchdogCollaborators construction).
- Acceptance 3: `uv run lint-imports 2>&1 | grep -c "BROKEN"` prints 0.
- RED evidence for the two new tests recorded for the SUMMARY.
  </done>
</task>

<task type="auto">
  <name>Task 3 (plan steps 4+5): resolve the debt item, run the gate, land ONE commit</name>
  <files>docs/tech_debt/active/2026-11-11-alert-text-is-unredacted-agent-output.md, docs/tech_debt/resolved/2026-11-11-alert-text-is-unredacted-agent-output.md, docs/tech_debt/INDEX.md, .code-factory/T-0020/</files>
  <action>
Implements spec Design 6 and plan steps 4 and 5.

Step 4, resolve the debt item (same commit as the fix, per CLAUDE.md):
- git mv docs/tech_debt/active/2026-11-11-alert-text-is-unredacted-agent-output.md docs/tech_debt/resolved/2026-11-11-alert-text-is-unredacted-agent-output.md
- In the moved file change the line `Status: active` to `Status: resolved` and insert directly after it the line `Resolved in: commit "fix(alerts): redact env secrets from alert text before sending"` (same convention as other resolved items, e.g. docs/tech_debt/resolved/2026-11-09-client-untested-error-branches.md line 6, because the sha is not known before the commit). Leave Severity, Effort and the rest of the file unchanged.
- In docs/tech_debt/INDEX.md delete the `## Active` row `- [must] [Alert text carries agent-written text to Telegram unredacted](active/2026-11-11-alert-text-is-unredacted-agent-output.md)` (line 66 at HEAD) and add `- [must] [Alert text carries agent-written text to Telegram unredacted](resolved/2026-11-11-alert-text-is-unredacted-agent-output.md)` as the first row under `## Resolved` (newest first, matching existing order).

Step 5, gate then commit once:
- Run `make verify; echo "exit=$?"` with a Bash timeout of 600000. It must end with exit=0. If ruff format check fails, run `make fmt`, then re-run make verify. If anything else fails, fix it within this plan's files and re-run; never pass --no-verify.
- Stage ONLY explicit paths, never git add -A, git add . or git commit -a: src/code_factory/redaction.py, src/code_factory/process.py, src/code_factory/alerts.py, src/code_factory/watchdog.py, src/code_factory/cli.py, pyproject.toml, tests/test_alerts.py, tests/test_watchdog.py, tests/factories.py, docs/tech_debt/INDEX.md, docs/tech_debt/resolved/2026-11-11-alert-text-is-unredacted-agent-output.md (the git mv already staged the rename; git add the edited resolved file), and the directory .code-factory/T-0020/.
- Before committing, `git diff --cached --name-only | grep -c '^\.planning/'` must print 0 (planning artifacts are committed by the orchestrator, not here).
- Create exactly ONE commit (one concern, CLAUDE.md). Subject line exactly `fix(alerts): redact env secrets from alert text before sending`. Optional short prose body (normal prose, not caveman) saying redact moved to the pure redaction module, render_alert redacts subject and evidence before collapse and clip, and the watchdog gets env secret values from cli. The message MUST end with the trailer line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Pass the message via a file or multiple -m flags; no heredoc file writes. (The orchestrator set this trailer from the session attribution; use it verbatim regardless of the executor model.)
- Rollback path: one `git revert` of that commit. No task-state or git-state behaviour changes.
  </action>
  <verify>
    <automated>test -f docs/tech_debt/resolved/2026-11-11-alert-text-is-unredacted-agent-output.md && test ! -e docs/tech_debt/active/2026-11-11-alert-text-is-unredacted-agent-output.md && grep -c "^Status: resolved" docs/tech_debt/resolved/2026-11-11-alert-text-is-unredacted-agent-output.md</automated>
    <automated>grep -c "resolved/2026-11-11-alert-text-is-unredacted-agent-output.md" docs/tech_debt/INDEX.md</automated>
    <automated>make verify; echo "exit=$?"</automated>
    <automated>MSG=$(git log -1 --format=%B) && FILES=$(git show --name-only --format= HEAD) && test "$(printf '%s\n' "$MSG" | head -1)" = 'fix(alerts): redact env secrets from alert text before sending' && printf '%s\n' "$MSG" | tail -1 | grep -q '^Co-Authored-By: ' && ! printf '%s\n' "$FILES" | grep -q '^\.planning/' && printf '%s\n' "$FILES" | grep -q '^\.code-factory/T-0020/' && echo COMMIT_OK</automated>
  </verify>
  <done>
- Acceptance 5 prints 1; acceptance 6 prints 1.
- Acceptance 7: `make verify; echo "exit=$?"` last line `exit=0`; record the pytest result line (baseline 2438 passed plus the new tests) in the SUMMARY.
- COMMIT_OK printed: HEAD is one new commit on top of 8011a7d with subject `fix(alerts): redact env secrets from alert text before sending`, last message line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, 0 paths under .planning/, 1 or more paths under .code-factory/T-0020/.
- `git status --short` shows no leftover modified tracked files from this plan.
  </done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| agent-written files -> alert text | questions.md, task last_error and load-error messages are agent- or runtime-written and untrusted; they flow into Alert.subject/evidence |
| factory process -> Telegram | rendered alert text leaves the container into operator chat history (persistent, third-party) |
| environment -> watchdog | env secret values cross into the pure watchdog only as data (tuple of strings), never via an import of process |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261113-auk-01 | Information disclosure | alerts.render_alert | high | mitigate | redact(subject/evidence, secrets) runs before _one_line and clip (Task 1); test_a_secret_in_the_evidence_is_redacted_before_sending and test_a_secret_in_the_subject_is_redacted |
| T-261113-auk-02 | Information disclosure | alerts clip of evidence | medium | mitigate | redaction precedes clipping so no secret prefix survives the 300-char cut; test_a_secret_cut_by_the_clip_leaves_no_prefix |
| T-261113-auk-03 | Information disclosure | watchdog questions.md path | high | mitigate | WatchdogCollaborators.secrets required, cli fills it from secret_values(environ), Watchdog.run forwards it (Task 2); test_a_secret_in_questions_md_never_reaches_the_sent_text and test_default_collaborators_carry_env_secret_values |
| T-261113-auk-04 | Information disclosure | "alert redacted" log line | low | mitigate | extra carries alert_key only, never text or secret lengths; test_redaction_is_logged_with_the_key_only asserts the secret is absent from caplog.text |
| T-261113-auk-05 | Tampering | silent fallback to unredacted send | medium | mitigate | deliver secrets is keyword-only with no default and the dataclass field has no default, so mypy strict flags any caller that forgets it |
| T-261113-auk-06 | Information disclosure | secrets not matched by env-suffix/substring rule (repr, URL-encoded, gh config tokens) | medium | accept | spec Non-goal; tracked in docs/tech_debt/active/2026-11-09-redaction-env-only-substring-only.md |
| T-261113-auk-SC | Tampering | npm/pip/cargo installs | high | accept | this plan installs no packages (no new dependencies); gate not triggered |
</threat_model>

<verification>
Run in order from the checkout root after Task 3:
1. Acceptance 1: the render_alert one-liner prints `T-1 ***` then `leak *** end`.
2. Acceptance 2: the five spec-named tests -> `5 passed`.
3. Acceptance 3: `uv run lint-imports 2>&1 | grep -c "BROKEN"` -> 0.
4. Acceptance 4: `grep -c "code_factory.redaction" pyproject.toml` -> 1 or more.
5. Acceptance 5 -> 1. Acceptance 6 -> 1.
6. Acceptance 7: `make verify; echo "exit=$?"` -> `exit=0`.
7. `git log -1 --format=%s` is the single commit subject; `git show --stat HEAD` lists the plan's files plus .code-factory/T-0020/ and nothing under .planning/.
</verification>

<success_criteria>
- All seven spec acceptance checks produce their expected output verbatim.
- No alert text reaching channel.send contains an env secret value, in subject, evidence, or as a clipped prefix.
- alerts and watchdog remain pure (ARCH-02 and watchdog-composes-nothing kept, 14 contracts kept).
- Debt item 2026-11-11-alert-text-is-unredacted-agent-output is in resolved/ with Status: resolved and its INDEX row under Resolved.
- Exactly one commit, `fix(alerts): redact env secrets from alert text before sending`, with the Co-Authored-By trailer, including .code-factory/T-0020/.
</success_criteria>

<output>
Create `.planning/quick/261113-auk-redact-env-secrets-from-alert-text-befor/261113-auk-SUMMARY.md` when done (do not stage or commit it; the orchestrator commits planning artifacts). Include: RED evidence for Tasks 1 and 2, the make verify result line, the commit sha, and whether any tech-debt or idea item was filed (expected: none filed; one resolved).
</output>
