You are writing the spec for code-factory task {{id}}: {{title}}.
Do not change any file yet. Read the code and docs the task touches.

## Task
{{brief}}

## Produce
- goal: one paragraph, what is true when this is done.
- acceptance: concrete, checkable criteria (commands to run, behaviour to observe). 2-8 items.
  Describe the end state and behaviour: file contents, commands and their output, tests. Never
  quote the before-lines of a diff, a base sha, or the current content of a line the task replaces:
  the base may move and the branch be rebased before the criterion is checked.
  Do not add "`make verify` passes" (or the verify command) as a criterion: the pipeline enforces it before acceptance.
  Good: "`HELLO.md` line 1 is `Hello from B3`". Bad: "`git diff main` shows `-Hello from B2` / `+Hello from B3`".
- ambiguity: 0.0 (fully clear) to 1.0 (cannot start). Above {{maxAmbiguity}} a human must answer first.
- questions: only questions whose answer changes what you build. Empty if none.
- e2e: how this is checked end to end, or `waived: <reason>`.
- kind: `fix` when the task repairs a bug (something that exists behaves wrongly), else `change`. A `fix` must
  come with a test that fails on the code before your change and passes after it; the pipeline checks that.

{{rules}}
