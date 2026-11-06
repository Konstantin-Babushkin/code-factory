# Workflow diagrams

How code-factory works once M1-M5 are done. Source of truth for rules and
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
        wd["watchdog<br/>(T3 scheduled task, L07)"]
        tick["code-factory tick<br/>(deterministic, L07)"]
        cli["code-factory CLI<br/>add / approve / reject / answer / report"]
        store[("task store<br/>/factory/tasks (L13)<br/>task.yaml = runner only (L03)")]
        subgraph threads["one T3 thread per task (L08)"]
            agent["thread agent (Claude)<br/>align / implement (gsd)"]
            verifier["verifier subagent<br/>(Codex; Claude until O9)"]
        end
        wt[("worktrees<br/>cf/&lt;task&gt; branches")]
    end

    desk <-- "saved environment" --> t3
    wd -- "every N min" --> tick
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
    tick -- "alerts (L11)" --> tg
```

## 2. Task state machine

```mermaid
stateDiagram-v2
    [*] --> queued: operator add / debt feeder

    queued --> aligning: slot free
    aligning --> awaiting_approval: spec valid (gate=human, or auto with high ambiguity)
    aligning --> approved: spec valid, gate=auto, ambiguity ≤ threshold
    aligning --> blocked: agent asks a question

    awaiting_approval --> approved: operator approve
    awaiting_approval --> queued: operator reject + notes

    approved --> implementing: implement slot free AND review queue < WIP cap (L05)
    implementing --> verifying: run reported ok
    implementing --> blocked: agent asks a question

    verifying --> rebasing: verify_command green AND verdict pass
    verifying --> implementing: red or verdict fail (issues fed back)
    verifying --> blocked: verdict needs_human

    rebasing --> awaiting_review: base unchanged → push + draft PR (L12)
    rebasing --> verifying: rebased onto moved base
    rebasing --> blocked: conflict (branch kept)

    awaiting_review --> done: PR merged by operator
    awaiting_review --> implementing: changes requested / reject + notes
    awaiting_review --> cancelled: PR closed unmerged

    blocked --> queued: operator answer (spec stage)
    blocked --> implementing: operator answer (impl stage)

    aligning --> failed: attempts exhausted / budget
    implementing --> failed: attempts exhausted / budget
    verifying --> failed: attempts exhausted / budget
    failed --> queued: operator retry

    queued --> cancelled: operator cancel

    implementing --> held: operator hold
    held --> implementing: operator resume
    done --> [*]
    cancelled --> [*]
```

Running states (`aligning`, `implementing`, `verifying`) retry on crash or
stall with backoff before reaching `failed`; those self-loops are omitted.
`held` can be entered from any non-terminal state (operator `hold`) and returns
to that state on `resume`; only the `implementing` edge is drawn.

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
    participant TG as Telegram

    Op->>CLI: add "title" --brief brief.md
    CLI-->>Op: T-0007 queued

    Tick->>T3: thread start --worktree main --branch cf/T-0007
    Tick->>T3: send(align prompt)
    T3->>Ag: align stage
    Ag->>CLI: report T-0007 align --file spec.md
    CLI-->>Ag: valid
    Tick->>Tick: aligning → awaiting_approval
    Tick->>TG: "T-0007 awaiting approval"

    Op->>CLI: show T-0007 (reads spec)
    Op->>CLI: approve T-0007

    Tick->>T3: send(implement prompt: /gsd-quick + spec)
    T3->>Ag: implement stage
    Ag->>Git: tests first, code, atomic commits
    Ag->>CLI: report T-0007 implement
    Tick->>Git: commit leftovers, run verify_command
    Git-->>Tick: green

    Tick->>T3: send(verify prompt)
    T3->>Ver: delegate verify (read-only)
    Ver->>CLI: report T-0007 verify --file verdict.json
    CLI-->>Ver: valid (pass)

    Tick->>Git: rebase onto origin/main
    Git-->>Tick: base unchanged since verified_base_sha
    Tick->>GH: push cf/T-0007, open draft PR (spec, verdict, verify log, cost)
    Tick->>TG: "T-0007 ready for review" + PR link

    Op->>GH: review + merge
    Tick->>GH: poll PR state → merged
    Tick->>Git: remove worktree
    Tick->>Tick: awaiting_review → done
```

## 4. One tick

```mermaid
sequenceDiagram
    autonumber
    participant WD as watchdog (T3 schedule)
    participant Tick as tick
    participant Store as task store
    participant T3 as t3 CLI
    participant GH as GitHub
    participant TG as Telegram

    WD->>Tick: code-factory tick
    alt STOP file present
        Tick-->>WD: skipped (ESTOP)
    else lock held by another tick
        Tick-->>WD: skipped (overlap)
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
        loop each awaiting_review task
            Tick->>GH: PR state
            Tick->>Store: merged → done / closed → cancelled / changes → implementing
        end
        Tick->>Tick: decide dispatches (pure): caps, WIP, budget, priority
        opt no feature task eligible
            Tick->>Store: debt feeder creates one debt task
        end
        loop each dispatch
            Tick->>T3: thread start (first stage) / send(stage prompt)
            Tick->>Store: write lease
        end
        Tick->>TG: new alerts (deduped by task+state)
        Tick->>Store: last_tick_at
    end
    WD->>Tick: status --json
    WD->>TG: escalate anomalies (stuck, tick silent)
```

## 5. Failure paths

```mermaid
sequenceDiagram
    autonumber
    actor Op as Operator
    participant Tick as tick
    participant T3 as T3 thread
    participant Ag as Agent
    participant TG as Telegram

    Note over Tick,Ag: verify fails
    Tick->>T3: send(implement prompt + verdict issues)
    T3->>Ag: fix
    Ag-->>Tick: report (attempt 2)

    Note over Tick,Ag: attempts exhausted
    Tick->>Tick: → failed, last_error set
    Tick->>TG: "T-0007 failed: <last_error>"
    Op->>Tick: code-factory retry T-0007 (or cancel)

    Note over Tick,Ag: agent needs a decision
    Ag->>T3: asks question (thread waits)
    Tick->>T3: show → waiting for answer
    Tick->>TG: "T-0007 blocked: <question>"
    Op->>Tick: code-factory answer T-0007 --file answers.md
    Tick->>T3: send(answers)

    Note over Tick,Ag: red base before implement
    Tick->>Tick: verify_command on base sha is red
    Tick->>TG: "base is red, implement paused"

    Note over Tick,Ag: usage limit hit
    T3-->>Tick: usage-limit text in output
    Tick->>Tick: global pause until reset (no attempt consumed)
    Tick->>TG: "paused until HH:MM"
```

## 6. Operator day

```mermaid
flowchart TD
    A["Write brief<br/>goal, constraints, done-when"] --> B["code-factory add"]
    B --> C{"Telegram:<br/>awaiting approval"}
    C --> D["Read spec in T3 thread<br/>or code-factory show"]
    D -->|clear| E["approve"]
    D -->|wrong| F["reject --notes"] --> C
    E --> G["(optional) watch thread live in T3"]
    G --> H{"Telegram"}
    H -->|blocked| I["answer"] --> G
    H -->|failed| J["retry / cancel / fix brief"]
    H -->|ready for review| K["Review draft PR on GitHub"]
    K -->|good| L["Merge → done"]
    K -->|changes| M["Request changes → back to implement"] --> G
```
