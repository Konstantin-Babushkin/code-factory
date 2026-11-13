---
phase: quick-261113-8q6-t-0023-pr-body-length-cap
verified: 2026-11-13T00:00:00Z
status: passed
score: 4/4 must-haves verified
covered_files:
  - ".planning/quick/261113-8q6-t-0023-pr-body-length-cap/261113-8q6-PLAN.md"
  - "docs/tech_debt/INDEX.md"
  - "docs/tech_debt/resolved/2026-11-11-pr-body-has-no-length-cap.md"
  - "src/code_factory/render.py"
  - "tests/test_render.py"
covered_digest: "v4:sha256:f2a113c66c21ed1d8f64f4c77129e92facfad63a3432e16aaba8f6df7e7f91af"
behavior_unverified: 0
overrides_applied: 0
---

# Quick 261113-8q6 (T-0023): PR body length cap, verification report

**Goal (spec):** render_pr_body never returns a PR body GitHub would reject for length: each artifact
block (Details sections and old-style `$<artifact>` placeholder values) is clipped at
ARTIFACT_LIMIT = 10000 with a pointer line, and the whole body is clipped at BODY_LIMIT = 65000 as a backstop.
**Status:** passed
**Re-verification:** No, initial verification. Uncommitted working tree.

## Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | render_pr_body output is at most BODY_LIMIT (65000) characters | VERIFIED | `render.py` `_clip_body` returns `text[:BODY_LIMIT-len(tail)] + tail`, so the result is exactly 65000 chars when clipped. It runs last on the full substituted body, so it bounds every input: template text, summary, notes, debt_source, brief, details. Probed: huge debt_source gives 65000, a 200k template gives 65000, 65000-char input is unchanged, 65001 gives 65000. Test `test_many_large_artifacts_keep_the_body_under_the_body_limit` passes. AC3 `True True` |
| 2 | An artifact block over ARTIFACT_LIMIT is cut on a line boundary and followed by a pointer naming `code-factory show <id>` and artifacts/<name>.json | VERIFIED | `_clip_block` (rfind `\n` within the first `limit` chars; if there is no newline, the cut is at the limit). It is applied in `_details_block` to each `artifact_markdown(artifact)` and in `render_pr_body` to every `inputs.artifacts` value (old-style placeholders, brief included). Tests: `..._clipped_at_a_line_with_a_pointer`, `..._old_style_placeholder_is_clipped...`, `..._no_newline_is_cut_at_the_limit` pass. AC1 `True True True True True`, AC4 `True True` |
| 3 | Blocks at or under the limit are unchanged | VERIFIED | `if len(text) <= limit: return text`. Test `test_an_artifact_block_at_the_limit_is_unchanged` asserts the block is exactly 10000 chars and appears verbatim. AC2 `False 3` |
| 4 | The debt item is resolved, moved to resolved/, and the INDEX row moved | VERIFIED | `git status` shows a rename from active/ to resolved/. It has `Status: resolved` and `Resolved in: T-0023 commit "fix(render): ..."`, the same form as existing resolved items. The row moved from `## Active` to the top of `## Resolved`. AC6 prints `1`/`1` and exits 0 |

**Score:** 4/4 truths verified (0 present, behavior-unverified)

## Required Artifacts

| Artifact | Status | Details |
|----------|--------|---------|
| `src/code_factory/render.py` | VERIFIED | Constants ARTIFACT_LIMIT, BODY_LIMIT and CLIP_MARK (U+2026). Pure helpers `_clip_block` and `_clip_body`, wired into `_details_block` and `render_pr_body`. ruff, format and mypy are clean |
| `tests/test_render.py` | VERIFIED | 5 new tests. The full file passes: 48 passed |
| `docs/tech_debt/resolved/2026-11-11-pr-body-has-no-length-cap.md` | VERIFIED | Moved, status flipped |

## Key Link Verification

