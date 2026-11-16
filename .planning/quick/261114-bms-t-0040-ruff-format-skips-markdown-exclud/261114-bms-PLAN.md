---
phase: quick-261114-bms
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - pyproject.toml
  - docs/architecture/decision_log.md
  - docs/tech_debt/active/2026-11-07-ruff-formats-planning-markdown.md
  - docs/tech_debt/resolved/2026-11-07-ruff-formats-planning-markdown.md
autonomous: true
requirements: [T-0040]

estimate:
  tokens: 30000
  raw_tokens: 30000
  tasks: 3
  confidence: low

must_haves:
  truths:
    - "`uv run ruff format --check .` exits 0 when `.planning/`, `docs/` and `.code-factory/` each hold a markdown file with an unformatted python fence (spec check 1)"
    - "An unformatted `*.py` file is still reported by `uv run ruff format --check .` (spec check 2)"
    - "`pyproject.toml` has a `[tool.ruff.format]` table whose next line is `exclude = [\"*.md\"]`, between `[tool.ruff]` and `[tool.ruff.lint]` (spec check 3)"
    - "`docs/architecture/decision_log.md` ends with `## L40 — ruff format skips markdown` carrying what, explicit-path note, rollback, not chosen, reason (spec check 4)"
    - "The debt item lives only in `docs/tech_debt/resolved/` with `Status: resolved` and a `Resolved in:` line (spec check 5)"
    - "One commit with subject `chore(ruff): skip markdown in ruff format` holds exactly the three changes, and `make verify` exits 0 (spec check 6)"
  artifacts:
    - path: pyproject.toml
      provides: "ruff format exclude for markdown"
      contains: "[tool.ruff.format]"
    - path: docs/architecture/decision_log.md
      provides: "L40 locked decision"
      contains: "## L40 — ruff format skips markdown"
    - path: docs/tech_debt/resolved/2026-11-07-ruff-formats-planning-markdown.md
      provides: "resolved debt record"
      contains: "Status: resolved"
  key_links:
    - from: pyproject.toml
      to: Makefile
      via: "`lint` target runs `uv run ruff format --check .`; ruff reads `[tool.ruff.format] exclude` from pyproject.toml"
      pattern: "ruff format --check \\."
    - from: .pre-commit-config.yaml
      to: Makefile
      via: "`verify` hook runs `make verify` on every commit, so the exclude unblocks markdown-only commits"
      pattern: "entry: make verify"
---

<objective>
Stop `make verify` failing on unformatted Python fences inside markdown: add
`[tool.ruff.format] exclude = ["*.md"]` to `pyproject.toml`, log the choice as L40,
and resolve debt item `2026-11-07-ruff-formats-planning-markdown.md`. All three
land in ONE commit: `chore(ruff): skip markdown in ruff format`.

Purpose: agents write markdown mid-phase (`.planning/`, `docs/`, `.code-factory/`);
ruff 0.17.4 formats python fences in every `*.md` it finds, so the pre-commit
`verify` hook blocks commits that touch no code. Baseline at HEAD (recorded by the
planner): spec check 1 prints `rc=1`, check 3 prints nothing, check 4 prints `0`,
check 5 fails at `test -f`. Check 2 is a regression guard and passes before and after.

Output: edited `pyproject.toml`, appended L40 in `docs/architecture/decision_log.md`,
debt file moved to `docs/tech_debt/resolved/`, one commit.

Scope is exactly the operator-approved spec and plan for T-0040. Non-goals (spec):
no change to lint rules, `Makefile` or `.pre-commit-config.yaml`; no reformatting of
existing markdown; no `force-exclude`; no markdown linter; no new tests (tool config,
the spec checks exercise it directly). TDD mode is on, but every task here is
config or docs (TDD exception), so no `tdd="true"`.
</objective>

<execution_context>
@~/.claude/gsd-core/workflows/execute-plan.md
@~/.claude/gsd-core/templates/summary.md
</execution_context>

<context>
@CLAUDE.md
@.planning/STATE.md
@pyproject.toml
@Makefile
@.pre-commit-config.yaml
@docs/tech_debt/active/2026-11-07-ruff-formats-planning-markdown.md

Current `[tool.ruff]` block in `pyproject.toml` (lines 33-38 at HEAD):

~~~toml
[tool.ruff]
target-version = "py314"
line-length = 100
extend-exclude = [".claude/worktrees"]

[tool.ruff.lint]
~~~

Target shape after Task 1:

~~~toml
[tool.ruff]
target-version = "py314"
line-length = 100
extend-exclude = [".claude/worktrees"]

[tool.ruff.format]
exclude = ["*.md"]

[tool.ruff.lint]
~~~

