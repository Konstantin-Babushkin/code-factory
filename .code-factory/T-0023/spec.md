# T-0023 spec: PR body has no length cap

Source: docs/tech_debt/active/2026-11-11-pr-body-has-no-length-cap.md (Severity must, Effort low).

## Goal

render_pr_body never returns a PR body GitHub would reject for length: each artifact block (Details sections and old-style $<artifact> placeholder values) is clipped at ARTIFACT_LIMIT = 10000 characters with a pointer line, and the whole rendered body is clipped at BODY_LIMIT = 65000 characters as a backstop.

## Current behavior (read from code)

- `src/code_factory/render.py` `render_pr_body` substitutes `inputs.artifacts` (old-style `$spec`, `$verdict`, ... and raw `$brief`)
  and `$details` (`_details_block` joins `artifact_markdown(a)` for every consumed artifact). No length limit anywhere.
- `src/code_factory/tick.py` `_render_pr_body` builds `PrBodyInputs`; `stages/publish_pr.py` passes `ctx.message` as the body to
  `create_draft_pr`. GitHub rejects bodies over 65536 characters, so the publish run fails and, after retries, the task.
- The default pipeline's publish stage consumes `[spec, implementation, verify_log, verdict, acceptance_report]`;
  `acceptance_report.cases` is the likeliest to be long.

## Decisions

