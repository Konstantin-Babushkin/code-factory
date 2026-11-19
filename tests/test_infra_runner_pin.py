import os
import re
import tarfile
from pathlib import Path

import pytest
import yaml
from stubs import write_script

from code_factory.process import ProcessResult, run

REPO_ROOT = Path(__file__).parents[1]
DOCKERFILE = REPO_ROOT / "infra" / "factory" / "Dockerfile"
COMPOSE = REPO_ROOT / "infra" / "factory" / "compose.yaml"
MAKEFILE = REPO_ROOT / "Makefile"
ALLOWED_COPY_SOURCES = {
    "infra/factory/entrypoint.sh",
    "infra/factory/start-daemon.sh",
    "infra/factory/start-dashboard.sh",
    "infra/factory/runner/code-factory.tar",
}
COPY_LINE = re.compile(r"^COPY\s+(?:--\S+\s+)*(?P<sources>.+)\s+\S+$", re.MULTILINE)


def make_factory_build(tmp_path: Path, *arguments: str) -> tuple[ProcessResult, Path, Path]:
    record = tmp_path / "compose.record"
    stub = write_script(tmp_path / "compose-stub", f'echo "$CODE_FACTORY_REF $*" >> {record}')
    archive = tmp_path / "cf.tar"
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    result = run(
        (
            "make",
            "-s",
            "factory.build",
            *arguments,
            f"FACTORY_COMPOSE={stub}",
            f"RUNNER_ARCHIVE={archive}",
        ),
        cwd=REPO_ROOT,
        env=env,
        timeout=60,
    )
    return result, record, archive


def head_sha() -> str:
    result = run(("git", "rev-parse", "HEAD"), cwd=REPO_ROOT, env=os.environ, timeout=30)
    return result.stdout.strip()


@pytest.mark.parametrize("arguments", [(), ("REF=",)])
def test_factory_build_without_a_ref_builds_head(
    tmp_path: Path, arguments: tuple[str, ...]
) -> None:
    result, record, archive = make_factory_build(tmp_path, *arguments)

    assert result.returncode == 0, result.stderr
    assert record.read_text(encoding="utf-8").splitlines() == [f"{head_sha()} build"]
    assert archive.exists()


def test_factory_build_with_a_ref_that_is_not_a_commit_never_calls_compose(tmp_path: Path) -> None:
    result, record, archive = make_factory_build(tmp_path, "REF=no-such-ref")

    assert result.returncode != 0
    assert "is not a commit" in result.stdout + result.stderr
    assert not record.exists()
    assert not archive.exists()


def test_factory_build_archives_the_commit_and_passes_its_full_sha_to_compose(
    tmp_path: Path,
) -> None:
    result, record, archive = make_factory_build(tmp_path, "REF=HEAD")

    assert result.returncode == 0, result.stderr
    assert record.read_text(encoding="utf-8").splitlines() == [f"{head_sha()} build"]
    with tarfile.open(archive) as bundle:
        names = set(bundle.getnames())
    assert {"pyproject.toml", "uv.lock", "src/code_factory/__init__.py"} <= names


def copy_sources() -> set[str]:
    text = DOCKERFILE.read_text(encoding="utf-8")
    return {source for match in COPY_LINE.finditer(text) for source in match["sources"].split()}


def test_dockerfile_copies_only_the_scripts_and_the_runner_archive() -> None:
    assert copy_sources() == ALLOWED_COPY_SOURCES


def test_dockerfile_installs_the_runner_constrained_to_the_archived_lock() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")

    assert "ARG CODE_FACTORY_REF" in text
    assert "uv tool install --constraints" in text
    assert "org.opencontainers.image.revision" in text


def test_compose_build_arg_defaults_to_empty_so_up_and_exec_need_no_ref() -> None:
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))

    assert compose["services"]["factory"]["build"]["args"]["CODE_FACTORY_REF"] == (
        "${CODE_FACTORY_REF:-}"
    )


def test_makefile_update_target_runs_the_host_update_script() -> None:
    targets = MAKEFILE.read_text(encoding="utf-8")

    assert "factory.update:" in targets
    assert "\t@infra/factory/update.sh $(CF_INSTANCE)\n" in targets


@pytest.mark.parametrize("path", ["infra/factory/runner/code-factory.tar"])
def test_runner_archive_is_gitignored(path: str) -> None:
    result = run(("git", "check-ignore", path), cwd=REPO_ROOT, env=os.environ, timeout=30)

    assert result.returncode == 0
