# Manager agent for YOLO mode — design

Status: implemented; amended 2026-11-18. Logged as L49 (L48 is taken). Amendments are
marked "Amended" below; the plan header lists them
(`docs/superpowers/plans/2026-11-18-manager-agent.md`).
Amends L47 (YOLO) and L04 (human gates by default).

## Intent

YOLO (L47) removes every human decision before the PR: nobody judges a spec
or a plan, and an agent that asks a question or says `needs_human` waits for the
operator. The operator wants a stand-in that makes those judgements the way the
operator would, so a YOLO project can run without a reviewer and without
rubber-stamping.

The stand-in is a **manager agent**: it takes the human gates (discuss, plan) and
answers agent `questions`. It is not a second verifier and does not replace
`run_checks`, `ai_review`, `acceptance_run` or the L47 merge rule.

The operator also wants **one T3 thread to talk to**: ask why a decision was
made, see what is escalated, change the manager's guidance.

The operator's reason, in their words: the manager "represents the human" and
must get "values, principles, needs, methods to make realistic judgement". The
design below is built around that, and around the fact that fidelity cannot be
proven, only measured.

## Goals

- Manager resolves discuss/plan gates and `questions` blocks without the human.
- Decisions follow the operator's stated values, not generic model taste.
- Fidelity is measurable before the manager is trusted (shadow mode).
- Every decision is auditable: verdict, reason, cited guidance, guidance version.
- The human can talk to the system in one persistent thread.
- Removing the config returns the project to plain YOLO (L47).

## Non-goals

- Replacing `run_checks`, `ai_review`, `acceptance_run` (the floor stays).
- Deciding the PR merge: stays the L47 runner rule.
- Handling `failed` or `held` tasks: `retry` and `resume` stay with the human.
- Learning automatically. Guidance changes only through a human-approved diff.
- Retrieval or embeddings over precedents. Recent precedents only.

## Anti-goals (failure even if it "works")

- Manager approves on a guess. Unsure means escalate.
- Manager agrees with the implementer because they share a model. Different
  provider or model is mandatory.
- A second writer of task state. The runner stays the only writer of `task.yaml`.
- A reject/answer loop with no human in it.
- Project guidance quietly disabling a safety stop.

## Constraints

- Runner is the only writer of `task.yaml`; the manager acts only through the
  existing `approve` / `reject` / `answer` operations (project invariant).
- Lifecycle and manager rules are pure functions with table tests; I/O sits behind
  intent-named boundaries. New pure modules go in the ARCH-02 list.
- Every manager run is replay-safe: a crash and re-run of the manager job must not start a
  second decision or apply one twice.
- Agent CLI flags and output shapes stop at `clients/t3.py`.
- Decision log lives in the task store, outside the target repo (L13).

## Approaches considered

How the human talks to the manager:

- **A. One manager thread decides everything.** Simple. Context grows across
  tasks, tasks mix, tick and human messages interleave. Rejected.
- **B. Fresh manager run per gate, verifier-style.** Clean and replay-safe, but
  the human has no thread to talk to. Rejected on its own.
- **C. Split (chosen).** Fresh run per decision (B) plus one long-lived **desk**
  thread for the human only. Decisions stay stateless; the desk reads the log.

How guidance reaches the manager:

- **Single `manager_brief.md`.** Rejected: a project copy of generic defaults
  drifts (the same drift L47 records for copied pipelines).
- **Soul, layered (chosen).** Shipped hard-stop floor, then a required global soul
  defined by the human, then an optional project soul. Later wins, except the floor.
  A shipped generic default was dropped: it would give a generic approver.

## Design

### Config

```yaml
yolo: true
manager:
  mode: shadow          # shadow | autonomous; default shadow
  provider: ...         # default: the verifier's provider/model
  model: ...            # must differ from t3's provider/model, same rule as the verifier
```

`manager` without `yolo: true` is a config error. With no `provider`/`model` and no
`verifier:` section, it is a config error too (no silent default). There is no
automatic promotion from shadow to autonomous: the human flips `mode` after reading
`manager report`. No agreement threshold is stored in config.

`mode` is read live on every tick and every `manager run`, like the L47 merge rule, so setting it back to
`shadow` (or removing `manager`) stops the manager on in-flight tasks at once.

### Decision flow (per task)

1. Discuss/plan finish, the task waits at the gate (unchanged).
2. Amended: the manager runs as its own daemon job (`code-factory manager run`), not
   a tick hook, because `Operations` takes the non-blocking tick lock and tick holds
   it, so a manager inside tick would deadlock. The job finds a task waiting at a
   manager-resolved gate, or blocked on `questions`, with no decision logged for it
   (decision id from task, stage and the journal entry that started the visit; a
   resume from a hold keeps the visit and so the id). It starts a fresh
   manager thread on the manager's provider and model, as a session thread the
   way the verifier does (own branch off the task branch, so spec and plan files
   are readable).