1. All clipping lives in `render.py` (pure). `tick.py`, `publish_pr.py` and the GitHub client do not change.
2. New module constants in `render.py`: `ARTIFACT_LIMIT = 10000`, `BODY_LIMIT = 65000` (margin under GitHub's 65536).
   Five default artifacts at the cap plus the summary/notes fit under BODY_LIMIT.
3. Per-block clip. A block longer than ARTIFACT_LIMIT keeps its first ARTIFACT_LIMIT characters, cut back to the last
   newline inside that prefix (so no half line; if the prefix has no newline, cut at the limit), then gets one more line:
   `… clipped; full text: `code-factory show <task id>`, file artifacts/<artifact name>.json`
   (literal U+2026 then ` clipped; full text: `, the task id inside backticks, `, file artifacts/<name>.json`).
   Applied to each section inside `$details` and to each value of `inputs.artifacts` used by old-style placeholders
   (the brief included; its pointer names `artifacts/brief.json`, accepted though the brief lives in brief.md — see open questions).
   A block at or under the limit is unchanged byte for byte.
4. Whole-body backstop. After the existing BLANK_RUNS/strip step, if the body is longer than BODY_LIMIT, cut it so that
   cut text + `\n… clipped; full text: `code-factory show <task id>`\n` is at most BODY_LIMIT characters.
   The body then ends with that pointer line (a trailing newline is fine). An unclosed `<details>` in that rare case is accepted.
5. Length is Python `len()` (code points), matching GitHub's character count.
6. Log line: none in render (pure function). No new log branch is required; ASSUMPTION: the existing `pr created` log is enough,
   since the body text itself shows the clip.
7. Tests in `tests/test_render.py`: a block over the limit is clipped at a line boundary with the pointer; a block at the limit is
   untouched; old-style placeholder clipped; many large artifacts give `len(body) <= BODY_LIMIT` ending with the body pointer.
8. Resolve the debt item in the same commit: `Status: resolved`, `Resolved in: <sha>`, `git mv` to `docs/tech_debt/resolved/`,
   move its INDEX row from `## Active` to `## Resolved`.

## Non-goals

- Changing `code-factory show` to print every artifact (today it prints brief, spec, verdict, journal). The pointer also names the
  artifact file so the operator can find the full text.
- Clipping agent stage prompts, notes or summary (already clipped by NOTE_LIMIT/SUMMARY_LIMIT).
- Retrying or handling a GitHub length rejection in the GitHub client.
- Making the limits configurable per pipeline.

## Acceptance checks

1. From the repo root, run:
uv run python - <<'EOF'
from code_factory.models import PrRole, StageKind
from code_factory.pipeline import read_prompt
from code_factory.render import PrArtifact, PrBodyInputs, artifact_markdown, render_pr_body
spec = PrArtifact("spec", StageKind.AGENT, {"reviewer_summary": "Short summary.", "goal": "small goal"}, {"reviewer_summary": PrRole.SUMMARY})
cases = [f"check {i}: run the thing | observed: " + "x" * 80 + " | pass" for i in range(3000)]
report = PrArtifact("acceptance_report", StageKind.AGENT, {"cases": cases}, {})
arts = (spec, report)
b = render_pr_body(read_prompt("pr_body.md", ()) or "", PrBodyInputs("T-0001", {a.name: artifact_markdown(a) for a in arts}, 1.0, 3, consumed=arts, has_gates=True))
print(len(b) <= 65536, b.startswith("Short summary."), "- goal: small goal" in b, b.count("clipped; full text: `code-factory show T-0001`, file artifacts/acceptance_report.json") == 1, b.rstrip().endswith("</details>"))
EOF
-> expected: the last output line is exactly `True True True True True` (body within 65536 chars, summary line first, small spec block intact, exactly one clip pointer naming the acceptance_report artifact, Details block still closed).

2. From the repo root, run:
uv run python - <<'EOF'
from code_factory.models import StageKind
from code_factory.pipeline import read_prompt
from code_factory.render import PrArtifact, PrBodyInputs, artifact_markdown, render_pr_body
arts = tuple(PrArtifact(f"a{i}", StageKind.AGENT, {"text": "y" * 9000}, {}) for i in range(3))
b = render_pr_body(read_prompt("pr_body.md", ()) or "", PrBodyInputs("T-0001", {a.name: artifact_markdown(a) for a in arts}, 1.0, 3, consumed=arts, has_gates=True))
print("clipped" in b, b.count("y" * 9000))
EOF
-> expected: the last output line is exactly `False 3` (three 9000-char artifacts are under the per-block cap, so nothing is clipped and each appears in full).

3. From the repo root, run:
uv run python - <<'EOF'
from code_factory.models import StageKind
from code_factory.pipeline import read_prompt
from code_factory.render import PrArtifact, PrBodyInputs, artifact_markdown, render_pr_body
arts = tuple(PrArtifact(f"a{i}", StageKind.AGENT, {"lines": ["z" * 100] * 500}, {}) for i in range(12))
b = render_pr_body(read_prompt("pr_body.md", ()) or "", PrBodyInputs("T-0001", {a.name: artifact_markdown(a) for a in arts}, 1.0, 3, consumed=arts, has_gates=True))
print(len(b) <= 65536, b.rstrip().endswith("clipped; full text: `code-factory show T-0001`"))
EOF
-> expected: the last output line is exactly `True True` (twelve large artifacts still give a body within 65536 chars, ending with the whole-body clip pointer).

4. From the repo root, run:
uv run python - <<'EOF'
from code_factory.render import PrBodyInputs, render_pr_body
b = render_pr_body("$task\n\n$spec", PrBodyInputs("T-0001", {"spec": "- goal: g\n" * 20000}, 1.0, 3))
print(len(b) <= 65536, "clipped; full text: `code-factory show T-0001`, file artifacts/spec.json" in b)
EOF
-> expected: the last output line is exactly `True True` (an old-style template placeholder like $spec is clipped with the same pointer).

5. From the repo root, run: `make verify; echo EXIT=$?` -> expected: the last line is `EXIT=0`, and the pytest summary line above it reports passed tests and no `failed` or `error`.

6. From the repo root, run: `test -f docs/tech_debt/resolved/2026-11-11-pr-body-has-no-length-cap.md && test ! -e docs/tech_debt/active/2026-11-11-pr-body-has-no-length-cap.md && grep -c '^Status: resolved' docs/tech_debt/resolved/2026-11-11-pr-body-has-no-length-cap.md && sed -n '/^## Resolved/,$p' docs/tech_debt/INDEX.md | grep -c 'resolved/2026-11-11-pr-body-has-no-length-cap.md'` -> expected: two lines, `1` and `1`, and exit status 0.

## Open questions

- `code-factory show` does not print acceptance_report/implementation; the pointer's file name covers that. Extending `show` is a
  separate idea if wanted.
