# Workflow diagrams

> **Superseded (L52, 2026-11-26).** These diagrams show the removed v1 Python runner
> (tick, `task.yaml`, daemon, watchdog). The cf pipeline runs as a T3 workflow; its stages and
> gates are in `docs/design/t3-workflows.md`. Kept as history.

How code-factory works once the roadmap phases are done (`.planning/ROADMAP.md`). Source of truth for rules and
fields: `docs/design/v0.md`; decisions: `decision_log.md`. Diagrams are Mermaid
(rendered by GitHub and most editors).

## 1. Components and deployment

```mermaid
flowchart LR
    subgraph host["Operator machine"]
        desk["T3 desktop<br/>(watch threads)"]
        tg["Telegram"]
    end

    subgraph gh["GitHub"]
        repo["target repo"]
        pr["draft PRs"]
    end

    subgraph box["factory container (L10) — laptop now, dedicated box later"]
        t3["t3 serve"]
        wd["code watchdog<br/>(only alert sender, L19, L26)"]
        daemon["code-factory daemon<br/>(schedules tick + watchdog, L26)"]
        tick["code-factory tick<br/>(deterministic, L07)"]
        cli["code-factory CLI<br/>add / approve / reject / answer / report"]
        store[("task store<br/>/factory/tasks (L13)<br/>task.yaml = runner only (L03)")]
        subgraph threads["one T3 thread per task (L08)"]
            agent["thread agent (Claude)<br/>discuss / plan / implement (gsd)"]
            verifier["verifier subagent<br/>(Codex; Claude until O9)"]
        end
        wt[("worktrees<br/>cf/&lt;task&gt; branches")]
    end

    desk <-- "saved environment" --> t3
    daemon -- "every tick.every_minutes" --> tick
    daemon -- "every check_every_minutes" --> wd
    wd -- "reads state" --> store
    wd -. "run_tick action" .-> tick
    tick -- "t3 thread start/send/show" --> t3
    t3 --> agent
    agent --> verifier
    agent -- "commits" --> wt
    agent -- "code-factory report" --> cli
    cli --> store
    tick <--> store
    tick -- "verify, rebase, push" --> wt
    tick -- "push branch, open PR, poll state" --> pr
    pr --- repo
    wd -- "alerts (L11, L26)" --> tg
```

## 2. Task state machine

A task carries `(stage, status)`. Stage ids come from the task's pinned
pipeline (L18, L22); the eight statuses are fixed in code (`status.py`, L21).
The diagram shows the statuses; the stage advances on the "next stage queued"
edge.

```mermaid
stateDiagram-v2
    [*] --> queued: operator add / debt feeder (first stage)

    queued --> running: dispatch (slot free, caps and WIP cap respected)
    running --> waiting: ok, stage gate is human
    running --> queued: ok, no gate (next stage queued)
    running --> queued: fail, on_fail stage or same stage, attempts left
    running --> failed: failure count reaches max_attempts_per_stage / budget
    running --> blocked: needs_human or questions
    running --> done: ok on the last stage, no gate

    waiting --> queued: approve (next stage) / reject (on_reject stage, or first stage with --respec)
    waiting --> done: approve on the last stage

    blocked --> queued: operator answer (same stage reruns)
    failed --> queued: operator retry (first stage, counters reset)

    queued --> held: operator hold
    running --> held: operator hold
    waiting --> held: operator hold
    failed --> held: operator hold
    held --> queued: operator resume (back to the status it was held from)

    queued --> cancelled: operator cancel
    waiting --> cancelled: operator cancel / PR closed unmerged
    done --> [*]
    cancelled --> [*]
```

Rules not drawn, to keep the picture readable: `running` retries on crash or
stall with backoff (each failed run counts toward `stage_attempts`, L22);
`hold` and `cancel` are accepted from every status where they apply (v0 §6
table); the first `running` of a task creates its thread and worktree.

With `yolo: true` (L47) no stage before `publish_pr` stops at a human gate, so
those stages go `running -> queued` on `ok`. The task waits at the PR as usual,
but the `waiting -> queued` edge is taken by the runner, not an operator: a green
PR is squash-merged and the merged `pr_event` approves the stage, while red
checks raise `ChecksFailed`, which counts one attempt and requeues `implement`
(or `failed` at `max_attempts_per_stage`).

