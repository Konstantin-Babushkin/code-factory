import os
import re
import tarfile
from pathlib import Path

import pytest
import yaml
from shell import ProcessResult, run
from stubs import write_script

REPO_ROOT = Path(__file__).parents[1]
DOCKERFILE = REPO_ROOT / "infra" / "factory" / "Dockerfile"
COMPOSE = REPO_ROOT / "infra" / "factory" / "compose.yaml"
MAKEFILE = REPO_ROOT / "Makefile"
ENTRYPOINT = REPO_ROOT / "infra" / "factory" / "entrypoint.sh"
# Container plumbing (entrypoint, walkthrough server L80) and the cf archive; never the tree's t3/
ALLOWED_COPY_SOURCES = {
    "infra/factory/entrypoint.sh",
    "infra/factory/walkthrough_server.py",
    "infra/factory/cf/cf.tar",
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
            f"CF_ARCHIVE={archive}",
        ),
        cwd=REPO_ROOT,
        env=env,
        timeout=60,
    )
    return result, record, archive


def head_sha() -> str:
    result = run(("git", "rev-parse", "HEAD"), cwd=REPO_ROOT, env=os.environ, timeout=30)
    return result.stdout.strip()


def head_time() -> str:
    result = run(("git", "log", "-1", "--format=%ct"), cwd=REPO_ROOT, env=os.environ, timeout=30)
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
    assert {
        "Makefile",
        "t3/REVISION",
        "t3/REVISION_TIME",
        "t3/workflows/cf.ts",
        "t3/bin/launcher.py",
        "t3/bin/cf/cli.py",
    } <= names
    assert all(
        name in {"Makefile", ".ai_skills"} or name.startswith(("t3", ".ai_skills/pr-walkthrough"))
        for name in names
    )
    with tarfile.open(archive) as bundle:
        revision = bundle.extractfile("t3/REVISION")
        assert revision is not None
        assert revision.read().decode().strip() == head_sha()
        commit_time = bundle.extractfile("t3/REVISION_TIME")
        assert commit_time is not None
        assert commit_time.read().decode().strip() == head_time()


def copy_sources() -> set[str]:
    text = DOCKERFILE.read_text(encoding="utf-8")
    return {source for match in COPY_LINE.finditer(text) for source in match["sources"].split()}


def test_dockerfile_copies_only_container_plumbing_and_the_cf_archive() -> None:
    assert copy_sources() == ALLOWED_COPY_SOURCES


def test_dockerfile_checks_the_archive_against_the_ref_and_labels_it() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")

    assert "ARG CODE_FACTORY_REF" in text
    assert 'test "$(cat /home/factory/code-factory/t3/REVISION)" = "$CODE_FACTORY_REF"' in text
    assert "t3/REVISION_TIME" in text
    assert "org.opencontainers.image.revision=$CODE_FACTORY_REF" in text
    assert "ENV PATH=/home/factory/.t3/workflows/bin:$PATH" in text


def test_the_entrypoint_deploys_cf_and_starts_no_v1_process() -> None:
    text = ENTRYPOINT.read_text(encoding="utf-8")

    assert 'make -C "$CF_DIR" t3.deploy' in text
    assert "CF_DIR=${CF_IMAGE_DIR:-/home/factory/code-factory}" in text
    assert text.index("t3.deploy") < text.index('exec "$@"')
    assert "factory-daemon" not in text
    assert "factory-dashboard" not in text


def test_compose_build_arg_defaults_to_empty_so_up_and_exec_need_no_ref() -> None:
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))

    assert compose["services"]["factory"]["build"]["args"]["CODE_FACTORY_REF"] == (
        "${CODE_FACTORY_REF:-}"
    )


def test_factory_container_opts_t3_out_of_telemetry() -> None:
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))

    environment = compose["services"]["factory"]["environment"]
    assert environment["T3CODE_TELEMETRY_ENABLED"] == "false"
    assert environment["T3CODE_OTEL_SDK_DISABLED"] == "true"


def test_makefile_update_target_runs_the_host_update_script() -> None:
    targets = MAKEFILE.read_text(encoding="utf-8")

    assert "factory.update:" in targets
    assert "\t@infra/factory/update.sh $(FACTORY_INSTANCE)\n" in targets


@pytest.mark.parametrize("path", ["infra/factory/cf/cf.tar"])
def test_cf_archive_is_gitignored(path: str) -> None:
    result = run(("git", "check-ignore", path), cwd=REPO_ROOT, env=os.environ, timeout=30)

    assert result.returncode == 0


def test_factory_build_archive_carries_the_skill_that_t3_deploy_installs(tmp_path: Path) -> None:
    result, _record, archive = make_factory_build(tmp_path)

    assert result.returncode == 0, result.stderr
    with tarfile.open(archive) as tar:
        names = tar.getnames()
    assert ".ai_skills/pr-walkthrough/SKILL.md" in names
