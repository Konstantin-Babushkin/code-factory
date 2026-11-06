import ast
from pathlib import Path

from code_factory import lifecycle

LIFECYCLE_IMPORT_ALLOWLIST = {
    "code_factory.models",
    "dataclasses",
    "enum",
    "typing",
    "collections.abc",
}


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


def test_import_scan_catches_nested_relative_and_package_imports() -> None:
    source = "def f():\n    import json\n    from . import x\n    from code_factory import models\n"

    assert imported_modules(source) == {"json", ".", "code_factory"}