With a `manager:` section (L49) the discuss and plan gates stay, but a third daemon
job, `manager run`, takes the operator's place at them. It also answers `questions`
blocks; `needs_human` always stays with the operator. In `shadow` mode (default) it
only logs its verdict and the operator still approves or rejects; in `autonomous`
mode it calls the same `approve`, `reject` and `answer` operations the operator
uses. One gate decision:

```mermaid
sequenceDiagram
    autonumber
    participant Dmn as code-factory daemon
    participant Mgr as manager run
    participant Store as task store
    participant T3 as T3 session thread (manager)
    participant Ag as Manager agent
    participant Ops as Operations
    participant WD as watchdog
    participant TG as Telegram

    Note over Store: T-0007 waits at the discuss gate (or is blocked on questions)
    Dmn->>Mgr: code-factory manager run (every manager.every_minutes)
    Mgr->>Store: find candidate, no decision logged for it
    Mgr->>T3: start session thread on the manager model (soul layers + task artifacts + precedents)
    T3->>Ag: decide
    Ag->>Store: code-factory manager verdict (approve / reject / answer / escalate, cited clauses)
    Mgr->>Store: next run: read verdict, force escalate on a rule (no clause, needs_human, turn cap)
    alt autonomous, verdict is not escalate
        Mgr->>Ops: approve / reject / answer (actor manager)
        Ops->>Store: transition + journal "manager approve"
        Mgr->>Store: append decision record
    else shadow
        Mgr->>Store: append decision record only, task keeps waiting
        Note over Store: the human decides later, and manager run records the human_outcome (or a closed record if the task ends first)
    else autonomous, escalate
        Mgr->>Store: append decision record, nothing applied
        WD->>TG: "T-0007 needs a human" (the manager grace no longer holds the alert)
    end
```

## 3. One task, end to end (happy path)

```mermaid
sequenceDiagram
    autonumber
    actor Op as Operator
    participant CLI as code-factory CLI
    participant Tick as tick
    participant T3 as T3 thread (task)
    participant Ag as Agent (Claude + gsd)
    participant Ver as Verifier
    participant Git as worktree / git
    participant GH as GitHub
    participant WD as watchdog
    participant TG as Telegram

    Op->>CLI: add "title" --brief brief.md
    CLI-->>Op: T-0007 queued

    Tick->>T3: thread start --worktree main --branch cf/T-0007
    Tick->>T3: send(discuss prompt)
    T3->>Ag: discuss stage
    Ag->>CLI: report T-0007 discuss --file spec.json
    CLI-->>Ag: valid
    Tick->>Tick: discuss running → discuss waiting
    WD->>TG: "T-0007 waiting at the discuss gate"

    Op->>CLI: show T-0007 (reads spec)
    Op->>CLI: approve T-0007
    Note over Tick,Ag: plan runs and is approved the same way
    Tick->>Tick: plan approved → implement queued

    Tick->>T3: send(implement prompt: /gsd-quick + spec + plan)
    T3->>Ag: implement running
    Ag->>Git: tests first, code, atomic commits
    Ag->>CLI: report T-0007 implement
    Tick->>Git: rebase stage: rebase onto origin/main
    Git-->>Tick: rebased (L24: verification runs on the rebased code)
    Tick->>Git: commit leftovers, run_checks runs verify_command
    Git-->>Tick: green
    Tick->>Git: run_e2e: logs the spec's waiver, or runs target.e2e_command once (CF_E2E_PORT) for the declared tests (L48)
    Git-->>Tick: waived or green

    Tick->>T3: send(ai_review prompt)
    T3->>Ver: delegate ai_review (read-only)
    Ver->>CLI: report T-0007 ai_review --file verdict.json
    CLI-->>Ver: valid (pass)

    Tick->>T3: start fresh thread for acceptance_run (own worktree from the task branch)
    T3->>Ag: run each acceptance check from the spec
    Ag->>CLI: report T-0007 acceptance_run --file acceptance_report.json
    CLI-->>Ag: valid (all_passed)

    Tick->>GH: human_review stage (publish_pr): push cf/T-0007, open draft PR (spec, verdict, verify log, e2e log, acceptance report, cost)
    WD->>TG: "T-0007 ready for review" + PR link

    Op->>GH: review + merge
    Tick->>GH: poll PR state → merged
    Tick->>Git: remove worktree
    Tick->>Tick: human_review waiting → done (approve)
```

