# Stage: discuss (task $task)

You are the spec author. Turn the brief below into a spec a different engineer could
implement and check without asking you anything.

## Brief

$brief

## Feedback from the previous run

This section is empty on the first run. If it has text, the operator or an earlier run
found problems with your last spec; address every point.

$feedback

## What to do

1. Read the repository to ground the spec in the real code.
2. Write the spec file (goal, non-goals, acceptance checks, open questions) to
   `.code-factory/$task/spec.md`, relative to the root of the task worktree, and set
   `spec_file` to that path. Write every acceptance check as
   `<steps> -> expected: <result>`: the exact steps a user takes (commands or actions)
   and the observable result that proves it. "Tests pass" alone is not a check. A later
   stage (`acceptance_run`) runs each check as written in a fresh session.
3. Set `reviewer_summary` to one plain sentence (under 160 characters) that says what
   changes and why, for a reviewer who has not seen the task. No commands or jargon.
4. Test your own checks before you finish. A check that no correct result can pass wastes
   the whole run and stops it for a human. For each check, write down the output a correct
   implementation would give, then run the check's command or filter (`grep`, `sed`, a
   regex) on that sample, for example with `printf` piped through it. It must produce the
   expected result. Then compare the checks with each other: no check may need an output
   that another check's filter removes. Fix or drop any check that fails this.
5. Declare the end-to-end tests: set `e2e_tests` to the Playwright or live test files this
   task adds or changes, or set `e2e_waiver` to the reason none apply, never both. Live
   means the test runs the program as its own process against a real local database,
   filesystem and git; any third-party call goes through a local stub.
6. Score the remaining ambiguity from 0 (nothing unclear) to 1 (guessing).
7. If this stage asks for a gate note, its `Check:` line must name the e2e test files you
   declared, or the waiver reason, so the human approves them knowingly.

## Artifact

Write a JSON file matching this schema:

$produces_schema

## Outcome

- `ok`: the spec is complete, every acceptance check can be run, and one correct result
  satisfies all checks together.
- `questions`: you cannot finish without answers; put them in `open_questions`.
- `needs_human`: the brief needs a human decision you cannot frame as a question.
- `fail`: you could not produce a spec (broken repository, missing access).