| From | To | Status | Details |
|------|----|--------|---------|
| `tick._render_pr_body` | `render.render_pr_body` | WIRED | tick.py:768 calls `render_pr_body(pipeline.prompts[stage.name], inputs)`, unchanged. tick still builds unclipped `artifacts` (incl. brief via `read_brief`) and `consumed`, and render clips both paths |

## Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Render tests | `uv run pytest tests/test_render.py -q` | `48 passed in 0.61s` | PASS |
| AC1 | spec script 1 | `True True True True True` | PASS |
| AC2 | spec script 2 | `False 3` | PASS |
| AC3 | spec script 3 | `True True` | PASS |
| AC4 | spec script 4 | `True True` | PASS |
| AC5 | `make verify` | not run here by instruction (running elsewhere) | SKIP |
| AC6 | spec shell check | `1`, `1`, exit 0 | PASS |
| Lint/types on changed files | `ruff check`, `ruff format --check`, `mypy render.py` | clean | PASS |

## Edge-case probes (length guarantee)

| Input | Result | Note |
|-------|--------|------|
| 500k-char summary and 5 x 500k notes | body 602 chars | Already clipped by SUMMARY_LIMIT/NOTE_LIMIT. Spec non-goal |
| 300k-char brief via old-style `$brief` | 10084 chars, pointer names `artifacts/brief.json` | Spec accepts the pointer naming brief.json |
| 300k-char debt_source | 65000 | Body backstop catches it |
| 200k-char template literal | 65000 | Body backstop catches it |
| 40 artifacts just over 10000 each | all clipped, body 3365 | see Info 1 |
| 12 large artifacts of astral emoji, multi-line | 65000 code points = 126263 UTF-16 units | see Info 2 |
| 70k-char task id | 265001 | see Info 3. Unrealistic |

## Anti-Patterns Found

None. There are no TBD/FIXME/XXX/TODO/HACK markers in the changed files.

### Info (non-blocking, no action required by spec)

1. **A single line longer than the limit drops the whole field.** If an artifact's markdown is one header
   line plus one long line (for example `- text: ` + 10000 chars), the last newline in the prefix is the one
   after `**name**`. The block becomes the header plus the pointer, and the field disappears from the PR. This is
   what spec decision 3 says ("cut back to the last newline inside that prefix"). The full text stays reachable
   through the pointer.
2. **Length is counted in code points (spec decision 5).** A body made mostly of astral characters (emoji) can be
   65000 code points but about 126k UTF-16 units. If GitHub counts in UTF-16 or bytes, such a body could still
   be rejected. This is an accepted spec assumption, and real artifact text is mostly ASCII. Revisit if a
   rejection happens.
3. **The tail is longer than BODY_LIMIT when task ids are huge.** `_clip_body` assumes `len(tail) < BODY_LIMIT`.
   With a task id near 65k chars the slice index goes negative and the bound fails. Task ids are short (`T-NNNN-...`),
   so this does not happen in practice.
4. **An unclosed construct can appear after a block clip.** A clipped multi-line value that contained a code
   fence (```` ``` ````) could leave the fence open inside `<details>`, so the rest of the details would render as
   code. This affects rendering only, not length.

## Plan deviation

The plan's test 5 (no-newline cut) used a Details block. That always has a newline after its `**name**` header,
so the "no newline" path cannot run there. The test now uses an old-style single-line `$spec` placeholder
(`"q" * 30000`) and asserts the exact output `"q"*10000 + "\n<pointer>, file artifacts/spec.json\n"`.
This is valid and exercises the intended branch.

## Human Verification Required

None.

## Gaps Summary

No gaps. The spec goal holds in code. The body backstop makes `len(body) <= 65000` unconditional for every
realistic input, and the per-block clip covers both the Details sections and the old-style placeholders.
AC5 (`make verify`) was not executed in this verification, per instruction. Its result comes from the separate
run. The commit is still pending, and the debt item's `Resolved in:` uses the commit-title form, which matches
existing resolved items.

---

_Verified: 2026-11-13_
_Verifier: Claude (gsd-verifier)_