## 4. One tick

```mermaid
sequenceDiagram
    autonumber
    participant Dmn as code-factory daemon
    participant Tick as tick
    participant Store as task store
    participant T3 as t3 CLI
    participant GH as GitHub
    participant WD as watchdog
    participant TG as Telegram

    Dmn->>Tick: code-factory tick (every tick.every_minutes)
    alt STOP file present
        Tick-->>Dmn: skipped (ESTOP)
    else lock held by another tick
        Tick-->>Dmn: skipped (overlap)
    else normal
        Tick->>Store: load factory.yaml + all task.yaml
        loop each task with a run lease
            Tick->>T3: thread show --json
            alt idle + valid report
                Tick->>Store: apply transition, append journal
            else waiting for answer
                Tick->>Store: → blocked, copy question
            else busy + heartbeat stale
                Tick->>T3: interrupt
                Tick->>Store: attempt+1, backoff or failed
            else busy
                Note over Tick: leave it
            end
        end
        loop each task waiting at the publish_pr gate
            Tick->>GH: PR state
            Tick->>Store: merged → approve (done) / closed → cancel / changes → reject (on_reject stage)
        end
        Tick->>Tick: decide dispatches (pure): caps, WIP, budget, priority
        opt no feature task eligible
            Tick->>Store: debt feeder creates one debt task
        end
        loop each dispatch
            Tick->>T3: thread start (first stage) / send(stage prompt)
            Tick->>Store: write lease
        end
        Tick->>Store: last_tick_at, day_spend.json
    end
    Dmn->>WD: code-factory watchdog (every check_every_minutes, L19 checks, then runbook)
    WD->>Store: read task.yaml, last_tick_at, day_spend.json
    opt run_stalled finding
        WD->>Tick: run_tick action
    end
    WD->>TG: alerts from store state, deduped by alerts.jsonl (L26 D-03)
```

## 5. Failure paths

```mermaid
sequenceDiagram
    autonumber
    actor Op as Operator
    participant Tick as tick
    participant T3 as T3 thread
    participant Ag as Agent
    participant WD as watchdog
    participant TG as Telegram

    Note over Tick,Ag: run_checks, run_e2e, ai_review or acceptance_run fails (on_fail: implement)
    Tick->>T3: send(implement prompt + verdict issues)
    T3->>Ag: fix
    Ag-->>Tick: report (attempt 2)

    Note over Tick,Ag: failure count reaches max_attempts_per_stage (L22)
    Tick->>Tick: → failed at that stage, last_error set
    WD->>TG: "T-0007 failed: <last_error>"
    Op->>Tick: code-factory retry T-0007 (or cancel)

    Note over Tick,Ag: agent needs a decision
    Ag->>T3: asks question (thread waits)
    Tick->>T3: show → waiting for answer
    WD->>TG: "T-0007 blocked: <question>"
    Op->>Tick: code-factory answer T-0007 --file answers.md
    Tick->>T3: send(answers)

    Note over Tick,Ag: usage limit hit
    T3-->>Tick: rate_limit record in transcript
    Tick->>Tick: global pause until hit + pause_minutes (no attempt consumed)
    WD->>TG: "paused until HH:MM"
```

## 6. Operator day

```mermaid
flowchart TD
    A["Write brief<br/>goal, constraints, done-when"] --> B["code-factory add"]
    B --> C{"Telegram:<br/>waiting at a gate"}
    C --> D["Read spec in T3 thread<br/>or code-factory show"]
    D -->|clear| E["approve"]
    D -->|wrong| F["reject --notes<br/>(--respec for a wrong spec)"] --> C
    E --> G["(optional) watch thread live in T3"]
    G --> H{"Telegram"}
    H -->|blocked| I["answer"] --> G
    H -->|failed| J["retry / cancel / fix brief"]
    H -->|ready for review| K["Review draft PR on GitHub"]
    K -->|good| L["Merge → done"]
    K -->|changes| M["Request changes → on_reject stage (implement)"] --> G
```
