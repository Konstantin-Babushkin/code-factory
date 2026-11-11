---
phase: 04
slug: watchdog-alerts-and-debt-feeder
status: verified
threats_open: 0
asvs_level: 1
created: 2026-11-11
---

# Phase 04 — Security

> Per-phase security contract: threat register, accepted risks, and audit trail.

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| watchdog -> Telegram Bot API | alert text leaves the container; the bot token is in the request URL | alert text, bot token |
| task store files -> watchdog | task.yaml, journal, questions.md, alerts.jsonl may be torn, hand-edited or agent-written | task state, agent-written text |
| watchdog -> logs | log lines leave the process into container logs | alert keys, counts |
| watchdog -> tick subprocess | the watchdog starts a runner process that writes task state | process env, argv |
| watchdog -> t3 CLI | t3 output and errors are untrusted vendor text | error detail |
| tick -> day_spend.json -> watchdog | a runner-written file read by another process | spend totals |
| target repo backlog -> agent brief | debt item text from the target's base branch becomes an agent prompt input | prompt text |
| tick -> git | file paths and refs reach git argv | refs, paths |
| container secrets -> processes | the Telegram token is mounted at /run/secrets and sourced from the root .env (L27) | bot token |
| daemon -> child processes | the daemon chooses each child's environment | process env |
| entrypoint -> t3 serve -> agents | agents inherit t3 serve's environment | process env |
| operator host -> container | the operator copies a secret and a build into the container | bot token, wheel |

---

## Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation | Status |
|-----------|----------|-----------|----------|-------------|------------|--------|
| T-04-01-01 | Information disclosure | alerts.deliver, ledger, logs | high | mitigate | logs and ledger carry keys, counts and client-redacted clipped errors; `TelegramClient._failure` redacts the token; `test_no_log_or_ledger_line_holds_the_alert_text` | closed |
| T-04-01-02 | Tampering | watchdog writes to the store | high | mitigate | reader-only `StoreView`; `test_watchdog_store_view_has_only_readers`; import contract; `test_a_task_alert_run_writes_only_the_ledger` | closed |
| T-04-01-03 | Denial of service | Telegram outage or rejection | medium | mitigate | per-key failure count, abandon at `max_send_attempts`, no in-run retry loop | closed |
| T-04-01-04 | Tampering | torn or edited alerts.jsonl | low | accept | lenient fold; worst case one duplicate (D-04) | closed |
| T-04-01-05 | Denial of service | oversize alert text | medium | mitigate | subject clipped to 200, evidence to 1000 in `render_alert` | closed |
| T-04-01-06 | Repudiation | concurrent watchdog runs | low | mitigate | exclusive flock around `deliver` | closed |
| T-04-01-07 | Spoofing | alerts sent to the wrong chat | low | accept | destination is operator config; token only from env | closed |
| T-04-01-SC | Tampering | package installs | low | accept | no new dependency | closed |
| T-04-02-01 | Information disclosure | run_tick child env | high | mitigate | `without_alert_token` on the tick child; tracer asserts the child sees no token | closed |
| T-04-02-02 | Elevation of privilege | run_tick argv | medium | mitigate | fixed argv tuple, no shell | closed |
| T-04-02-03 | Denial of service | hung tick child | medium | mitigate | `run_attached` timeout; findings re-checked | closed |
| T-04-02-04 | Tampering | watchdog acting on findings | high | mitigate | actions limited to alert and run_tick; store-unchanged tracer | closed |
| T-04-02-05 | Tampering | torn day_spend.json | low | mitigate | atomic write; reader error logged, day check skipped | closed |
| T-04-02-06 | Information disclosure | t3 error detail in alerts | low | mitigate | T3Client redaction; clipped to 200 | closed |
| T-04-02-07 | Denial of service | probe cost | low | accept | one ping plus bounded `show` calls | closed |
| T-04-02-SC | Tampering | package installs | low | accept | no new dependency | closed |
| T-04-03-01 | Tampering | git argv from paths and refs | medium | mitigate | `_ref` guard, absolute paths rejected, single `<sha>:<path>` argument, no shell | closed |
| T-04-03-02 | Tampering | prompt injection through a debt item | medium | mitigate | reads only at the fetched sha, 20000-char cap, human gates before implement; residual accepted in plan | closed |
| T-04-03-03 | Denial of service | paid-API drain by re-feeding | high | mitigate | `Task.source` one task per path forever; idle-only feed; unreadable dir stops feed; budgets cap spend | closed |
| T-04-03-04 | Denial of service | feeder exception blocks the conveyor | medium | mitigate | `_feed` catch-all logs traceback; AssertionError propagates | closed |
| T-04-03-05 | Information disclosure | item text in logs | low | mitigate | logs carry source, task_id, counts, ranks only | closed |
| T-04-03-SC | Tampering | package installs | low | accept | no new dependency | closed |
| T-04-04-01 | Information disclosure | TELEGRAM_BOT_TOKEN in agent env | high | mitigate | exported only in `start-daemon.sh`; entrypoint never reads it; live UAT 2026-11-11: daemon 1, t3 serve 0, PID 1 0 | closed |
| T-04-04-02 | Information disclosure | token in tick runs | medium | mitigate | tick job env via `without_alert_token`; tracer; live tick child not observed, offline tests only | closed |
| T-04-04-03 | Information disclosure | same-uid read of /run/secrets | medium | accept | L26 D-14 and L27 residual (L10); `.env` mode 600, git-ignored | closed |
| T-04-04-04 | Denial of service | hung tick or watchdog child | medium | mitigate | per-job timeout, separate threads | closed |
| T-04-04-05 | Denial of service | daemon death | medium | transfer | tech debt `2026-11-10-daemon-death-undetected` (HB-01) | closed |
| T-04-04-06 | Tampering | two daemons on one store | low | mitigate | `.daemon.lock` flock; live UAT: second daemon exit 1 | closed |
| T-04-04-07 | Elevation of privilege | job argv | low | mitigate | fixed argv tuples, no shell | closed |
| T-04-04-SC | Tampering | package installs | low | accept | no new dependency or image package | closed |
| T-04-05-01 | Information disclosure | live check commands | medium | mitigate | counts only, never the value; `.env` mode 600, git-ignored (L27 replaced the secrets dir) | closed |
| T-04-05-02 | Information disclosure | docs | low | mitigate | docs name the env var only; no token or chat id value found outside `.env` | closed |
| T-04-05-SC | Tampering | package installs | low | accept | no new dependency | closed |

