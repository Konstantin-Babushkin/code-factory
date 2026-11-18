import ast
from collections.abc import Callable
from pathlib import Path

from fakes import FakeAgentIDE, FakeCodeHost, FakeSourceControl

from code_factory import build_info, cli, daemon, health, lifecycle, pipeline_rules, ports, status
from code_factory.models import StageKind
from code_factory.pipeline import default_stages
from code_factory.stages.registry import build_executors
from code_factory.status import Status
from code_factory.watchdog import StoreView

LIFECYCLE_IMPORT_ALLOWLIST = {
    "code_factory.models",
    "code_factory.status",
    "dataclasses",
    "datetime",
    "enum",
    "typing",
    "collections.abc",
}
STATUS_IMPORT_ALLOWLIST = {"enum"}
PORTS_IMPORT_ALLOWLIST = {"code_factory.models", "datetime", "pathlib", "typing"}
HEALTH_IMPORT_ALLOWLIST = {
    "code_factory.models",
    "datetime",
    "dataclasses",
    "enum",
    "collections.abc",
}
PIPELINE_RULES_IMPORT_ALLOWLIST = {
    "code_factory.models",
    "code_factory.reports",
    "dataclasses",
    "keyword",
    "pydantic",
    "string",
}
BUILD_INFO_IMPORT_ALLOWLIST = {"importlib.resources", "re"}
DAEMON_IMPORT_ALLOWLIST = {
    "code_factory.process",
    "collections.abc",
    "dataclasses",
    "datetime",
    "logging",
    "threading",
}
PACKAGE_DIR = Path(lifecycle.__file__).parent
NAME_EXEMPT_DIRS = {"clients"}
STATUS_EXEMPT_FILES = {"status.py", "lifecycle.py"}
KIND_ENUM_CLASS = "StageKind"
THREAD_STATUS_ENUM_CLASS = "ThreadStatus"
CHECK_STATE_ENUM_CLASS = "CheckState"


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


def test_ports_imports_only_models_and_typing() -> None:
    modules = imported_modules(Path(ports.__file__).read_text())

    assert modules <= PORTS_IMPORT_ALLOWLIST
    assert "typing" in modules


def test_health_imports_only_models_and_the_standard_library_it_needs() -> None:
    modules = imported_modules(Path(health.__file__).read_text())

    assert modules <= HEALTH_IMPORT_ALLOWLIST
    assert "code_factory.models" in modules


def test_pipeline_rules_imports_only_allowlisted_modules() -> None:
    modules = imported_modules(Path(pipeline_rules.__file__).read_text())

    assert modules <= PIPELINE_RULES_IMPORT_ALLOWLIST
    assert "code_factory.models" in modules


def test_build_info_imports_only_resources_and_re() -> None:
    modules = imported_modules(Path(build_info.__file__).read_text())

    assert modules <= BUILD_INFO_IMPORT_ALLOWLIST
    assert "re" in modules


def test_daemon_imports_only_process_and_the_standard_library_it_needs() -> None:
    modules = imported_modules(Path(daemon.__file__).read_text())

    assert modules <= DAEMON_IMPORT_ALLOWLIST
    assert "code_factory.process" in modules


def test_import_scan_catches_nested_relative_and_package_imports() -> None:
    source = "def f():\n    import json\n    from . import x\n    from code_factory import models\n"

    assert imported_modules(source) == {"json", ".", "code_factory"}


def default_stage_ids() -> frozenset[str]:
    return frozenset(stage.name for stage in default_stages())


def status_names() -> frozenset[str]:
    return frozenset(member.value for member in Status)


def enum_member_values(tree: ast.AST, class_name: str) -> set[ast.Constant]:
    values: set[ast.Constant] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            values.update(
                stmt.value
                for stmt in node.body
                if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Constant)
            )
    return values


def stage_id_findings(source: str) -> list[str]:
    tree = ast.parse(source)
    skipped = enum_member_values(tree, KIND_ENUM_CLASS)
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


