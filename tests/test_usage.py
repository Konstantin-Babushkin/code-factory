from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fakes import FakeUsageSource

from code_factory.models import (
    FactoryConfig,
    StageKind,
    StageSpec,
    T3Config,
    TargetConfig,
    TokenUsage,
    UsageLimitHit,
    VerifierConfig,
)
from code_factory.usage import (
    CompositeUsage,
    DefaultReaderMissing,
    UsageUnknown,
    run_models,
    run_provider,
)

CWD = Path("/fake/worktrees/cf-T-0001")
SINCE = datetime(2026, 11, 9, tzinfo=UTC)
CLAUDE = "claudeAgent"
CODEX = "codex"


def usage_at(cwd: Path, message_id: str = "msg-1") -> dict[Path, list[TokenUsage]]:
    return {
        cwd: [
            TokenUsage(
                message_id=message_id,
                model="m",
                at=SINCE,
                input_tokens=1,
                output_tokens=0,
                cache_write_tokens=0,
                cache_read_tokens=0,
            )
        ]
    }


def config_with(
    t3: T3Config | None = None, verifier: VerifierConfig | None = None
) -> FactoryConfig:
    return FactoryConfig(
        target=TargetConfig(repo_url="git@github.com:o/r.git"),
        t3=t3,
        verifier=verifier,
    )


def stage(kind: StageKind, *, verifier: bool = False) -> StageSpec:
    return StageSpec(
        name="s",
        kind=kind,
        prompt="s.md" if kind is StageKind.AGENT else None,
        run="true" if kind is StageKind.COMMAND else None,
        verifier=verifier,
    )


def test_usage_for_a_registered_provider_reads_that_provider() -> None:
    claude = FakeUsageSource(by_cwd=usage_at(CWD))
    composite = CompositeUsage({CLAUDE: claude}, default_provider=CLAUDE)

    result = composite.usage_for(CLAUDE, CWD, SINCE)

    assert result == claude.by_cwd[CWD]


def test_usage_for_a_provider_without_a_reader_is_unknown_and_asks_no_reader() -> None:
    claude = FakeUsageSource(by_cwd=usage_at(CWD))
    composite = CompositeUsage({CLAUDE: claude}, default_provider=CLAUDE)

    result = composite.usage_for(CODEX, CWD, SINCE)

    assert result == UsageUnknown(provider=CODEX)
    assert claude.asked_cwds == []


def test_usage_for_no_provider_uses_the_default_provider() -> None:
    claude = FakeUsageSource(by_cwd=usage_at(CWD))
    composite = CompositeUsage({CLAUDE: claude}, default_provider=CLAUDE)

    assert composite.usage_for(None, CWD, SINCE) == claude.by_cwd[CWD]


def test_reader_for_resolves_registered_missing_and_default() -> None:
    claude = FakeUsageSource()
    composite = CompositeUsage({CLAUDE: claude}, default_provider=CLAUDE)

    assert composite.reader_for(CLAUDE) is claude
    assert composite.reader_for(CODEX) is None
    assert composite.reader_for(None) is claude


def test_limit_hits_for_a_provider_without_a_reader_is_empty() -> None:
    claude = FakeUsageSource(hits_by_cwd={CWD: [UsageLimitHit(at=SINCE)]})
    composite = CompositeUsage({CLAUDE: claude}, default_provider=CLAUDE)

    assert composite.limit_hits_for(CODEX, CWD, SINCE) == []


def test_limit_hits_for_a_registered_provider_delegates_to_its_reader() -> None:
    hit = UsageLimitHit(at=SINCE)
    claude = FakeUsageSource(hits_by_cwd={CWD: [hit]})
    composite = CompositeUsage({CLAUDE: claude}, default_provider=CLAUDE)

    assert composite.limit_hits_for(CLAUDE, CWD, SINCE) == [hit]
    assert composite.limit_hits_for(None, CWD, SINCE) == [hit]
    assert composite.limit_hits_for(CLAUDE, Path("/other"), SINCE) == []


def test_fake_limit_hits_drop_hits_before_since() -> None:
    old = UsageLimitHit(at=SINCE - timedelta(minutes=1))
    claude = FakeUsageSource(hits_by_cwd={CWD: [old]})

    assert claude.limit_hits_for(CWD, SINCE) == []


