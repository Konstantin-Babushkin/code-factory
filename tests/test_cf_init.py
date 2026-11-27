import json
import os
from pathlib import Path

from cf_cmd import CF_ARGV, CF_PYTHONPATH
from shell import ProcessResult, run
from stubs import write_script

REPO_ROOT = Path(__file__).parents[1]
EXAMPLE = REPO_ROOT / "t3" / "workflows" / "config.example" / "repos" / "example.json"
URL = "https://github.com/org/foo.git"
EXISTS = "ProjectAlreadyExistsError"


def run_cf(
    tmp_path: Path,
    *args: str,
    git_code: int = 0,
    t3_code: int = 0,
    t3_out: str = "",
    with_example: bool = True,
) -> tuple[ProcessResult, list[str]]:
    record = tmp_path / "calls.record"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    write_script(
        bin_dir / "git",
        f"""echo "git $*" >> {record}
[ {git_code} -eq 0 ] && mkdir -p "$3"
echo git-broke >&2
exit {git_code}""",
    )
    write_script(
        bin_dir / "t3",
        f"""echo "t3 $*" >> {record}
echo '{t3_out}'
exit {t3_code}""",
    )
    workflows = tmp_path / "workflows"
    if with_example:
        target = workflows / "config.example" / "repos"
        target.mkdir(parents=True, exist_ok=True)
        (target / "example.json").write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "PYTHONPATH": CF_PYTHONPATH,
        "CF_WORKFLOWS": str(workflows),
        "CF_REPOS": str(tmp_path / "repos"),
    }
    result = run((*CF_ARGV, *args), cwd=None, env=env, timeout=30)
    calls = record.read_text(encoding="utf-8").splitlines() if record.exists() else []
    return result, calls


def config_path(tmp_path: Path, name: str) -> Path:
    return tmp_path / "workflows" / "config" / "repos" / f"{name}.json"


def test_init_clones_adds_project_and_writes_config(tmp_path: Path) -> None:
    result, calls = run_cf(tmp_path, "init", URL)

    checkout = tmp_path / "repos" / "foo"
    assert result.returncode == 0, result.stderr
    assert calls == [f"git clone {URL} {checkout}", f"t3 project add {checkout}"]
    written = json.loads(config_path(tmp_path, "foo").read_text(encoding="utf-8"))
    expected = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    expected["project"] = str(checkout)
    assert written == expected


def test_init_derives_the_name_from_ssh_and_url_forms(tmp_path: Path) -> None:
    result, _ = run_cf(tmp_path, "init", "git@github.com:org/bar.git")

    assert result.returncode == 0, result.stderr
    assert config_path(tmp_path, "bar").exists()


def test_init_takes_an_explicit_name(tmp_path: Path) -> None:
    result, calls = run_cf(tmp_path, "init", URL, "custom")

    assert result.returncode == 0, result.stderr
    assert calls[0] == f"git clone {URL} {tmp_path / 'repos' / 'custom'}"
    assert config_path(tmp_path, "custom").exists()


def test_init_refuses_a_bad_name_and_runs_nothing(tmp_path: Path) -> None:
    result, calls = run_cf(tmp_path, "init", URL, "bad name")

    assert result.returncode != 0
    assert calls == []


def test_init_without_url_prints_usage(tmp_path: Path) -> None:
    result, calls = run_cf(tmp_path, "init")

    assert result.returncode != 0
    assert "cf init" in result.stderr
    assert calls == []


def test_init_treats_an_existing_t3_project_as_success(tmp_path: Path) -> None:
    result, _ = run_cf(tmp_path, "init", URL, t3_code=1, t3_out=EXISTS)

    assert result.returncode == 0, result.stderr
    assert config_path(tmp_path, "foo").exists()


def test_init_reuses_checkout_and_keeps_config(tmp_path: Path) -> None:
    (tmp_path / "repos" / "foo").mkdir(parents=True)
    config = config_path(tmp_path, "foo")
    config.parent.mkdir(parents=True)
    config.write_text('{"mine": true}', encoding="utf-8")

    result, calls = run_cf(tmp_path, "init", URL)

    assert result.returncode == 0, result.stderr
    assert calls == [f"t3 project add {tmp_path / 'repos' / 'foo'}"]
    assert config.read_text(encoding="utf-8") == '{"mine": true}'


def test_init_git_failure_stops_before_t3_and_config(tmp_path: Path) -> None:
    result, calls = run_cf(tmp_path, "init", URL, git_code=1)

    assert result.returncode != 0
    assert "git clone failed" in result.stderr
    assert len(calls) == 1
    assert not config_path(tmp_path, "foo").exists()


def test_init_t3_failure_writes_no_config(tmp_path: Path) -> None:
    result, _ = run_cf(tmp_path, "init", URL, t3_code=1, t3_out="boom")

    assert result.returncode != 0
    assert "t3 project add failed" in result.stderr
    assert not config_path(tmp_path, "foo").exists()


def test_init_without_deployed_example_fails_before_cloning(tmp_path: Path) -> None:
    result, calls = run_cf(tmp_path, "init", URL, with_example=False)

    assert result.returncode != 0
    assert "t3.deploy" in result.stderr
    assert calls == []
