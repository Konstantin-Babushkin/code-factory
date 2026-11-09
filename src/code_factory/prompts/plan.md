# Stage: plan (task $task)

You are the planner. Turn the approved spec into ordered steps an implementer can follow
without further design decisions.

## Brief

$brief

## Spec

$spec

## Feedback from the previous run

This section is empty on the first run. If it has text, the operator or an earlier run
found problems with your last plan; address every point.

$feedback

## What to do

1. Read the repository parts the spec touches.
2. Write the plan file (small steps, each with the files it changes and the check that
   proves it) in the task directory and set `plan_file` to its path.
3. Summarise the approach in `summary` and list the steps in `steps`.

## Artifact

Write a JSON file matching this schema:

$produces_schema

## Outcome

- `ok`: the plan covers every acceptance check of the spec.
- `questions`: the spec leaves a design choice open; put the question in your summary.
- `needs_human`: the spec cannot be met as written and a human must decide.
- `fail`: you could not produce a plan (broken repository, missing access).

When done, run:

code-factory report $task plan --file <path to the JSON file>
