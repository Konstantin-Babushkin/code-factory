# claude transcript fixtures

Shape of `~/.claude/projects/<encoded cwd>/<session>.jsonl` written by Claude
Code inside the `factory` container. Message content is emptied, ids and cwd
are placeholders, every key name and usage number shape is kept. A `derived`
file was built by hand from the shape probed on 2026-11-09, never produced by a
real run: replace it with a recorded one when the `factory` container is up
(see docs/tech_debt/active).

| File | Status | Producing command |
|------|--------|-------------------|
| session_sample.jsonl | derived | shape of `docker exec factory sh -c 'ls ~/.claude/projects/*/*.jsonl'` files from the Phase 2 smoke threads; container was down on 2026-11-09 |
