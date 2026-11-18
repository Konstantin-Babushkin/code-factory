from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Self

from code_factory.models import FrozenModel

TESTS_FIELD = "e2e_tests"
WAIVER_FIELD = "e2e_waiver"
NOTHING_DECLARED = "neither e2e tests nor a waiver declared"


class E2eFieldInvalid(ValueError):
    def __init__(self, field: str, expected: str) -> None:
        super().__init__(f"{field} must be {expected}")


class E2eDeclaration(FrozenModel):
    tests: list[str]
    waiver: str | None

    @classmethod
    def from_fields(cls, fields: Mapping[str, object]) -> Self:
        return cls(tests=_tests_of(fields), waiver=_waiver_of(fields))


def _tests_of(fields: Mapping[str, object]) -> list[str]:
    if TESTS_FIELD not in fields:
        return []
    value = fields[TESTS_FIELD]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise E2eFieldInvalid(TESTS_FIELD, "a list of strings")
    return list(value)


def _waiver_of(fields: Mapping[str, object]) -> str | None:
    value = fields.get(WAIVER_FIELD)
    if value is None or isinstance(value, str):
        return value
    raise E2eFieldInvalid(WAIVER_FIELD, "a string or null")


@dataclass(frozen=True, slots=True)
class RunSuite:
    command: str
    tests: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Waived:
    reason: str


@dataclass(frozen=True, slots=True)
class Rejected:
    reason: str


@dataclass(frozen=True, slots=True)
class NoSuiteConfigured:
    pass


type E2eAction = RunSuite | Waived | Rejected | NoSuiteConfigured


def decide_e2e(
    declaration: E2eDeclaration,
    changed_files: Sequence[str],
    e2e_command: str | None,
) -> E2eAction:
    waiver = (declaration.waiver or "").strip()
    if waiver:
        return Waived(reason=waiver)
    if not declaration.tests:
        return Rejected(reason=NOTHING_DECLARED)
    untouched = [test for test in declaration.tests if test not in changed_files]
    if untouched:
        return Rejected(
            reason=f"declared e2e tests not changed in this task: {', '.join(untouched)}"
        )
    if e2e_command is None:
        return NoSuiteConfigured()
    return RunSuite(command=e2e_command, tests=tuple(declaration.tests))