Decision log facts: last entry is `## L39 — Publish keeps base-owned paths at the
base version`; the file ends with `Operator decision (2026-11-14).` plus a single
newline; entries are separated by one blank line; headings use an em dash (U+2014).

Resolved-debt convention (from files in `docs/tech_debt/resolved/`): the line after
`Status: resolved` is `Resolved in: T-NNNN commit "<subject>"`.

`.code-factory/T-0040/` is untracked and runner-owned (project invariant: the runner
is the only writer of task state). Never stage, edit or delete it.

The pre-commit `verify` hook runs `make verify` (~7 min) on every commit;
`--no-verify` is forbidden (decision 03-05).
</context>

<l40_entry_verbatim>
Exact text to append for L40 (from the operator-approved plan). Copy every line
between the `~~~` fences, byte for byte, including the four-backtick inline code on
the first prose line and the em dash in the heading:

~~~markdown
## L40 — ruff format skips markdown

`ruff format` (0.17) also formats ```` ```python ```` fences in `*.md`. Agents
write markdown mid-phase (`.planning/` PATTERNS/SUMMARY, `docs/`, `.code-factory/`
specs and plans), so an unformatted excerpt failed `make verify` and the pre-commit
hook blocked commits that touched no code.

- **What.** `[tool.ruff.format] exclude = ["*.md"]` in `pyproject.toml`. Format
  only: `ruff check` already skips markdown. `*.py` is formatted and checked as before.
- **Explicit paths still format.** No `force-exclude`, so `uv run ruff format x.md`
  still rewrites a file on request; `make verify`/`make fmt` pass `.` and the
  pre-commit `ruff-format` hook takes only Python files.
- **Rollback.** Delete the table.

Not chosen: excluding only `.planning` (leaves `docs/` and `.code-factory/` with the
same blocker); keeping fence formatting and making executors run `ruff format` on
markdown (rewrites quoted excerpts, one more step agents forget).

Reason: prose excerpts are not code; a style gate on them blocked unrelated commits.
Operator decision (2026-11-14).
~~~
</l40_entry_verbatim>

<tasks>

<task type="tracer">
  <name>Task 1: Tracer — ruff format skips markdown, still checks Python (pyproject.toml)</name>
  <files>pyproject.toml</files>
  <precondition>`uv run ruff --version` prints `ruff 0.17.4` (the version the spec checks were validated against).</precondition>
  <read_first>pyproject.toml (the `[tool.ruff]` and `[tool.ruff.lint]` tables), Makefile (`lint` target), .pre-commit-config.yaml (`ruff-format` hook has `types: [python]`)</read_first>
  <action>Spec step 1, approved-plan step 1. This is the whole end-to-end path: ruff config in pyproject.toml, read by `uv run ruff format --check .` in the Makefile `lint` target. In `pyproject.toml`, directly after the line `extend-exclude = [".claude/worktrees"]` (end of the `[tool.ruff]` table), insert one blank line, then the line `[tool.ruff.format]`, then the line `exclude = ["*.md"]`, so the existing blank line still separates it from `[tool.ruff.lint]` (see "Target shape after Task 1" in context). Use `exclude` under `[tool.ruff.format]`, not `extend-exclude` under `[tool.ruff]`: the format-only table leaves `ruff check` untouched (it already reports no Python files for markdown) and keeps `*.py` formatted exactly as before. Keep `extend-exclude = [".claude/worktrees"]` as is. Nothing else in the file changes. Do not run `make fmt` or `ruff format` on any markdown. Do NOT commit in this task: all three changes land in the single Task 3 commit.</action>
  <verify>
    <automated>grep -A1 -E '^\[tool\.ruff\.format\]$' pyproject.toml && mkdir -p .planning/zzprobe docs/zzprobe .code-factory/zzprobe && for d in .planning/zzprobe docs/zzprobe .code-factory/zzprobe; do printf '# t\n\n```python\nx=1\n```\n' > $d/p.md; done; uv run ruff format --check . >/dev/null 2>&1; echo rc=$?; rm -r .planning/zzprobe docs/zzprobe .code-factory/zzprobe; printf 'x=1\n' > tests/zz_fmt_probe.py; uv run ruff format --check . 2>&1 | grep -c 'tests/zz_fmt_probe.py'; rm tests/zz_fmt_probe.py; git diff --stat -- pyproject.toml; git status --short</automated>
  </verify>
  <done>Spec check 3: the grep prints `[tool.ruff.format]` then `exclude = ["*.md"]`. Spec check 1 prints `rc=0` (was `rc=1` at HEAD). Spec check 2 prints a number >= 1. `git diff --stat` shows `pyproject.toml | 3 +++` (3 insertions, 0 deletions). `git status --short` shows only ` M pyproject.toml` and `?? .code-factory/T-0040/` (plus untracked `.planning/quick/` files); no probe files remain.</done>
</task>

<task type="auto">
  <name>Task 2: Log L40 and resolve the debt item</name>
  <files>docs/architecture/decision_log.md, docs/tech_debt/active/2026-11-07-ruff-formats-planning-markdown.md, docs/tech_debt/resolved/2026-11-07-ruff-formats-planning-markdown.md</files>
  <read_first>docs/architecture/decision_log.md (only the L39 entry at the end, from the line `## L39 — Publish keeps base-owned paths at the base version`), docs/tech_debt/active/2026-11-07-ruff-formats-planning-markdown.md</read_first>
  <action>Spec "Decision log" and "Debt bookkeeping", approved-plan steps 2 and 3. (a) Append the L40 entry to the end of `docs/architecture/decision_log.md`: one blank line after the final L39 line `Operator decision (2026-11-14).`, then the text in the `l40_entry_verbatim` section of this plan, copied byte for byte, ending with a single trailing newline. Use the Edit tool anchored on the last two L39 lines (`Reason: several task PRs must merge one after another with no hand-resolved` / `conflicts. Operator decision (2026-11-14).`) so nothing else in the 1900-line file moves; do not Write the whole file. (b) Run `git mv docs/tech_debt/active/2026-11-07-ruff-formats-planning-markdown.md docs/tech_debt/resolved/`. In the moved file change the line `Status: active` to `Status: resolved` and insert directly below it the line `Resolved in: T-0040 commit "chore(ruff): skip markdown in ruff format"` (repo convention in `resolved/`). Leave the rest of the body as is, including the trailing HTML comment; there is no INDEX row to move (L35). Keep `Severity: must` and `Effort: high` so the label scan in `make verify` still passes. Do NOT commit in this task.</action>
  <verify>
    <automated>grep -ciE '^## L40 .*markdown' docs/architecture/decision_log.md; test -f docs/tech_debt/resolved/2026-11-07-ruff-formats-planning-markdown.md && test ! -e docs/tech_debt/active/2026-11-07-ruff-formats-planning-markdown.md && grep -c -E '^(Status: resolved|Resolved in: .+)$' docs/tech_debt/resolved/2026-11-07-ruff-formats-planning-markdown.md; grep -m1 '^Status:' docs/tech_debt/resolved/2026-11-07-ruff-formats-planning-markdown.md; make -s debt.list | grep -c 'docs/tech_debt/resolved/2026-11-07-ruff-formats-planning-markdown.md'; git diff --numstat -- docs/architecture/decision_log.md</automated>
  </verify>
  <done>Spec check 4 prints `1` (was `0`). Spec check 5 prints `2` (was absent). The first `Status:` line is `Status: resolved`. `make -s debt.list` lists the file under resolved (count `1`, was `0`). `git diff --numstat` for the decision log shows only added lines (deletions `0`), about 22 insertions.</done>