*Status: open · closed · open — below high threshold (non-blocking)*
*Disposition: mitigate (implementation required) · accept (documented risk) · transfer (third-party)*

---

## Accepted Risks Log

| Risk ID | Threat Ref | Rationale | Accepted By | Date |
|---------|------------|-----------|-------------|------|
| AR-04-01 | T-04-01-04 | at-least-once delivery: a torn ledger line can cause one duplicate message (D-04); see review WR-01 | operator (L26) | 2026-11-10 |
| AR-04-02 | T-04-01-07 | destination is operator-owned config | operator (L26) | 2026-11-10 |
| AR-04-03 | T-04-02-07 | probe is one ping plus at most `max_running` show calls | operator (L26) | 2026-11-10 |
| AR-04-04 | T-04-04-03 | agents run as the same uid and can read mounted secrets and the daemon's `/proc` environ; real boundary needs a separate uid or service (debt `2026-11-11-token-isolation-claims-overstate-scoping`) | operator (L10, L26 D-14, L27) | 2026-11-11 |
| AR-04-05 | T-04-03-02 | prompt-injection residual from merged backlog text; human gates review the spec | operator (L26) | 2026-11-10 |
| AR-04-06 | T-04-01-SC, T-04-02-SC, T-04-03-SC, T-04-04-SC, T-04-05-SC | no new dependency in the phase | operator (L26) | 2026-11-10 |

*Accepted risks do not resurface in future audit runs.*

---

## Unregistered Flags (non-blocking, filed as tech debt)

| Flag | Source | Debt |
|------|--------|------|
| Agent-written text reaches Telegram unredacted | review IN-04 | `docs/tech_debt/active/2026-11-11-alert-text-is-unredacted-agent-output.md` |
| No failure-streak brake in the debt feeder | review WR-07, residual on T-04-03-03 | `docs/tech_debt/active/2026-11-11-debt-feeder-has-no-failure-brake.md` |
| Isolation wording overstates scoping; `/proc/<daemon pid>/environ` missing from the D-14 residual | review CR-01 | `docs/tech_debt/active/2026-11-11-token-isolation-claims-overstate-scoping.md` |
| Host `telegram_token` secret file truncated to 0 bytes during UAT, cause unknown | 04-UAT.md test 3 | none; the secrets dir is removed (L27) |

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-11-11 | 33 | 33 | 0 | gsd-security-auditor (sonnet), ASVS 1, block_on high |

---

## Sign-Off

- [x] All threats have a disposition (mitigate / accept / transfer)
- [x] Accepted risks documented in Accepted Risks Log
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set in frontmatter

**Approval:** verified 2026-11-11
