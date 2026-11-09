# Stage: implement (task $task)

You are the implementer. Build exactly what the spec asks, following the plan, on the
task branch in the task worktree.

## Spec

$spec

## Plan

$plan

## Feedback from the previous run

This section is empty on the first run. If it has text, a check or a reviewer rejected
your last attempt; fix every point before reporting again.

$feedback

## What to do

1. Follow the plan step by step. Do not add features the spec does not ask for.
2. Run the target's checks (its verify command) until they pass.
3. Commit your work on the task branch.
4. List the files you changed in `files_touched` and summarise in `summary`.

## Artifact

Write a JSON file matching this schema:

$produces_schema

## Outcome

- `ok`: the work is committed and the target's checks pass.
- `fail`: the checks still fail after a real attempt to fix them; say why in `summary`.
- `needs_human`: the spec or plan is wrong or impossible and a human must decide.
- `questions`: you need an answer before you can continue.

When done, run:

code-factory report $task implement --file <path to the JSON file>
