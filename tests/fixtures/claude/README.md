# claude transcript fixtures

Sanitized copies of real `~/.claude/projects/<encoded cwd>/<session>.jsonl` files
written by Claude Code inside the `factory` container. `sanitize.py` keeps only
`assistant`, `user` and `cost-state` lines, empties every `message.content`, drops
`toolUseResult` and `wireToolInputs`, sets every `cwd` to the test `CWD`, and swaps
ids (`message.id`, `sessionId`, `uuid`, ...) for stable placeholders numbered by first
appearance, so repeated ids stay repeated. Every other key and every usage number is
kept. Running it on its own output gives the same bytes.

The `cost-state` line is Claude Code's own per-model token total for the session;
`test_fixture_usage_matches_cost_state_totals` pins the reader to it.

| File | Status | Producing command |
|------|--------|-------------------|
| session_sample.jsonl | recorded | `uv run python tests/fixtures/claude/sanitize.py ~/.claude/projects/-factory-repos-code-factory/0aa705b9-e4d7-4c8b-a6a1-58c93f4516f3.jsonl > tests/fixtures/claude/session_sample.jsonl` (factory container, 2026-11-16) |