3. The manager reports a typed verdict (pydantic):
   - `verdict`: `approve | reject | answer | escalate`
   - `reason`: str
   - `clauses`: list of cited soul clauses (min 1 unless `escalate`)
   - `reject_notes`: required for `reject`
   - `answer_text`: required for `answer`
4. Runner validates the verdict with a pure function. It forces `escalate` when:
   no clause is cited, the blocked outcome is `needs_human`, or the stage already
   has 3 applied (autonomous) manager rejects and answers combined, counted from
   the decision log with no extra state (constant, not a knob). Shadow decisions
   are never applied and do not count toward the cap.

   `reject` behaves like a human reject without respec: the stage keeps its
   default `on_reject` target (plan back to the stage the default pipeline names).
   The YOLO loader therefore keeps `on_reject` on manager-resolved gates and
   strips it only when no manager is configured. The manager cannot request
   respec; that stays a human `reject --respec`.

   `questions` are answered at any stage, not only discuss/plan. The manager
   session branches off the task branch, so it sees the worktree and diff. The
   runner tells `questions` from `needs_human` from the journal's last stage-done
   outcome. Amended: the journal did not carry it, so `JournalEntry` gains typed
   `event` and `outcome` fields (the runner also uses them to tell approve from
   reject in a human outcome).
5. Runner appends the decision record, then acts:
   - **autonomous:** calls `approve` / `reject` / `answer` with reason
     `manager approve` etc., so the journal shows the actor.
   - **shadow:** logs only. The task keeps waiting for the human. When the human
     later approves or rejects, the runner appends a `human_outcome` record
     linked to the decision. Agreement is computed from these pairs.
   - **escalate:** nothing is applied. The task stays waiting or blocked.

Applying a verdict uses the lifecycle transition check, so a double apply raises
`IllegalTransitionError` and changes nothing.

### Shadow mode, `answer` and agreement

Shadow compares approve/reject only. For `questions`, shadow logs the proposed
answer and the human answers as today; no agreement number for free text.

`manager report` states agreement per verdict, not one blended rate: of the
manager's approvals, how many the human approved; of its rejects, how many the
human rejected. Humans mostly approve, so a blended rate hides a manager that
approves everything. An `escalate` followed by a human approve or reject is
reported on its own line (escalated, then approved N / rejected M) and counts as
neither agreement nor disagreement.

### Soul

Layers, in prompt order:

1. **Floor** (shipped, not editable): `src/code_factory/prompts/manager_floor.md`.
   Hard stops only, always escalate: `needs_human`; destructive git or filesystem
   actions; spec or plan that widens scope beyond the brief; weakening tests or
   acceptance checks; changing a locked decision (Lxx); money, identity, secrets
   paths; schema migrations that need a window; no clause applies or no precedent
   and low confidence.
2. **Global soul** (required, defined by the human): `customizations/soul.md`,
   the human's values, principles, methods for judging a spec or plan, how to
   answer an agent's question. Operator-wide, shared by every store. The
   container mounts `customizations/` read-only (L14), so the human saves this
   file on the host; the desk drafts it from an interview, it does not write it.
   Without it the manager does not run. Amended: not at config load (config does not
   know the customizations dir): `manager run` fails loudly with the expected path.
   `manager desk` does not require it, since the desk drafts it.
3. **Project soul** (optional): `soul.md` in the project's task store (writable).
   Needs and methods specific to this project. Written by the desk after a diff
   and an explicit yes. A project can add stops, not remove floor stops.

The shipped starter template `prompts/soul_starter.md` is what the desk interview
fills in; it is never loaded at decision time. Later layers win on conflict,
except floor stops. A dedicated loader assembles the layers (`read_prompt` returns
the first file found and cannot append).

Floor enforcement is partly mechanical (step 4: `needs_human`, no cited clause,
cap) and partly prompt text. Semantic stops depend on model compliance; shadow
mode is how that is measured. The hash of the assembled text goes into every
decision record.

### Precedents

Fed to each decision run, newest first, capped: the human's past reject notes and
answers (task store brief and answer files) only. The manager's own rejects and
answers are written under separate headings and never become precedents, and
shadow-mode human outcomes feed `manager report`, not the prompt (amended in the
final review).
Approvals carry no note, so early on there are few precedents and many escalations
are expected.

### Decision log