</task>

<task type="auto">
  <name>Task 3: Gate with make verify and land the single commit</name>
  <files>pyproject.toml, docs/architecture/decision_log.md, docs/tech_debt/resolved/2026-11-07-ruff-formats-planning-markdown.md</files>
  <action>Spec check 6, approved-plan step 4. (a) Run `make verify; echo rc=$?` with a 600000 ms Bash timeout (~7 min). It must end with `rc=0`; if it fails, fix the cause inside the three in-scope files only and rerun. Record the exact result line for the summary (CLAUDE.md gate rule). (b) Stage exactly the three changes by path: `git add pyproject.toml docs/architecture/decision_log.md docs/tech_debt/resolved/2026-11-07-ruff-formats-planning-markdown.md` (the `git mv` already staged the old path's removal). Never `git add -A` or `git add .`: `.code-factory/T-0040/` is runner-owned and `.planning/quick/` docs are committed by the quick orchestrator. Confirm `git diff --cached --name-status` lists exactly `M pyproject.toml`, `M docs/architecture/decision_log.md` and one `R` rename line for the debt file. (c) Commit with subject `chore(ruff): skip markdown in ruff format`, a short normal-prose body (Conventional Commits, not caveman) naming the exclude, L40 and the resolved debt item, ending with the trailer line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Run the commit with a 600000 ms timeout because the pre-commit `verify` hook runs `make verify` again. Never pass `--no-verify`. If the hook fails, no commit was made: fix, re-stage, and commit again (no `--amend` on another commit). Rollback path: `git revert` of this one commit undoes all three changes together.</action>
  <verify>
    <automated>git log -1 --format=%s; git show --shortstat --format= HEAD; git show --name-status --format= HEAD; git status --short</automated>
  </verify>
  <done>`make verify; echo rc=$?` ended with `rc=0` (spec check 6). `git log -1 --format=%s` prints `chore(ruff): skip markdown in ruff format`. `git show --shortstat` reads `3 files changed`; name-status lists `M pyproject.toml`, `M docs/architecture/decision_log.md`, and `R` from `docs/tech_debt/active/` to `docs/tech_debt/resolved/` for `2026-11-07-ruff-formats-planning-markdown.md`. `git status --short` shows nothing staged or modified in tracked files; only untracked `.code-factory/T-0040/` and `.planning/quick/` entries remain.</done>
</task>

</tasks>

<source_audit>

| Source | Item | Covered by |
|---|---|---|
| GOAL | `make verify` stops failing on python fences in markdown | Task 1 (checks 1-3), Task 3 (check 6) |
| REQ | T-0040 | Tasks 1-3 |
| SPEC | `[tool.ruff.format] exclude = ["*.md"]` after `[tool.ruff]`, `extend-exclude` kept | Task 1 |
| SPEC | Python files still formatted/checked | Task 1 (check 2) |
| SPEC | L40 entry: what, why, not chosen, rollback, operator decision | Task 2 (verbatim text) |
| SPEC | Debt `git mv` to resolved, `Status: resolved`, `Resolved in:` line, same commit | Task 2 + Task 3 |
| SPEC | Acceptance checks 1-6 | Task 1 (1, 2, 3), Task 2 (4, 5), Task 3 (6) |
| APPROVED PLAN | One commit `chore(ruff): skip markdown in ruff format`; `git show --stat` shows only the three changes | Task 3 |
| SPEC non-goals | No Makefile / pre-commit / lint-rule change, no markdown reformat, no `force-exclude`, no tests | Excluded by design (objective) |
| RESEARCH | none (quick task, no research phase) | n/a |

No CONTEXT.md D-NN decisions exist for this quick task; the operator decision is the
approved spec and plan above. Planner checkpoints: API-coverage and schema gates do
not apply (no external API, no ORM files); assumption-delta has no roadmap phase to
scan (quick task), so it is skipped.

</source_audit>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| repo config -> dev gate | `pyproject.toml` controls what the `make verify` formatter gate sees; a too-broad exclude would silently weaken the gate |

## STRIDE Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation Plan |
|-----------|----------|-----------|----------|-------------|-----------------|
| T-261114-bms-01 | Tampering | `pyproject.toml` `[tool.ruff.format] exclude` | low | mitigate | Glob is `*.md` only and lives under the format table, so `ruff check` and `*.py` formatting are unchanged. Spec check 2 (Task 1 verify) proves an unformatted `tests/zz_fmt_probe.py` is still reported. |
| T-261114-bms-02 | Repudiation | single commit bundling config, L40 and debt resolve | low | mitigate | L40 records what, rollback and the operator decision; the debt file names the commit subject; one commit means one `git revert` restores all three. |
| T-261114-bms-SC | Tampering | npm/pip/cargo installs | low | accept | No package installs: `pyproject.toml` dependencies are untouched (Task 1 diff is 3 insertions in `[tool.ruff.format]` only). |
</threat_model>

<verification>
Run in order from the checkout root; the six spec acceptance checks are the gate:

1. Spec check 3: `grep -A1 -E '^\[tool\.ruff\.format\]$' pyproject.toml` -> second line `exclude = ["*.md"]`
2. Spec check 1: markdown probes in `.planning/zzprobe`, `docs/zzprobe`, `.code-factory/zzprobe` -> `rc=0`
3. Spec check 2: `tests/zz_fmt_probe.py` with `x=1` -> count >= 1
4. Spec check 4: `grep -ciE '^## L40 .*markdown' docs/architecture/decision_log.md` -> `1`
5. Spec check 5: resolved file present, active path absent, `Status:`/`Resolved in:` count -> `2`
6. Spec check 6: `make verify; echo rc=$?` -> last line `rc=0`
7. `git show --shortstat --format= HEAD` -> `3 files changed`; subject `chore(ruff): skip markdown in ruff format`
</verification>

<success_criteria>
- All six spec acceptance checks produce their expected output.
- Exactly one new commit, subject `chore(ruff): skip markdown in ruff format`, containing only `pyproject.toml`, `docs/architecture/decision_log.md` and the debt-file rename.
- No probe files left behind; `.code-factory/T-0040/` untouched.
- Summary states the `make verify` command and its result line, and that no new debt or idea item was filed (one debt item resolved: `docs/tech_debt/resolved/2026-11-07-ruff-formats-planning-markdown.md`).
</success_criteria>

<output>
Create `.planning/quick/261114-bms-t-0040-ruff-format-skips-markdown-exclud/261114-bms-SUMMARY.md` when done
</output>
