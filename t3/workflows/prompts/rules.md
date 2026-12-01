## Rules
- Work only in your current worktree. Follow the repo's AGENTS.md / CLAUDE.md.
- Do not push, and do not open or comment on pull requests or issues; the pipeline does that.
- A command that outlives your tool timeout: run it in the background and wait for it before you
  rely on its result. Start it with the Bash tool's `run_in_background`, never detached from the tool
  (no `nohup`, `setsid`, `disown`, no trailing `&` that outlives the call): when a run ends, T3 ends the
  thread and the processes the tool tracks, and cannot find a detached one. Before you submit, make sure
  no background command you started is still running.
- When done, call the output tool with exactly the fields asked for. Do not end your turn without it.
