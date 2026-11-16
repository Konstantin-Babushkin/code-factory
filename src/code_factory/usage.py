from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from code_factory.models import (
    FactoryConfig,
    StageKind,
    StageSpec,
    TokenUsage,
    UsageLimitHit,
)
from code_factory.ports import UsageSource


class DefaultReaderMissing(ValueError):
    def __init__(self, provider: str) -> None:
        super().__init__(f"default usage provider {provider} has no registered reader")
        self.provider = provider


@dataclass(frozen=True)
class UsageUnknown:
    provider: str


@dataclass(frozen=True)
class CompositeUsage:
    readers: Mapping[str, UsageSource]
    default_provider: str

    def __post_init__(self) -> None:
        if self.default_provider not in self.readers:
            raise DefaultReaderMissing(self.default_provider)

    def reader_for(self, provider: str | None) -> UsageSource | None:
        return self.readers.get(self.default_provider if provider is None else provider)

    def usage_for(
        self, provider: str | None, cwd: Path, since: datetime
    ) -> list[TokenUsage] | UsageUnknown:
        reader = self.reader_for(provider)
        if reader is None:
            return UsageUnknown(provider=provider or self.default_provider)
        return reader.usage_for(cwd, since)

    def limit_hits_for(
        self, provider: str | None, cwd: Path, since: datetime
    ) -> list[UsageLimitHit]:
        reader = self.reader_for(provider)
        return [] if reader is None else reader.limit_hits_for(cwd, since)

    def usage_since(self, since: datetime) -> list[TokenUsage]:
        distinct = {id(reader): reader for reader in self.readers.values()}
        return [usage for reader in distinct.values() for usage in reader.usage_since(since)]


def run_provider(stage: StageSpec, config: FactoryConfig) -> str | None:
    chosen = config.verifier if stage.verifier else config.t3
    return None if chosen is None else chosen.provider


def run_models(
    usages: list[TokenUsage] | UsageUnknown, stage: StageSpec, config: FactoryConfig
) -> list[str]:
    if not isinstance(usages, UsageUnknown):
        return sorted({usage.model for usage in usages})
    chosen = config.verifier if stage.verifier else config.t3
    if chosen is None or stage.kind is not StageKind.AGENT:
        return []
    return [chosen.model]
