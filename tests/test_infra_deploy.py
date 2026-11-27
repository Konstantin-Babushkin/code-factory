import os
import re
import shutil
from pathlib import Path

from shell import ProcessResult, run
from stubs import write_script

REPO_ROOT = Path(__file__).parents[1]
WORKFLOWS_SRC = REPO_ROOT / "t3" / "workflows"
STAMP = re.compile(r"^// lib [0-9a-f]{16}$")


def top_level_names() -> list[str]:
    return sorted(f.name for f in WORKFLOWS_SRC.glob("*.ts"))


def make_deploy(tmp_path: Path, workflows: Path) -> tuple[ProcessResult, list[str]]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    record = tmp_path / "cp.record"
    real_cp = shutil.which("cp")
    write_script(bin_dir / "cp", f'echo "$2" >> "{record}"\nexec {real_cp} "$@"')
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path)}
    result = run(
        ("make", "--no-print-directory", "t3.deploy", f"T3_WORKFLOWS={workflows}"),
        cwd=REPO_ROOT,
        env=env,
        timeout=60,
    )
    written = record.read_text(encoding="utf-8").split() if record.exists() else []
    record.unlink(missing_ok=True)
    top = [Path(p).name for p in written if Path(p).parent == workflows and p.endswith(".ts")]
    return result, top


def test_deploy_writes_every_top_level_workflow_file_with_one_lib_stamp_cf_ts_first(
    tmp_path: Path,
) -> None:
    workflows = tmp_path / "workflows"
    result, written = make_deploy(tmp_path, workflows)
    assert result.returncode == 0, result.stdout + result.stderr
    assert written[0] == "cf.ts"
    assert sorted(written) == top_level_names()
    stamps = set()
    for name in top_level_names():
        deployed = (workflows / name).read_text(encoding="utf-8").splitlines()
        assert deployed[:-1] == (WORKFLOWS_SRC / name).read_text(encoding="utf-8").splitlines()
        assert STAMP.match(deployed[-1]), name
        stamps.add(deployed[-1])
    assert len(stamps) == 1


def test_a_second_deploy_of_the_same_tree_writes_no_workflow_file(tmp_path: Path) -> None:
    workflows = tmp_path / "workflows"
    make_deploy(tmp_path, workflows)
    result, written = make_deploy(tmp_path, workflows)
    assert result.returncode == 0, result.stdout + result.stderr
    assert written == []


def test_a_workflow_file_the_tree_no_longer_has_is_removed_before_cf_ts_is_written(
    tmp_path: Path,
) -> None:
    workflows = tmp_path / "workflows"
    make_deploy(tmp_path, workflows)
    (workflows / "retired.ts").write_text("// workflow of an older tree\n", encoding="utf-8")
    (workflows / "cf.ts").write_text("// older cf.ts\n", encoding="utf-8")
    result, written = make_deploy(tmp_path, workflows)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (workflows / "retired.ts").exists()
    assert written == ["cf.ts"]


def test_a_changed_cf_watch_file_is_the_only_one_rewritten(tmp_path: Path) -> None:
    workflows = tmp_path / "workflows"
    make_deploy(tmp_path, workflows)
    with (workflows / "cf-watch.ts").open("a", encoding="utf-8") as f:
        f.write("// edited\n")
    result, written = make_deploy(tmp_path, workflows)
    assert result.returncode == 0, result.stdout + result.stderr
    assert written == ["cf-watch.ts"]


def test_the_deployed_cf_launcher_runs_the_deployed_package_and_drops_removed_modules(
    tmp_path: Path,
) -> None:
    workflows = tmp_path / "workflows"
    make_deploy(tmp_path, workflows)
    removed = workflows / "bin" / "cf_pkg" / "cf" / "removed_module.py"
    removed.write_text("", encoding="utf-8")
    make_deploy(tmp_path, workflows)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "CF_WORKFLOWS": str(workflows)}

    result = run(
        (str(workflows / "bin" / "cf"), "unknown-command"), cwd=tmp_path, env=env, timeout=30
    )

    assert result.returncode == 1
    assert "cf add <repo>" in result.stderr
    assert not removed.exists()
    assert (workflows / "bin" / "cf").stat().st_mode & 0o111
    assert (workflows / "bin" / "cf_pkg" / "cf" / "ports" / "t3.py").exists()
