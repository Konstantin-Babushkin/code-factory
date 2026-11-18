import pytest

from code_factory.e2e import (
    E2eAction,
    E2eDeclaration,
    E2eFieldInvalid,
    NoSuiteConfigured,
    Rejected,
    RunSuite,
    Waived,
    decide_e2e,
)

COMMAND = "make e2e"
SUITE = "tests/e2e/test_login.py"
OTHER_SUITE = "tests/e2e/test_logout.py"


@pytest.mark.parametrize(
    ("declaration", "changed_files", "e2e_command", "expected"),
    [
        pytest.param(
            E2eDeclaration(tests=[], waiver="docs only"),
            [],
            COMMAND,
            Waived(reason="docs only"),
            id="waiver wins and ignores the command",
        ),
        pytest.param(
            E2eDeclaration(tests=[SUITE, OTHER_SUITE], waiver=None),
            [SUITE, OTHER_SUITE, "src/app.py"],
            COMMAND,
            RunSuite(command=COMMAND, tests=(SUITE, OTHER_SUITE)),
            id="tests all touched plus a command runs the suite",
        ),
        pytest.param(
            E2eDeclaration(tests=[SUITE, OTHER_SUITE], waiver=None),
            [SUITE, "src/app.py"],
            COMMAND,
            Rejected(reason=f"declared e2e tests not changed in this task: {OTHER_SUITE}"),
            id="declared test not in the diff is rejected and named",
        ),
        pytest.param(
            E2eDeclaration(tests=[SUITE], waiver=None),
            [SUITE],
            None,
            NoSuiteConfigured(),
            id="tests all touched without a command has no suite configured",
        ),
        pytest.param(
            E2eDeclaration(tests=[], waiver="no ui change"),
            [],
            None,
            Waived(reason="no ui change"),
            id="waiver without a command still waives",
        ),
        pytest.param(
            E2eDeclaration(tests=[], waiver=None),
            [SUITE],
            COMMAND,
            Rejected(reason="neither e2e tests nor a waiver declared"),
            id="empty declaration is rejected",
        ),
        pytest.param(
            E2eDeclaration(tests=[], waiver="   "),
            [],
            COMMAND,
            Rejected(reason="neither e2e tests nor a waiver declared"),
            id="blank waiver counts as no waiver",
        ),
    ],
)
def test_decide_e2e(
    declaration: E2eDeclaration,
    changed_files: list[str],
    e2e_command: str | None,
    expected: E2eAction,
) -> None:
    assert decide_e2e(declaration, changed_files, e2e_command) == expected


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        pytest.param(
            {"e2e_tests": [SUITE], "e2e_waiver": None},
            E2eDeclaration(tests=[SUITE], waiver=None),
            id="tests declared",
        ),
        pytest.param(
            {"e2e_tests": [], "e2e_waiver": "docs only"},
            E2eDeclaration(tests=[], waiver="docs only"),
            id="waiver declared",
        ),
        pytest.param(
            {"outcome": "ok"},
            E2eDeclaration(tests=[], waiver=None),
            id="missing keys mean empty tests and no waiver",
        ),
    ],
)
def test_from_fields(fields: dict[str, object], expected: E2eDeclaration) -> None:
    assert E2eDeclaration.from_fields(fields) == expected


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"e2e_tests": SUITE}, id="tests as a bare string"),
        pytest.param({"e2e_tests": [SUITE, 3]}, id="tests with a non-string item"),
        pytest.param({"e2e_tests": None}, id="tests as null"),
        pytest.param({"e2e_waiver": ["docs only"]}, id="waiver as a list"),
        pytest.param({"e2e_waiver": 7}, id="waiver as a number"),
    ],
)
def test_from_fields_rejects_wrong_types(fields: dict[str, object]) -> None:
    with pytest.raises(E2eFieldInvalid):
        E2eDeclaration.from_fields(fields)
