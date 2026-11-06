## Conflict Detection Report

### BLOCKERS (0)

### WARNINGS (2)

[WARNING] Typed-model and YAML dependencies not yet approved
  Found: docs/design/v0.md section 5 specifies "task.yaml (typed model, Pydantic)" and section 9 specifies factory.yaml; docs/architecture/decision_log.md L01 says "Pydantic-style schemas for task files and agent outputs"; AGENTS.md (not ingested) says "Pydantic (or dataclasses)"; docs/CODING_VALUES.md Dependencies says "A new dependency = ask first. Ladder: stdlib -> already-installed -> new". pyproject.toml currently has `dependencies = []`.
  Impact: M1 (models, task_store, config loading) needs typed parsing and a YAML reader. Python stdlib has no YAML parser, and pydantic/pyyaml are not installed or approved. Roadmap work for M1 cannot assume either dependency.
  → Operator decides before M1 planning: approve pydantic and pyyaml (then log as a new Lxx), or use stdlib dataclasses with hand-written validation and change the YAML file format or approve only a YAML library. L01 wording "Pydantic-style" permits dataclasses, so no locked decision is violated either way.

[WARNING] Cross-reference cycle between SPEC documents
  Found: docs/design/v0.md cross_refs docs/architecture/workflow.md, and docs/architecture/workflow.md cross_refs docs/design/v0.md (cycle: v0 -> workflow -> v0).
  Impact: Strict cycle rule says do not synthesize the cyclic set. The reference is a mutual pointer (v0 links its diagrams; workflow declares itself derived from v0 and says v0 wins on conflict), not a content dependency, so ordering is already defined by precedence (v0 = 1, workflow = 2). Both docs were synthesized on that basis; no synthesis loop occurred.
  → Confirm that treating this as a benign mutual link is acceptable, or remove one back-reference and re-run ingest.

### INFO (8)

[INFO] Auto-resolved: workflow.md state machine vs v0 section 6 (v0 wins)
  Note: docs/architecture/workflow.md section 2 diagram differs from docs/design/v0.md section 6 transition table. v0 wins and constraints.md records v0 rules. Differences: (a) blocked shown returning to queued (spec stage) or implementing (impl stage), v0 says operator answer returns to the prior state; (b) awaiting_review reject shown only to implementing, v0 also allows queued if the spec was wrong; (c) cancelled drawn only from queued and via PR-closed, v0 describes cancelled as "operator dropped it" with cancel also offered on failed; retry target for failed is drawn as queued but unspecified in v0; (d) held drawn only from implementing, v0 allows any non-terminal state; (e) running-state retry self-loops omitted. Items (d) and (e) are documented in workflow.md as intentional omissions.

[INFO] Interim verifier differs from stated default
  Note: docs/design/v0.md section 8 says the verifier is a different provider than the implementer by default (Claude implements, Codex verifies), and docs/architecture/overview.md and decision_log.md L10 describe Codex as verifier. v0 section 15 O9 (DEFERRED by operator) sets an interim verifier of a fresh Claude session on a different model; tracked as tech debt 2026-11-06-codex-verifier-deferred. The deferral is explicit and operator-approved, so the interim state is recorded and the default is kept as the target.

[INFO] Stale spike reference in delivery plan
  Note: docs/design/v0.md section 14 M2 says "t3 (spike first, see O7)" but section 15 marks O7 RESOLVED (2026-11-06). The resolved findings are recorded in constraints.md; no t3 spike is pending. O10 (who creates the T3 project, `code-factory init` vs by hand) remains OPEN and affects the M1 `init` command.

[INFO] Worktree path example differs from observed behavior
  Note: docs/design/v0.md section 5 task.yaml example shows `worktree: /abs/path/.claude/worktrees/T-0007`, while section 15 O7 observed T3 worktrees at `~/.t3/worktrees/<project>/<branch>`. The yaml value is an illustrative example; the O7 finding (later, spike-verified) is treated as authoritative for the real path.

[INFO] Task store location: L03 refined by L13
  Note: L03 allows the task store inside or outside the target repo (set by config); L13 sets the default outside the repo (container volume /factory/tasks/<repo>/). Both locked, no contradiction; L13 is the default within L03's configurable space.

[INFO] External client lists differ between CODING_VALUES and v0
  Note: docs/CODING_VALUES.md "External process clients" names `git`, `claude`, `codex`; docs/design/v0.md section 13 defines clients git, t3, github, telegram (agent CLI shapes sit behind the t3 client per L08). Neither is locked beyond L08; v0 module layout (SPEC, higher precedence than DOC) is used for planning. The one-client-per-tool rule applies to both.

[INFO] Decision log has no explicit status field
  Note: docs/architecture/decision_log.md entries L01-L14 carry no Status line; all are treated as locked per the operator's statement and the file header ("Locked decisions"). No LOCKED-vs-LOCKED contradiction detected across L01-L14, and no SPEC or DOC content contradicts a locked decision.

[INFO] No PRD documents and unresolved cross-refs outside the ingest set
  Note: no classified PRDs, so requirements.md has no entries; requirement-like content is in the SPEC (constraints.md) and the M0-M5 plan (context.md). docs/CODING_VALUES.md cross-references AGENTS.md and docs/tech_debt/active/, and v0 references tech-debt items and docs/guides/factory-container.md; these were not ingested. docs/design/v0.md is status DRAFT, so only items citing an Lxx are locked.