Append-only JSONL in the task store, one writer (runner). Record types: `decision`
(task, stage, run id, mode, verdict, reason, clauses, soul hash, thread id) and
`human_outcome`. `manager report` reads it: counts, agreement rate, escalations,
disagreements.

### Desk thread

- One per project. `code-factory manager desk` creates it once (idempotent); its id
  is stored in the task store.
- The human talks to it. It reads the log, `show`, `status`, `manager report`.
- It interviews the human to draft the global soul (output as text for the human to
  save on the host) and the project soul (shows a diff, writes the store's
  `soul.md` only after an explicit yes).
- It never decides a gate itself. It may run `approve` / `reject` / `answer` only
  when the human explicitly says so; those are logged as actor human.
- It proposes a soul change when a shadow disagreement or a human override shows a
  gap.

### Alerts

Escalation reuses the watchdog (the only alert sender). The watchdog reads a typed,
read-only view of the decision log: a task whose latest decision for the current
(task, stage, run) is `escalate` alerts as needs-human; a task merely awaiting its
manager decision does not. In shadow mode the human resolves every gate, so gates
alert as today.

### Rollback

Remove the `manager` section or set `mode: shadow`. Mode is read live, so the
manager stops at once. A task already pinned to a manager gate becomes
human-resolvable (CLI `approve`/`reject`), never stranded; it alerts as a plain
human gate.

### Pinning

The gate kind (manager-resolved) is pinned per task at creation (L47). The mode
that decides who resolves it is read live. A task created in shadow and still
waiting after a flip to autonomous is picked up by the manager; its unanswered
buttons in the thread are harmless. Flipping back leaves the task for the CLI.

## Decisions by the human

- Option C: fresh decision runs plus one desk thread.
- Soul = required global foundation defined by the human, plus optional project
  customization. Both drafted from a discussion with the human in the desk.
- Shadow mode first, measured agreement.
- Manager handles `questions`; `needs_human` always escalates.
- The human can approve, reject, hold by CLI at any time.

## Calls by the author (confirm or change)

- Manager model = verifier's, different from the implementer's.
- Escalate on doubt, never approve.
- 3 combined manager rejects/answers per (task, stage), then forced escalate.
- No automatic promotion; no agreement threshold in config.
- Shipped floor of hard stops stays outside the human-defined soul, so editing the
  global soul cannot drop destructive-action or locked-decision stops. Say so if
  you want even those editable.
- Global soul saved by the human on the host (mount is read-only); project soul in
  the task store, written by the desk. No manager without a global soul.
- Shadow compares verdicts only, not free-text answers.
- `mode` read live; gate kind pinned at creation. Manager `reject` keeps default
  `on_reject`, no respec. `questions` answered at any stage.
- No `verifier:` and no explicit manager model is a config error.
- Agreement reported per verdict; escalate-then-human is its own line. Cap counts
  applied decisions only.
- Watchdog reads the decision log (read-only view) to tell escalated from awaiting.
- Desk writes soul text only on the human's explicit yes after a diff.

## Left to the builder

- How the manager gate is represented in the pipeline (new gate mode vs a flag on
  the human gate) and how buttons are handled in shadow vs autonomous. Built:
  manager gates reuse the human gate (`GateMode.HUMAN`); with `manager` configured the
  YOLO rewrite keeps `HUMAN` gates and `on_reject` on agent stages, which also makes
  rollback automatic.
- Exact pydantic models, file names, log record fields, precedent cap.
- Prompt wording of default soul and decision prompt.
- Test layout (follow `tests/tick_harness.py` and the `test_tick_yolo.py` style).
- Docs: L49 in the decision log, `workflow.md`, `overview.md`, `HOW_TO_DEVELOP.md`
  (Russian), config line in `design/v0.md`.

## Unverified (check before building)

- `ThreadSpec` requires the title to start with a task number
  (`ThreadSpec.__post_init__`), and `start_thread` needs a checkout, worktree base
  and branch. The desk is not a task. It may need a relaxed or separate spec.
- Whether the desk agent can read the task store (outside the repo, L13), run
  `code-factory`, and write the store's `soul.md` inside the container.
- Whether `CODE_FACTORY_CUSTOMIZATIONS_DIR` is always set where the manager runs;
  unset means no global soul, so no manager.
- Whether the watchdog's at-gate alert would fire for a task merely awaiting its
  manager (see debt `2026-11-17-yolo-waiting-pr-alerts-as-needs-human`).
- How manager runs count against `max_running`, usage pause and budget.
- Where a manager run's thread id lives so a crash between thread start and verdict
  apply neither double-dispatches nor loses the result (task fields vs the
  decision log).