def status_aliases(tree: ast.Module) -> set[str]:
    names = {"Status"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names.update(
                alias.asname for alias in node.names if alias.name == "Status" and alias.asname
            )
    return names


def is_status_enum_access(node: ast.Attribute, names: set[str]) -> bool:
    owner = node.value
    if isinstance(owner, ast.Name):
        return owner.id in names
    return isinstance(owner, ast.Attribute) and owner.attr == "Status"


def status_findings(source: str) -> list[str]:
    forbidden = status_names()
    tree = ast.parse(source)
    names = status_aliases(tree)
    skipped = enum_member_values(tree, THREAD_STATUS_ENUM_CLASS) | enum_member_values(
        tree, CHECK_STATE_ENUM_CLASS
    )
    findings: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value in forbidden
            and node not in skipped
        ):
            findings.append((node.lineno, repr(node.value)))
        elif isinstance(node, ast.Attribute) and is_status_enum_access(node, names):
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
        'if s == "human_review": pass\n'
        "class StageKind(StrEnum):\n"
        '    REBASE = "rebase"\n'
        'y = "rebase"\n'
        'z = "implement it"\n'
    )

    assert stage_id_findings(source) == ["1: 'implement'", "2: 'human_review'", "5: 'rebase'"]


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


def test_status_scan_flags_an_aliased_status_import() -> None:
    source = "from code_factory.status import Status as S\nx = S.DONE\n"

    assert status_findings(source) == ["2: Status.DONE"]


def test_forbidden_names_cover_every_status_and_default_stage() -> None:
    assert len(status_names()) == 8
    assert {"queued", "cancelled"} <= status_names()
    assert len(default_stage_ids()) == 8
    assert {"discuss", "human_review"} <= default_stage_ids()


def test_status_scan_skips_only_thread_status_members() -> None:
    source = 'class ThreadStatus(StrEnum):\n    FAILED = "failed"\ny = "failed"\n'

    assert status_findings(source) == ["3: 'failed'"]


def test_status_scan_still_flags_task_statuses_next_to_thread_status() -> None:
    source = (
        "class ThreadStatus(StrEnum):\n"
        '    FAILED = "failed"\n'
        '    IDLE = "idle"\n'
        'x = "blocked"\n'
        'y = "failed"\n'
        "Status.QUEUED\n"
    )

    assert status_findings(source) == ["4: 'blocked'", "5: 'failed'", "6: Status.QUEUED"]


VENDOR_FLAGS_AND_URLS = frozenset(
    {
        "--body-file",
        "--state=all",
        "--force-with-lease",
        "--pathspec-from-file",
        "api.telegram.org",
        "sendMessage",
    }
)


def client_aliases() -> frozenset[str]:
    aliases: set[str] = set()
    for path in sorted((PACKAGE_DIR / "clients").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.keyword)
                and node.arg == "alias"
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
            ):
                aliases.add(node.value.value)
    return frozenset(aliases)


def vendor_literals() -> frozenset[str]:
    return client_aliases() | VENDOR_FLAGS_AND_URLS


def vendor_literal_findings(source: str) -> list[str]:
    forbidden = vendor_literals()
    hits = sorted(
        (node.lineno, literal)
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        for literal in forbidden
        if literal in node.value
    )
    return [f"{lineno}: {literal!r}" for lineno, literal in hits]


def test_no_module_outside_clients_names_a_vendor_literal() -> None:
    findings = scan_package(set(), vendor_literal_findings)

    assert findings == [], "\n".join(findings)


def test_vendor_scan_catches_keys_flags_and_urls_in_any_string() -> None:
    source = (
        'x = "threadId"\n'
        'y = "read reviewDecision now"\n'
        'z = f"--body-file={x}"\n'
        'u = "https://api.telegram.org/x"\n'
        'w = "--json"\n'
    )

    assert vendor_literal_findings(source) == [
        "1: 'threadId'",
        "2: 'reviewDecision'",
        "3: '--body-file'",
        "4: 'api.telegram.org'",
    ]


def test_vendor_literals_cover_every_client_alias() -> None:
    aliases = client_aliases()

    assert {"threadId", "reviewDecision", "pendingRequestCount"} <= aliases
    assert aliases <= vendor_literals()


SOURCE_CONTROL_METHODS = {
    "fetch_base",
    "list_files_at_ref",
    "read_file_at_ref",
    "rebase_in_progress",
    "rebase",
    "continue_rebase",
    "abort_rebase",
    "commit_leftovers",
    "exclude_scratch",
    "leftover_paths",
    "restore_paths",
    "push",
    "clean_up",
    "diff_stat",
    "changed_files",
}
USAGE_SOURCE_METHODS = {"usage_for", "usage_since", "limit_hits_for"}
EXECUTOR_METHODS = ("prepare", "start", "poll", "cancel", "workdir")


