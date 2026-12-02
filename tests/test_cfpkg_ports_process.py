import json
from pathlib import Path

import pytest
from cf.errors import GitError, SpendError, T3Error
from cf.ports.git import GitCli
from cf.ports.spend import NodeSpend
from cf.ports.t3 import T3Cli
from stubs import write_script


@pytest.fixture
def bin_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "bin"
    path.mkdir()
    monkeypatch.setenv("PATH", str(path))
    return path


def record_script(bin_dir: Path, name: str, tmp_path: Path, tail: str = "") -> Path:
    record = tmp_path / f"{name}.record"
    write_script(bin_dir / name, f'echo "$*" >> {record}\n{tail}')
    return record


def test_t3_calls_are_the_workflow_subcommands_with_json_payloads(
    bin_dir: Path, tmp_path: Path
) -> None:
    record = record_script(bin_dir, "t3", tmp_path, "echo '[]'")
    t3 = T3Cli()

    t3.store_set("cf/pause", {"until": "u"})
    t3.store_delete("cf/pause")
    t3.wake_wait("r1", "implement/pause-wait-1")
    t3.wake_channel("cf", "cf-hold")
    t3.answer_wait("r1", "human-1", {"choice": "merge"})
    assert t3.list_runs(include_ended=True) == []
    assert t3.store_entries("cf/hold/") == []

    assert record.read_text(encoding="utf-8").splitlines() == [
        'workflow store set cf/pause {"until": "u"}',
        "workflow store delete cf/pause",
        "workflow signal null --run r1 --wait implement/pause-wait-1",
        "workflow signal null --workflow cf --channel cf-hold",
        'workflow signal {"choice": "merge"} --run r1 --wait human-1',
        "workflow list --status running --json",
        "workflow list --status waiting --json",
        "workflow list --status paused --json",
        "workflow list --tag cf --json",
        "workflow store list cf/hold/ --json",
    ]


def test_live_runs_skip_the_tag_query_and_listed_runs_merge_newest_first(
    bin_dir: Path, tmp_path: Path
) -> None:
    rows = {
        "running": [{"runId": "a", "startedAt": "2026-12-01T10:00:00.000Z"}],
        "waiting": [{"runId": "b", "startedAt": "2026-12-02T10:00:00.000Z"}],
        "cf": [
            {"runId": "b", "startedAt": "2026-12-02T10:00:00.000Z"},
            {"runId": "c", "startedAt": "2026-11-30T10:00:00.000Z"},
        ],
    }
    cases = "\n".join(
        f"  *' {key} '*) echo '{json.dumps(listed)}' ;;" for key, listed in rows.items()
    )
    record = record_script(bin_dir, "t3", tmp_path, f'case "$*" in\n{cases}\n  *) echo [] ;;\nesac')
    t3 = T3Cli()

    assert [r.run_id for r in t3.list_runs(include_ended=False)] == ["b", "a"]
    assert "--tag" not in record.read_text(encoding="utf-8")
    assert [r.run_id for r in t3.list_runs(include_ended=True)] == ["b", "a", "c"]


def test_t3_start_passes_the_payload_key_and_reads_the_run(bin_dir: Path, tmp_path: Path) -> None:
    record = record_script(
        bin_dir, "t3", tmp_path, 'echo \'{"run":{"runId":"r9","status":"running"}}\''
    )

    started = T3Cli().start_run("cf", {"repo": "x"}, "cf/x/abc/")

    assert (started.run_id, started.status) == ("r9", "running")
    assert record.read_text(encoding="utf-8").strip() == (
        'workflow start cf --input {"repo": "x"} --key cf/x/abc/ --json'
    )


def test_a_failing_t3_command_raises_with_its_exit_code_and_only_the_first_error_line(
    bin_dir: Path,
) -> None:
    write_script(bin_dir / "t3", 'echo "boom: it broke" >&2\necho "secret=abc" >&2\nexit 3')

    with pytest.raises(T3Error) as caught:
        T3Cli().store_delete("k")

    assert caught.value.exit_code == 3
    assert caught.value.command == "t3 workflow store"
    assert str(caught.value) == "t3 workflow store failed: boom: it broke"
    assert not caught.value.is_missing_binary


def test_a_failing_t3_command_with_empty_stderr_reports_stdout(bin_dir: Path) -> None:
    write_script(bin_dir / "t3", "echo 'only stdout'\nexit 1")

    with pytest.raises(T3Error, match="only stdout"):
        T3Cli().list_runs(include_ended=False)


def test_t3_output_that_is_not_the_expected_json_is_a_t3_error(bin_dir: Path) -> None:
    write_script(bin_dir / "t3", "echo 'not json'")

    with pytest.raises(T3Error, match="unexpected output"):
        T3Cli().list_runs(include_ended=False)


