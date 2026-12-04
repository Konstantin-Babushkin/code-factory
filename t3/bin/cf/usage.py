USAGE = """cf — code-factory on T3 workflows. A thin CLI over `t3 workflow`.
Reads repo configs from $CF_WORKFLOWS/config/repos (default ~/.t3/workflows).

  cf add <repo> "<title>" (--brief FILE | --brief -) [--id T-NNNN] [--set key=json ...]
  cf ls [--all]                    tasks (cf runs), newest first
  cf show <run|T-NNNN>             one task: steps and result
  cf answer <run|T-NNNN> <choice> [reason]   answer the open question:
      merge / changes / close, approve / revise, retry / stop
  cf pause <minutes> [reason] | cf unpause | cf status   (minutes 1..525600; unpause wakes the runs
      waiting on the pause at once; status prints the pause and the holds, the raw store is
      `t3 workflow store list cf/`)
  cf spend [T-NNNN ...]            USD spent today and by each task (default: live tasks), from the
      Claude transcripts, the numbers the `budgetUsd` limits use (other providers are not priced)
  cf init <repo-url> [<name>]      new repo: clone to /factory/repos/<name> ($CF_REPOS),
      `t3 project add`, write config/repos/<name>.json from config.example; safe to re-run
  cf merge-batch <T-NNNN ...> [--size N] [--dry-run]   squash-merge those tasks' PRs in that
      order, each with `[skip ci]`, in chunks of N (default 10, or mergeBatch.size of the repo
      config); after a chunk's last merge dispatch the workflows its files would have started,
      wait for the deploy, then run the repo's postMerge command (L82). --dry-run prints the
      plan (chunks, workflows to dispatch) and merges nothing
  cf hold <repo> "<reason>" | cf unhold <repo>   new runs of <repo> wait while it is held
      (a failed post-merge live test sets the hold itself); status lists holds
"""