def test_day_usage_counts_one_reader_registered_under_two_keys_once() -> None:
    shared = FakeUsageSource(by_cwd=usage_at(CWD))
    composite = CompositeUsage({CLAUDE: shared, "alias": shared}, default_provider=CLAUDE)

    assert composite.usage_since(SINCE) == shared.by_cwd[CWD]


def test_day_usage_sums_distinct_readers() -> None:
    claude = FakeUsageSource(by_cwd=usage_at(CWD, "msg-1"))
    codex = FakeUsageSource(by_cwd=usage_at(Path("/other"), "msg-2"))
    composite = CompositeUsage({CLAUDE: claude, CODEX: codex}, default_provider=CLAUDE)

    assert {u.message_id for u in composite.usage_since(SINCE)} == {"msg-1", "msg-2"}


def test_a_default_provider_without_a_reader_is_rejected() -> None:
    with pytest.raises(DefaultReaderMissing, match=CODEX):
        CompositeUsage({CLAUDE: FakeUsageSource()}, default_provider=CODEX)


IMPLEMENTER = T3Config(provider=CLAUDE, model="claude-opus-5-5")
CODEX_VERIFIER = VerifierConfig(provider=CODEX, model="gpt-5")


@pytest.mark.parametrize(
    ("spec", "config", "expected"),
    [
        pytest.param(
            stage(StageKind.AGENT, verifier=True),
            config_with(IMPLEMENTER, CODEX_VERIFIER),
            CODEX,
            id="verifier stage -> verifier provider",
        ),
        pytest.param(
            stage(StageKind.AGENT),
            config_with(IMPLEMENTER, CODEX_VERIFIER),
            CLAUDE,
            id="agent stage -> t3 provider",
        ),
        pytest.param(stage(StageKind.AGENT), config_with(), None, id="agent stage, no t3 -> None"),
        pytest.param(
            stage(StageKind.COMMAND), config_with(IMPLEMENTER), CLAUDE, id="command -> t3 provider"
        ),
        pytest.param(
            stage(StageKind.REBASE), config_with(IMPLEMENTER), CLAUDE, id="rebase -> t3 provider"
        ),
        pytest.param(
            stage(StageKind.AGENT, verifier=True),
            config_with(IMPLEMENTER),
            None,
            id="verifier stage, no verifier block -> None",
        ),
    ],
)
def test_run_provider_follows_the_stage_role(
    spec: StageSpec, config: FactoryConfig, expected: str | None
) -> None:
    assert run_provider(spec, config) == expected


def used(model: str, message_id: str = "msg") -> TokenUsage:
    return usage_at(CWD, message_id)[CWD][0].model_copy(update={"model": model})


@pytest.mark.parametrize(
    ("usages", "spec", "config", "expected"),
    [
        pytest.param(
            [used("b", "1"), used("a", "2"), used("b", "3")],
            stage(StageKind.AGENT),
            config_with(IMPLEMENTER),
            ["a", "b"],
            id="repeats collapse to sorted distinct",
        ),
        pytest.param([], stage(StageKind.AGENT), config_with(IMPLEMENTER), [], id="no usage"),
        pytest.param(
            UsageUnknown(CODEX),
            stage(StageKind.AGENT, verifier=True),
            config_with(IMPLEMENTER, CODEX_VERIFIER),
            [CODEX_VERIFIER.model],
            id="unknown on a verifier stage -> verifier model",
        ),
        pytest.param(
            UsageUnknown(CODEX),
            stage(StageKind.AGENT),
            config_with(IMPLEMENTER, CODEX_VERIFIER),
            [IMPLEMENTER.model],
            id="unknown on a plain agent stage -> implementer model",
        ),
        pytest.param(
            UsageUnknown(CODEX),
            stage(StageKind.AGENT, verifier=True),
            config_with(IMPLEMENTER),
            [],
            id="unknown with no configured model",
        ),
        pytest.param(
            UsageUnknown(CODEX),
            stage(StageKind.COMMAND),
            config_with(IMPLEMENTER),
            [],
            id="unknown on a command stage names no model",
        ),
    ],
)
def test_run_models_names_the_models_that_did_the_work(
    usages: list[TokenUsage] | UsageUnknown,
    spec: StageSpec,
    config: FactoryConfig,
    expected: list[str],
) -> None:
    assert run_models(usages, spec, config) == expected
