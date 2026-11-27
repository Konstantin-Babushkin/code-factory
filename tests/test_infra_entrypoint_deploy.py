import os
import tarfile
from pathlib import Path

import pytest
from shell import ProcessResult, run
from stubs import write_script
from test_infra_cf_pin import head_sha, head_time, make_factory_build

REPO_ROOT = Path(__file__).parents[1]
ENTRYPOINT = REPO_ROOT / "infra" / "factory" / "entrypoint.sh"
IMAGE_SHA = "a" * 40
IMAGE_TIME = 1000
DEPLOYED_SHA = "b" * 40


def run_entrypoint(
    tmp_path: Path, marker: str | None, extra_env: dict[str, str] | None = None
) -> tuple[ProcessResult, Path]:
    image = tmp_path / "image"
    (image / "t3").mkdir(parents=True)
    (image / "t3" / "REVISION").write_text(f"{IMAGE_SHA}\n", encoding="utf-8")
    (image / "t3" / "REVISION_TIME").write_text(f"{IMAGE_TIME}\n", encoding="utf-8")
    workflows = tmp_path / "workflows"
    workflows.mkdir()
    if marker is not None:
        (workflows / "DEPLOYED").write_text(marker, encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    record = tmp_path / "make.record"
    write_script(bin_dir / "make", f'echo "$*" >> {record}')
    write_script(bin_dir / "gh", "exit 0")
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "CODEX_HOME": str(tmp_path / "codex"),
        "CF_IMAGE_DIR": str(image),
        "T3_WORKFLOWS": str(workflows),
        "DOCKER_SOCKET_PATH": str(tmp_path / "no-such.sock"),
    } | (extra_env or {})
    result = run(("sh", str(ENTRYPOINT), "true"), cwd=tmp_path, env=env, timeout=60)
    return result, record


@pytest.mark.parametrize(
    ("marker", "verdict"),
    [
        (None, "deploy-no-marker"),
        ("", "deploy-no-marker"),
        (f"{DEPLOYED_SHA} {IMAGE_TIME - 1}\n", "deploy-older"),
        ("not a marker\n", "deploy-bad-marker"),
        (f"{DEPLOYED_SHA}\n", "deploy-bad-marker"),
        (f"{DEPLOYED_SHA} {IMAGE_TIME} extra\n", "deploy-bad-marker"),
    ],
)
def test_entrypoint_deploys_the_image_when_the_deploy_is_missing_older_or_unreadable(
    tmp_path: Path, marker: str | None, verdict: str
) -> None:
    result, record = run_entrypoint(tmp_path, marker)

    assert result.returncode == 0, result.stderr
    assert record.read_text(encoding="utf-8").strip() == f"-C {tmp_path / 'image'} t3.deploy"
    assert f"factory-entrypoint deploy: {verdict} (image {IMAGE_SHA} {IMAGE_TIME}" in result.stdout


@pytest.mark.parametrize(
    ("marker_time", "verdict"),
    [(IMAGE_TIME, "skip-equal"), (IMAGE_TIME + 1, "skip-newer")],
)
def test_entrypoint_keeps_a_deploy_that_is_not_older_than_the_image(
    tmp_path: Path, marker_time: int, verdict: str
) -> None:
    result, record = run_entrypoint(tmp_path, f"{DEPLOYED_SHA} {marker_time}\n")

    assert result.returncode == 0, result.stderr
    assert not record.exists()
    assert (
        f"factory-entrypoint deploy: {verdict} (image {IMAGE_SHA} {IMAGE_TIME}, "
        f"deployed {DEPLOYED_SHA} {marker_time})"
    ) in result.stdout
    marker = tmp_path / "workflows" / "DEPLOYED"
    assert marker.read_text(encoding="utf-8") == f"{DEPLOYED_SHA} {marker_time}\n"


def test_entrypoint_links_the_global_claude_rules_kept_in_the_volume(tmp_path: Path) -> None:
    volume = tmp_path / ".t3"
    volume.mkdir()
    (volume / "CLAUDE.md").write_text("global rules\n", encoding="utf-8")

    result, _ = run_entrypoint(tmp_path, f"{DEPLOYED_SHA} {IMAGE_TIME}\n")

    assert result.returncode == 0, result.stderr
    linked = tmp_path / ".claude" / "CLAUDE.md"
    assert linked.is_symlink()
    assert linked.read_text(encoding="utf-8") == "global rules\n"


def test_entrypoint_links_the_operator_output_style_kept_in_the_volume(tmp_path: Path) -> None:
    volume = tmp_path / ".t3"
    volume.mkdir()
    (volume / "strict-realistic-agent.md").write_text("style\n", encoding="utf-8")

    result, _ = run_entrypoint(tmp_path, f"{DEPLOYED_SHA} {IMAGE_TIME}\n")

    assert result.returncode == 0, result.stderr
    linked = tmp_path / ".claude" / "output-styles" / "strict-realistic-agent.md"
    assert linked.is_symlink()
    assert linked.read_text(encoding="utf-8") == "style\n"


def test_the_image_pins_the_output_style_in_managed_settings() -> None:
    text = (REPO_ROOT / "infra" / "factory" / "Dockerfile").read_text(encoding="utf-8")

    assert "/etc/claude-code/managed-settings.json" in text
    assert '{"outputStyle":"strict-realistic-agent"}' in text


def test_entrypoint_adds_no_global_claude_rules_when_the_volume_has_none(tmp_path: Path) -> None:
    result, _ = run_entrypoint(tmp_path, f"{DEPLOYED_SHA} {IMAGE_TIME}\n")

    assert result.returncode == 0, result.stderr
    assert not (tmp_path / ".claude" / "CLAUDE.md").exists()


def test_make_t3_mark_in_a_checkout_records_head_sha_and_commit_time(tmp_path: Path) -> None:
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    result = run(
        ("make", "-s", "t3.mark", f"T3_WORKFLOWS={tmp_path}"), cwd=REPO_ROOT, env=env, timeout=60
    )

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "DEPLOYED").read_text(encoding="utf-8") == f"{head_sha()} {head_time()}\n"


def test_make_t3_mark_from_the_image_archive_records_the_archived_revision(
    tmp_path: Path,
) -> None:
    built, _, archive = make_factory_build(tmp_path, "REF=HEAD")
    assert built.returncode == 0, built.stderr
    unpacked = tmp_path / "image"
    unpacked.mkdir()
    with tarfile.open(archive) as bundle:
        bundle.extractall(unpacked, filter="data")
    workflows = tmp_path / "workflows"
    workflows.mkdir()
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    result = run(
        ("make", "-s", "-C", str(unpacked), "t3.mark", f"T3_WORKFLOWS={workflows}"),
        cwd=tmp_path,
        env=env,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
    assert (workflows / "DEPLOYED").read_text(encoding="utf-8") == f"{head_sha()} {head_time()}\n"


def test_make_t3_deploy_marks_the_deployed_commit_last(tmp_path: Path) -> None:
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    result = run(
        ("make", "-s", "t3.deploy", f"T3_WORKFLOWS={tmp_path}"), cwd=REPO_ROOT, env=env, timeout=60
    )

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "cf.ts").exists()
    assert (tmp_path / "config.example" / "repos" / "example.json").exists()
    assert (tmp_path / "DEPLOYED").read_text(encoding="utf-8") == f"{head_sha()} {head_time()}\n"
