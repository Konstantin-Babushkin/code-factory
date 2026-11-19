from code_factory.models import ModelPrice, T3Config, VerifierConfig

CLAUDE_PROVIDER = "claudeAgent"
IMPLEMENTER = T3Config(provider=CLAUDE_PROVIDER, model="claude-sonnet-5-5")
VERIFIER = VerifierConfig(provider=CLAUDE_PROVIDER, model="claude-opus-5-5")

# USD per 1M tokens, copied from platform.claude.com/docs/en/about-claude/pricing on 2026-11-17.
# cache_write is the 5-minute write rate. Haiku is priced in two tiers by prompt length; the
# higher tier is used so a cost is never under-counted. It is listed because Claude Code runs
# background work on it and D-13 refuses a tick for any unpriced model with real tokens (L24).
PRICES: dict[str, ModelPrice] = {
    "claude-sonnet-5-5": ModelPrice(input=2, output=10, cache_write=2.5, cache_read=0.1),
    "claude-opus-5-5": ModelPrice(input=4, output=20, cache_write=5, cache_read=0.2),
    "claude-haiku-5-5": ModelPrice(input=0.5, output=2.5, cache_write=0.625, cache_read=0.05),
}
