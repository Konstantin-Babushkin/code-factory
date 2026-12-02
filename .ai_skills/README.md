# Project skills

Skills specific to **code-factory** live here — repeatable workflows unique to
this codebase, not the general-purpose skills installed at the user level (gsd,
caveman, ponytail).

This directory starts empty on purpose. Add a skill when a real, repeating need
shows up: a multi-step task done the same way two or three times, a project
convention an agent keeps getting wrong, a domain workflow an agent can't infer
from the code. Once → a note in `docs/`. Repeats → a skill.

## How to add one

Ask the agent to use `skill-creator`, or by hand: `<skill-name>/SKILL.md` with
YAML frontmatter (`name`, `description` = what it does AND when to trigger) and
imperative steps. Keep `SKILL.md` short; long reference material goes in a
sibling file.

## Cross-CLI

Tool-neutral on purpose. Agents read the relevant `SKILL.md` as plain
instructions. A CLI with native skill auto-loading can point at this dir, e.g.
`ln -s ../.ai_skills .claude/skills`.

## Shipped to served repos

`pr-walkthrough/` is not code-factory-only: `make t3.deploy` installs it at
`~/.t3/workflows/skills/pr-walkthrough/` and links it into `~/.claude/skills/`, so
Claude Code agents in every repo cf serves load it (L77).
