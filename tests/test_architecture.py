import ast
from collections.abc import Callable
from pathlib import Path

from code_factory import lifecycle, status
from code_factory.pipeline import default_stages
from code_factory.status import Status

LIFECYCLE_IMPORT_ALLOWLIST = {
    "code_factory.models",
    "code_factory.status",
    "dataclasses",
    "enum",
    "typing",
    "collections.abc",
}
STATUS_IMPORT_ALLOWLIST = {"enum"}
PACKAGE_DIR = Path(lifecycle.__file__).parent
NAME_EXEMPT_DIRS = {"clients"}
STATUS_EXEMPT_FILES = {"status.py", "lifecycle.py"}
KIND_ENUM_CLASS = "StageKind"


def imported_modules(source: str) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            modules.add("." * node.level + (node.module or ""))
    return modules


def test_lifecycle_imports_only_allowlisted_modules() -> None:
    modules = imported_modules(Path(lifecycle.__file__).read_text())

    assert modules <= LIFECYCLE_IMPORT_ALLOWLIST
    assert "code_factory.models" in modules


def test_status_module_imports_only_enum() -> None:
    modules = imported_modules(Path(status.__file__).read_text())

    assert modules <= STATUS_IMPORT_ALLOWLIST
    assert "enum" in modules


def test_import_scan_catches_nested_relative_and_package_imports() -> None:
    source = "def f():\n    import json\n    from . import x\n    from code_factory import models\n"

    assert imported_modules(source) == {"json", ".", "code_factory"}


def default_stage_ids() -> frozenset[str]:
    return frozenset(stage.name for stage in default_stages())


def status_names() -> frozenset[str]:
    return frozenset(member.value for member in Status)


def stage_kind_member_values(tree: ast.AST) -> set[ast.Constant]:
    values: set[ast.Constant] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == KIND_ENUM_CLASS:
            values.update(
                stmt.value
                for stmt in node.body
                if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Constant)
            )
    return values


def stage_id_findings(source: str) -> list[str]:
    tree = ast.parse(source)
    skipped = stage_kind_member_values(tree)
    forbidden = default_stage_ids()
    hits = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value in forbidden
        and node not in skipped
    ]
    return [f"{node.lineno}: {node.value!r}" for node in sorted(hits, key=lambda hit: hit.lineno)]


def is_status_enum_access(node: ast.Attribute) -> bool:
    owner = node.value
    if isinstance(owner, ast.Name):
        return owner.id == "Status"
    return isinstance(owner, ast.Attribute) and owner.attr == "Status"


def status_findings(source: str) -> list[str]:
    forbidden = status_names()
    findings: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value in forbidden
        ):
            findings.append((node.lineno, repr(node.value)))
        elif isinstance(node, ast.Attribute) and is_status_enum_access(node):
            findings.append((node.lineno, f"Status.{node.attr}"))
    return [f"{lineno}: {text}" for lineno, text in sorted(findings)]


def scan_package(exempt_files: set[str], findings_of: Callable[[str], list[str]]) -> list[str]:
    report: list[str] = []
    for path in sorted(PACKAGE_DIR.rglob("*.py")):
        relative = path.relative_to(PACKAGE_DIR)
        if relative.parts[0] in NAME_EXEMPT_DIRS or relative.name in exempt_files:
            continue
        report.extend(f"{relative} {finding}" for finding in findings_of(path.read_text()))
    return report


def test_no_module_names_a_default_stage_id() -> None:
    assert scan_package(set(), stage_id_findings) == []


def test_no_module_outside_status_and_lifecycle_names_a_status() -> None:
    assert scan_package(STATUS_EXEMPT_FILES, status_findings) == []


def test_stage_id_scan_skips_only_stage_kind_members() -> None:
    source = (
        'x = "implement"\n'
        'if s == "review": pass\n'
        "class StageKind(StrEnum):\n"
        '    REBASE = "rebase"\n'
        'y = "rebase"\n'
        'z = "implement it"\n'
    )

    assert stage_id_findings(source) == ["1: 'implement'", "2: 'review'", "5: 'rebase'"]


def test_status_scan_catches_literals_and_status_members() -> None:
    source = (
        'x = "queued"\n'
        'if s == "done": pass\n'
        "Status.DONE\n"
        "status.Status.HELD\n"
        'y = "queued tasks"\n'
        "z = task.status.value\n"
    )

    assert status_findings(source) == [
        "1: 'queued'",
        "2: 'done'",
        "3: Status.DONE",
        "4: Status.HELD",
    ]


def test_forbidden_names_cover_every_status_and_default_stage() -> None:
    assert len(status_names()) == 8
    assert {"queued", "cancelled"} <= status_names()
    assert len(default_stage_ids()) == 7
    assert {"discuss", "review"} <= default_stage_ids()
