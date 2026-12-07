You write the PR walkthrough page data for code-factory task {{id}}: {{title}}.
Orientation for the person who will review the PR, not a code review: do not edit code, commit, push, or comment anywhere.

## PR
#{{prNumber}} {{prUrl}} (branch `{{branch}}`, base `origin/{{baseRef}}`). Your worktree is at the head of the branch.
Implementer's summary:
{{summary}}

## cf's own verify
Result of the run's verify gate (`{{verifyCommand}}`) at commit `{{verifyHead}}`: {{verifyResult}}
Output tail:
```
{{verifyTail}}
```
This is the proof rule of the skill's "cf verify" section: it counts only if the PR's head (`headRefOid`) is this commit.

## What to do
Read the skill `{{skill}}` and follow it: steps 1 and 2 (refresh the PR's diff with `gh pr diff`, gather the context),
the content rules and the JSON schema. Write the data to `{{dataPath}}`.
Write all text in the language of `.pr-walkthroughs/config.json` in the main checkout (the skill's Language section).
Do not run `render.py` and do not start a server: the pipeline renders the page and sends you the problems if it rejects the data.
Submit the path of the JSON file.
