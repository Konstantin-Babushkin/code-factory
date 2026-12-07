---
name: pr-walkthrough
description: Use when asked for a PR walkthrough, a visual map of a pull request, or help orienting before reviewing a large PR, in any repo cf serves. Produces one offline HTML page (context, before/after, proofs with a readiness verdict, changed-file tree, animated steps) in the main checkout's gitignored `.pr-walkthroughs/`. Orientation only, not a code review.
---

# pr-walkthrough

Adapted from warpdotdev/common-skills `pr-walkthrough` (MIT), slimmed: no D3/CDN, no publishing, short text.
Shipped by cf: `make t3.deploy` installs it at `~/.t3/workflows/skills/pr-walkthrough/` (`$SKILL` below) and links
it into `~/.claude/skills/`, so Claude Code agents in every repo cf serves load it. Source: code-factory `.ai_skills/pr-walkthrough/`.

Run on request. Worth it for big PRs (≳800 changed lines or several modules); for a small one say so and give a
3-line summary instead.

## Page = review order

1. **Context**: three stacked blocks why → what → how. The reader knows nothing yet.
2. **Before / after**: two cards, each 1-3 bullets + a vertical flow (2-5 steps) of the same scenario: what broke,
   what happens now. Steps `"tone": "bad"` (before) / `"good"` (after).
3. **Proofs**: each claim the PR makes + what proves it. Status `pass` (artifact you opened: CI run, log,
   `file:line`), `claimed` (only stated), `missing`, `fail`. Verdict is computed: no proofs or any missing/fail →
   **not ready**; any claimed → **check**; all pass → ready. Say which gates do not run on PRs in this repo.
   GitHub CI at the PR head is the first source. cf verify: when the brief gives a cf verify result (`passed at the
   PR head`) and its commit equals the PR's `headRefOid` (a short sha matches its full one), it is a `pass` proof
   (`by` = "cf verify · <short sha>", no `url`) for the claims that verify command covers, when CI shows nothing
   at that head. A cf verify result at another commit, a failed one, or none is not proof: the claim stays `claimed`.
4. **Changes**: tree of every changed file with +/− and a size bar, built from the diff. No code. A note only where
   the reason a file was touched is not obvious.
5. **How it works**: 1-2 animated step views (graph + tour, Play) of the runtime or developer path after the change.

## Where things go

Everything lives in `<main>/.pr-walkthroughs/`, where `<main>` is the repo's main checkout
(`dirname $(git rev-parse --path-format=absolute --git-common-dir)`), shared by every worktree; the renderer resolves
it itself. The repo must gitignore `/.pr-walkthroughs/`; if it does not, say so instead of committing pages.

- `<n>.json` (you write it), `<n>.diff` (fetched with `gh pr diff` if missing), `<n>.html` (the page).
- `config.json` (optional, per machine): `{"lang": "ru"}`.

## Language

Write all text in the configured language; UI strings follow (`$SKILL/ui/<lang>.json`, add a file for a new
language). Resolution: `--lang` > `$PR_WALKTHROUGH_LANG` > `config.json` > `en`. Code identifiers and paths stay as-is.

## Steps (keep the load low)

1. `gh pr view <n> --json number,title,url,baseRefName,headRefName,headRefOid,additions,deletions,changedFiles,files,body`,
   `gh pr diff <n> > <main>/.pr-walkthroughs/<n>.diff`. CI: `gh run list --commit <head>`, `gh run view <id> --json jobs`
   (a failed job: `--log-failed`). Review comments: `gh api repos/:owner/:repo/pulls/<n>/comments`.
2. Context, cheapest first: the PR body, the task/tech-debt file it resolves, the repo's AGENTS.md/CLAUDE.md for
   where its architecture docs live and which CI lanes run on PRs. Open full files only for the few spots that matter.
3. Write the JSON, then `python3 $SKILL/scripts/render.py --data <main>/.pr-walkthroughs/<n>.json`. It validates
   (text limits, note paths in the diff, node/edge/tour refs) and exits 1 with the problems; fix and rerun.
4. Reply with the page URL (see Preview) and 2 lines: where to start reading, the one risky spot.

## Content rules (concise by design)

- Context and before/after bullets: ≤70 chars, caveman style: short words, one fact each ("No price → error, not 0.").
- Proofs: `claim` ≤70, `by` ≤110 chars. PR text without a log = `claimed`. `"proofs": []` is allowed and renders not ready.
- Notes: only prod changes, the core new module, the proving test. ≤100 chars. Mechanical files get none.
- Steps: ≤6 nodes per view, `sub` ≤90, tour text ≤160, one step per node in order. Layout on a `col`/`row` grid,
  left → right in tour order. Edge labels short, source → target.
- Risks are phrased "check X", not review findings.

## JSON schema

```json
{
  "meta": {"number": 267, "title": "...", "url": "https://github.com/<org>/<repo>/pull/267",
           "base": "main", "head": "branch", "stats": "14 files · +1001/−430"},
  "context": {"why": ["..."], "what": ["..."], "how": ["..."]},
  "before_after": {
    "before": {"bullets": ["..."], "flow": [{"text": "New field in manifest"}, {"text": "Test bodies miss it", "tone": "bad"}]},
    "after":  {"bullets": ["..."], "flow": [{"text": "New field in manifest"}, {"text": "Unit gate fails by path", "tone": "good"}]}},
  "proofs": [{"claim": "New unit tests green", "by": "CI test-unit · <sha>", "status": "pass", "url": "<run url>"},
             {"claim": "Full suite green", "by": "PR text only", "status": "claimed"}],
  "notes": {"src/app/models.py": "Only prod file: price fields lost their defaults"},
  "views": [
    {"id": "flow", "label": "Test body path", "color": "#2f855a",
     "nodes": [{"id": "a", "title": "build_body()", "sub": "Builds the body", "col": 0, "row": 0,
                "files": [{"path": "tests/wire.py", "line": 333}]}],
     "edges": [{"from": "a", "to": "b", "label": "validated by"}],
     "tour": [{"node": "a", "text": "..."}]}
  ]
}
```

Diff links come from `url` + `path` (+ `line`). Colors: flow `#2f855a`, code `#2b6cb0`, dev/user `#6b46c1`.

## Preview

Local machine: open `file://<main>/.pr-walkthroughs/<n>.html`. In the factory container the entrypoint already serves every
repo's pages (L80) on port 8765 at `/<repo>/<n>.html`, published on the host's `127.0.0.1:<INSTANCE_WALKTHROUGH_PORT>`
(7765 in the default setup): give the user `http://localhost:<forwarded port>/<repo>/<n>.html` and do not run `serve.sh`
there (it would clash on 8765). Elsewhere (a remote host): `$SKILL/scripts/serve.sh` (background mode, port 8765); its
header says how to publish and tunnel the port.