@pytest.mark.usefixtures("bin_dir")
def test_a_missing_t3_binary_is_flagged() -> None:
    with pytest.raises(T3Error) as caught:
        T3Cli().list_runs(include_ended=False)

    assert caught.value.is_missing_binary
    assert str(caught.value) == "t3 workflow list failed: t3 not on PATH"


def test_add_project_tells_new_existing_and_failed_apart(bin_dir: Path, tmp_path: Path) -> None:
    write_script(bin_dir / "t3", "exit 0")
    assert T3Cli().add_project(tmp_path) is True

    write_script(bin_dir / "t3", "echo ProjectAlreadyExistsError\nexit 1")
    assert T3Cli().add_project(tmp_path) is False

    write_script(bin_dir / "t3", "echo 'no good' >&2\nexit 1")
    with pytest.raises(T3Error, match="t3 project add failed: no good"):
        T3Cli().add_project(tmp_path)


def test_git_clone_passes_url_and_target_and_redacts_stderr(bin_dir: Path, tmp_path: Path) -> None:
    record = record_script(bin_dir, "git", tmp_path)
    GitCli().clone("https://x/y.git", tmp_path / "y")
    assert record.read_text(encoding="utf-8").strip() == f"clone https://x/y.git {tmp_path / 'y'}"

    write_script(bin_dir / "git", "echo 'fatal: nope' >&2\necho 'token=abc' >&2\nexit 128")
    with pytest.raises(GitError) as caught:
        GitCli().clone("https://x/y.git", tmp_path / "y")
    assert (caught.value.exit_code, str(caught.value)) == (128, "git clone failed: fatal: nope")


@pytest.mark.usefixtures("bin_dir")
def test_a_missing_git_binary_is_flagged(tmp_path: Path) -> None:
    with pytest.raises(GitError, match="git not on PATH") as caught:
        GitCli().clone("u", tmp_path)
    assert caught.value.is_missing_binary


def test_spend_runs_the_script_with_config_dir_and_tasks_and_parses_the_report(
    bin_dir: Path, tmp_path: Path
) -> None:
    out = json.dumps({"timeZone": "UTC", "dayUsd": 2, "tasks": {"T-1": 1.5}, "unknownModels": []})
    record = record_script(bin_dir, "node", tmp_path, f"echo '{out}'")

    report = NodeSpend(Path("/w/lib/spend-cli.ts"), Path("/w/config")).report(["T-1"])

    assert report.task_usd == {"T-1": 1.5}
    assert record.read_text(encoding="utf-8").strip() == "/w/lib/spend-cli.ts /w/config T-1"


def test_spend_failures_keep_the_exit_code_and_the_first_line(bin_dir: Path) -> None:
    write_script(bin_dir / "node", "echo 'bad config' >&2\necho more >&2\nexit 2")
    spend = NodeSpend(Path("s.ts"), Path("c"))

    with pytest.raises(SpendError) as caught:
        spend.report([])
    assert (caught.value.exit_code, str(caught.value)) == (2, "spend failed: bad config")

    write_script(bin_dir / "node", "echo '{}'")
    with pytest.raises(SpendError, match="unexpected output"):
        spend.report([])


@pytest.mark.usefixtures("bin_dir")
def test_a_missing_node_binary_is_flagged() -> None:
    with pytest.raises(SpendError) as caught:
        NodeSpend(Path("s.ts"), Path("c")).report([])
    assert caught.value.is_missing_binary


TINY_TIMEOUT = 0.3
HANG_FOREVER = "while :; do :; done"


def test_a_hanging_t3_command_is_a_timed_out_t3_error(bin_dir: Path) -> None:
    write_script(bin_dir / "t3", HANG_FOREVER)
    t3 = T3Cli(timeout_seconds=TINY_TIMEOUT)

    with pytest.raises(T3Error) as caught:
        t3.list_runs(include_ended=False)
    assert str(caught.value) == "t3 workflow list failed: timed out after 0.3s"
    assert not caught.value.is_missing_binary

    with pytest.raises(T3Error) as project:
        t3.add_project(Path("/x"))
    assert project.value.command == "t3 project add"


def test_a_hanging_git_clone_is_a_timed_out_git_error(bin_dir: Path, tmp_path: Path) -> None:
    write_script(bin_dir / "git", HANG_FOREVER)

    with pytest.raises(GitError) as caught:
        GitCli(timeout_seconds=TINY_TIMEOUT).clone("u", tmp_path / "y")

    assert str(caught.value) == "git clone failed: timed out after 0.3s"
    assert not caught.value.is_missing_binary


def test_a_hanging_spend_run_is_a_timed_out_spend_error(bin_dir: Path) -> None:
    write_script(bin_dir / "node", HANG_FOREVER)

    with pytest.raises(SpendError) as caught:
        NodeSpend(Path("s.ts"), Path("c"), timeout_seconds=TINY_TIMEOUT).report([])

    assert str(caught.value) == "spend failed: timed out after 0.3s"
    assert not caught.value.is_missing_binary
