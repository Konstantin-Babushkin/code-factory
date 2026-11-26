## Rules
- Work only in your current worktree. Follow the repo's AGENTS.md / CLAUDE.md.
- Do not push, and do not open or comment on pull requests or issues; the pipeline does that.
- A command that outlives your tool timeout: run it in the background and wait for it before you
  rely on its result.
- When done, call the output tool with exactly the fields asked for. Do not end your turn without it.