def test_source_control_port_has_exactly_the_git_client_methods() -> None:
    public = {name for name in ports.SourceControl.__dict__ if not name.startswith("_")}

    assert public == SOURCE_CONTROL_METHODS


def test_usage_source_port_offers_one_session_view_and_one_all_sessions_view() -> None:
    public = {name for name in ports.UsageSource.__dict__ if not name.startswith("_")}

    assert public == USAGE_SOURCE_METHODS


def test_usage_format_error_names_what_was_unreadable() -> None:
    error = ports.UsageFormatError("line 3 is not json")

    assert str(error) == "usage data unreadable: line 3 is not json"
    assert error.detail == "line 3 is not json"


def test_executors_are_keyed_by_every_stage_kind_and_offer_the_full_protocol() -> None:
    executors = build_executors(
        ide=FakeAgentIDE(),
        code_host_for=lambda _checkout: FakeCodeHost(),
        source_control=FakeSourceControl(),
        environ={},
    )

    assert set(executors) == set(StageKind)
    for executor in executors.values():
        for method in EXECUTOR_METHODS:
            assert callable(getattr(executor, method))


NOTIFIER_IMPORTERS = {"alerts.py", "watchdog.py", "cli.py"}


def notifier_importers() -> set[str]:
    found: set[str] = set()
    for path in sorted(PACKAGE_DIR.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module == "code_factory.ports"
                and any(alias.name == "Notifier" for alias in node.names)
            ):
                found.add(str(path.relative_to(PACKAGE_DIR)))
    return found


def test_only_alerts_watchdog_and_cli_import_the_notifier_port() -> None:
    assert notifier_importers() == NOTIFIER_IMPORTERS


def test_tick_never_names_the_notifier() -> None:
    names = {
        node.id
        for node in ast.walk(ast.parse((PACKAGE_DIR / "tick.py").read_text()))
        if isinstance(node, ast.Name)
    }
    attributes = {
        node.attr
        for node in ast.walk(ast.parse((PACKAGE_DIR / "tick.py").read_text()))
        if isinstance(node, ast.Attribute)
    }

    assert not {name for name in names | attributes if "Notifier" in name}


def test_watchdog_store_view_has_only_readers() -> None:
    public = [name for name in vars(StoreView) if not name.startswith("_")]

    assert public
    assert all(name.startswith(("load_", "read_")) or name == "tasks_dir" for name in public)


def dict_string_keys(node: ast.Dict) -> set[str]:
    return {
        key.value
        for key in node.keys
        if isinstance(key, ast.Constant) and isinstance(key.value, str)
    }


def logged_extra_keys(source: str) -> set[str]:
    keys: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.keyword) and node.arg == "extra":
            if isinstance(node.value, ast.Dict):
                keys |= dict_string_keys(node.value)
        elif isinstance(node, ast.Assign):
            is_extra = len(node.targets) == 1 and (
                isinstance(node.targets[0], ast.Name) and node.targets[0].id == "extra"
            )
            if is_extra and isinstance(node.value, ast.Dict):
                keys |= dict_string_keys(node.value)
        elif isinstance(node, ast.FunctionDef) and node.name.endswith("_log_extra"):
            for child in ast.walk(node):
                if isinstance(child, ast.Return) and isinstance(child.value, ast.Dict):
                    keys |= dict_string_keys(child.value)
    return keys


def test_extra_key_scan_reads_keyword_assignment_and_log_extra_returns() -> None:
    source = """
log.info("m", extra={"a": 1, **rest})
extra = {"b": 2}
def run_log_extra():
    return {"c": 3}
def other():
    return {"d": 4}
options = {"e": 5}
"""

    assert logged_extra_keys(source) == {"a", "b", "c"}


def test_every_logged_extra_key_is_in_log_fields() -> None:
    keys: set[str] = set()
    for path in sorted(PACKAGE_DIR.rglob("*.py")):
        keys |= logged_extra_keys(path.read_text())

    assert sorted(keys - set(cli.LOG_FIELDS)) == []
