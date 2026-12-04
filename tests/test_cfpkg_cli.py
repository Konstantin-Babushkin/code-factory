import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from cf.cli import Context, main
from cf.errors import SpendError
from cf.model import Run, RunDetail, SpendReport, Step
from cf_fakes import FakeGit, FakeSpend, FakeT3

NOW = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)


def run(
    run_id: str,
    title: str,
    status: str = "running",
    workflow: str = "cf",
    repo: str | None = "code-factory",
) -> Run:
    return Run(run_id, workflow, 4, title, status, None, repo)


class World:
    def __init__(self, tmp_path: Path, stdin: str = "") -> None:
        self.t3 = FakeT3()
        self.git = FakeGit()
        self.spend = FakeSpend()
        self.root = tmp_path / "workflows"
        self.repos = tmp_path / "repos"
        self.stdin = stdin
        self.sleeps: list[float] = []

    def cf(self, *argv: str) -> int:
        ctx = Context(
            t3=self.t3,
            git=self.git,
            spend=self.spend,
            workflows_root=self.root,
            repos_dir=self.repos,
            now=lambda: NOW,
            read_stdin=lambda: self.stdin,
            sleep=self.sleeps.append,
        )
        return main(ctx, list(argv))

    def write_config(self, name: str, text: str) -> Path:
        path = self.root / "config" / "repos" / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def write_example(self, text: str = '{"project": null, "verify": "make verify"}') -> None:
        path = self.root / "config.example" / "repos" / "example.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def test_no_command_and_an_unknown_command_print_usage_and_fail(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert world.cf() == 1
    assert world.cf("bogus") == 1
    assert capsys.readouterr().err.count("cf add <repo>") == 2
    assert world.t3.calls == []


def test_ls_shows_live_cf_runs_and_all_shows_ended_ones(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.t3.runs = [run("r1", "T-1 live", "waiting"), run("r2", "T-2 done", "completed")]

    assert world.cf("ls") == 0
    assert capsys.readouterr().out.splitlines() == [
        f"r1  v4  {'code-factory':16}  waiting    {'':28}  T-1 live"
    ]
    assert world.cf("ls", "--all") == 0
    assert len(capsys.readouterr().out.splitlines()) == 2


def test_ls_says_so_when_no_cf_run_is_live(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    hint = "no live cf runs (use --all to include ended runs)\n"

    assert world.cf("ls") == 0
    assert capsys.readouterr().out == hint
    world.t3.runs = [run("r2", "T-2 done", "completed"), run("w1", "other", "running", "other")]
    assert world.cf("ls") == 0
    assert capsys.readouterr().out == hint


def test_ls_all_says_so_when_there_is_no_cf_run_at_all(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert world.cf("ls", "--all") == 0
    assert capsys.readouterr().out == "no cf runs\n"


def test_show_by_task_id_prints_header_steps_and_no_result_when_absent(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.t3.runs = [run("r1", "T-1 live", "waiting")]
    world.t3.steps = {
        "r1": (Step("id", "step", "completed"), Step("implement", "agent", "running"))
    }

    assert world.cf("show", "T-1") == 0
    assert capsys.readouterr().out.splitlines() == [
        "T-1 live  [waiting]  ",
        "  completed  step   id",
        "  running    agent  implement",
    ]
    assert world.t3.calls == ["list", "show r1"]


def test_show_a_run_id_does_not_list_runs(world: World) -> None:
    world.t3.runs = [run("r1", "T-1 live")]

    assert world.cf("show", "r1") == 0
    assert world.t3.calls == ["show r1"]


def test_show_an_unknown_task_fails_with_one_line(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert world.cf("show", "T-9") == 1
    assert capsys.readouterr().err == "no cf run for T-9\n"


def test_a_failing_port_is_one_line_and_exit_1(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.t3.failing = {"list"}

    assert world.cf("ls") == 1
    assert capsys.readouterr().err == "t3 workflow list failed: list broke\n"


def test_answer_signals_the_last_open_question_with_choice_and_reason(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.t3.runs = [run("r1", "T-1 x", "waiting")]
    world.t3.steps = {"r1": (Step("human-1", "ask", "running"), Step("human-2", "ask", "running"))}

    assert world.cf("answer", "T-1", "changes", "fix", "the", "bug") == 0
    assert world.t3.calls[-1] == "answer r1 human-2"
    assert world.t3.answered == {"choice": "changes", "reason": "fix the bug"}
    assert capsys.readouterr().out == "signalled\n"


def test_answer_without_an_open_question_fails(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.t3.runs = [run("r1", "T-1 x")]

    assert world.cf("answer", "r1", "merge") == 1
    assert capsys.readouterr().err == "no open question on that run\n"
    assert not any(c.startswith("answer") for c in world.t3.calls)


def test_pause_stores_the_deadline_and_reason(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert world.cf("pause", "30", "deploy", "window") == 0
    assert world.t3.store["cf/pause"] == {
        "until": "2026-11-26T10:30:00+00:00",
        "reason": "deploy window",
    }
    assert capsys.readouterr().out == "paused until 2026-11-26T10:30:00+00:00\n"


@pytest.mark.parametrize("argv", [("pause",), ("pause", "soon")])
def test_pause_needs_a_number_of_minutes(world: World, argv: tuple[str, ...]) -> None:
    assert world.cf(*argv) == 1
    assert world.t3.store == {}


@pytest.mark.parametrize("minutes", ["0", "-30", "525601", "99999999999"])
def test_pause_rejects_minutes_outside_one_to_a_year(
    world: World, capsys: pytest.CaptureFixture[str], minutes: str
) -> None:
    assert world.cf("pause", minutes) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "cf pause <minutes>" in captured.err
    assert world.t3.store == {}


@pytest.mark.parametrize("minutes", ["1", "525600"])
def test_pause_accepts_the_smallest_and_largest_minutes(world: World, minutes: str) -> None:
    assert world.cf("pause", minutes) == 0
    assert "cf/pause" in world.t3.store


def test_unpause_wakes_each_run_waiting_on_the_pause_and_survives_a_failed_wake(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.t3.runs = [run("r1", "T-1", "waiting"), run("r2", "T-2", "running")]
    world.t3.steps = {"r1": (Step("implement/pause-wait-1", "wait", "running"),)}
    world.t3.failing = {"wake_wait"}
    world.t3.store["cf/pause"] = {}

    assert world.cf("unpause") == 0
    captured = capsys.readouterr()
    assert "cf/pause" not in world.t3.store
    assert captured.out == "unpaused (1 waiting runs woken)\n"
    assert "could not wake r1 on implement/pause-wait-1" in captured.err
    assert "show r2" not in world.t3.calls


def test_unpause_without_a_run_list_still_deletes_the_pause(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.t3.failing = {"list"}

    assert world.cf("unpause") == 0
    captured = capsys.readouterr()
    assert captured.out == "unpaused (0 waiting runs woken)\n"
    assert "could not list runs waiting on the pause" in captured.err


def test_hold_stores_the_reason_and_unhold_releases_and_wakes_the_runs(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert world.cf("hold", "radar", "live", "failed") == 0
    stored = world.t3.store["cf/hold/radar"]
    assert isinstance(stored, dict)
    assert stored["reason"] == "live failed"
    assert stored["since"] == "2026-11-26T10:00:00.000Z"

    assert world.cf("unhold", "radar") == 0
    assert "cf/hold/radar" not in world.t3.store
    assert world.t3.calls[-1] == "wake_channel cf cf-hold"
    assert capsys.readouterr().out == "radar on hold: live failed\nradar released\n"


@pytest.mark.parametrize(
    "argv", [("hold",), ("hold", "radar"), ("hold", "../x", "why"), ("unhold",), ("unhold", "a b")]
)
def test_hold_and_unhold_reject_bad_arguments_before_touching_t3(
    world: World, argv: tuple[str, ...]
) -> None:
    assert world.cf(*argv) == 1
    assert world.t3.calls == []


def test_unhold_succeeds_when_the_wake_fails(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.t3.failing = {"wake_channel"}

    assert world.cf("unhold", "radar") == 0
    assert "radar released" in capsys.readouterr().out


def test_status_prints_the_pause_and_the_holds_not_the_rest_of_the_store(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.t3.store["cf/pause"] = {"until": "2026-11-26T11:00:00+00:00", "reason": "deploy"}
    world.t3.store["cf/pause-other"] = {"until": "x", "reason": "not the pause"}
    world.t3.store["cf/alerts/image/abc"] = "sent"
    world.t3.store["cf/watcher/shift"] = "log"
    world.t3.store["cf/next-id"] = 109
    world.t3.store["cf/hold/radar"] = {"since": "s", "reason": "why", "pr": None, "revertPr": "u"}

    assert world.cf("status") == 0
    assert capsys.readouterr().out == (
        "paused until 2026-11-26T11:00:00+00:00  deploy\n"
        "\nholds:\n  radar  since s  why  revert=u\n"
    )
    assert not any(call.startswith("store_text") for call in world.t3.calls)


def test_status_reports_a_past_pause_as_not_paused_and_keeps_the_key(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.t3.store["cf/pause"] = {"until": "2026-11-26T09:00:00+00:00", "reason": "deploy"}

    assert world.cf("status") == 0
    assert capsys.readouterr().out == "not paused\n\nholds: none\n"
    assert "cf/pause" in world.t3.store
    assert not any(call.startswith(("store_delete", "store_set")) for call in world.t3.calls)


def test_status_ignores_a_key_that_only_starts_with_the_pause_key(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.t3.store["cf/pause-x"] = {"until": "x", "reason": "not the pause"}

    assert world.cf("status") == 0
    assert capsys.readouterr().out == "not paused\n\nholds: none\n"


def test_status_with_only_a_pause(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.t3.store["cf/pause"] = {"until": "2026-11-26T11:00:00+00:00", "reason": "deploy"}

    assert world.cf("status") == 0
    assert capsys.readouterr().out == (
        "paused until 2026-11-26T11:00:00+00:00  deploy\n\nholds: none\n"
    )


def test_status_with_an_empty_store(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.cf("status") == 0
    assert capsys.readouterr().out == "not paused\n\nholds: none\n"


def test_status_with_no_pause_and_no_holds(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.t3.store["cf/alerts/image/abc"] = "sent"

    assert world.cf("status") == 0
    assert capsys.readouterr().out == "not paused\n\nholds: none\n"


def test_spend_defaults_to_live_tasks(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.t3.runs = [
        run("r1", "T-0110 b"),
        run("r2", "T-0108 a", "waiting"),
        run("r3", "T-1", "stopped"),
    ]
    world.spend.report_value = SpendReport("UTC", 5.0, {"T-0108": 1.0, "T-0110": 2.0}, ("m",))

    assert world.cf("spend") == 0
    assert world.spend.asked == [["T-0108", "T-0110"]]
    assert capsys.readouterr().out.splitlines() == [
        "today (UTC): $5.00",
        "  T-0108  $1.00",
        "  T-0110  $2.00",
        "unpriced models counted at the dearest known price: m",
    ]


def test_spend_rejects_a_bad_task_id_before_asking(world: World) -> None:
    assert world.cf("spend", "../x") == 1
    assert world.spend.asked == []


def test_spend_without_node_says_so_and_other_failures_keep_their_detail(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.spend.error = SpendError("spend", 127, "node not on PATH", is_missing_binary=True)
    assert world.cf("spend", "T-1") == 1
    assert capsys.readouterr().err == "cf spend needs node on PATH\n"

    world.spend.error = SpendError("spend", 2, "boom")
    assert world.cf("spend", "T-1") == 1
    assert capsys.readouterr().err == "spend failed: boom\n"


def test_add_starts_a_cf_run_from_the_repo_config_and_stdin_brief(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.write_config("radar", '{"verify": "make verify", "debt": {"on": true}}')
    world.stdin = "the brief"

    assert world.cf("add", "radar", "Title", "--brief", "-", "--id", "T-5", "--set", "x=1") == 0
    assert world.t3.started == {
        "repo": "radar",
        "title": "Title",
        "brief": "the brief",
        "config": {"verify": "make verify", "x": 1},
        "id": "T-5",
    }
    assert world.t3.calls[0].startswith("start cf cf/radar/")
    assert capsys.readouterr().out == "new-run  running  Title\n"


def test_add_reads_the_brief_from_a_file(world: World, tmp_path: Path) -> None:
    world.write_config("radar", "{}")
    brief = tmp_path / "brief.md"
    brief.write_text("from file", encoding="utf-8")

    assert world.cf("add", "radar", "T", "--brief", str(brief)) == 0
    assert isinstance(world.t3.started, dict)
    assert world.t3.started["brief"] == "from file"


@pytest.mark.parametrize("argv", [("add",), ("add", "radar"), ("add", "radar", "T")])
def test_add_without_title_or_brief_fails_and_starts_nothing(
    world: World, argv: tuple[str, ...]
) -> None:
    world.write_config("radar", "{}")

    assert world.cf(*argv) == 1
    assert world.t3.calls == []


def test_add_for_an_unknown_repo_names_the_missing_config(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert world.cf("add", "nope", "T", "--brief", "-") == 1
    assert capsys.readouterr().err.startswith("no repo config ")
    assert world.t3.calls == []


def test_add_with_a_path_shaped_repo_name_prints_usage_and_starts_nothing(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert world.cf("add", "../x", "T", "--brief", "-") == 1
    assert capsys.readouterr().err.startswith("cf — code-factory")
    assert world.t3.calls == []


def test_add_with_an_unreadable_brief_file_says_so_and_starts_nothing(
    world: World, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    world.write_config("radar", "{}")
    not_utf8 = tmp_path / "binary.md"
    not_utf8.write_bytes(b"\xff\xfe\x00")

    for source in (tmp_path / "missing.md", tmp_path, not_utf8):
        assert world.cf("add", "radar", "T", "--brief", str(source)) == 1
        error_lines = capsys.readouterr().err.splitlines()
        assert len(error_lines) == 1
        assert error_lines[0].startswith(f"cannot read brief {source}: ")
    assert world.t3.calls == []


def test_add_with_an_unreadable_repo_config_says_so_and_starts_nothing(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    config_path = world.write_config("radar", "{}")
    config_path.write_bytes(b"\xff\xfe\x00")
    assert world.cf("add", "radar", "T", "--brief", "-") == 1
    unreadable_file_error = capsys.readouterr().err.splitlines()

    config_path.unlink()
    config_path.mkdir()
    assert world.cf("add", "radar", "T", "--brief", "-") == 1
    unreadable_dir_error = capsys.readouterr().err.splitlines()

    for error_lines in (unreadable_file_error, unreadable_dir_error):
        assert len(error_lines) == 1
        assert error_lines[0].startswith(f"cannot read repo config {config_path}: ")
    assert world.t3.calls == []


def test_add_with_an_empty_brief_fails(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.write_config("radar", "{}")

    assert world.cf("add", "radar", "T", "--brief", "-") == 1
    assert capsys.readouterr().err == "--brief is required\n"


def test_init_clones_registers_the_project_and_writes_the_config(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.write_example()

    assert world.cf("init", "https://github.com/org/foo.git") == 0
    checkout = world.repos / "foo"
    assert world.git.cloned == [("https://github.com/org/foo.git", checkout)]
    assert world.t3.calls == [f"add_project {checkout}"]
    written = json.loads((world.root / "config" / "repos" / "foo.json").read_text("utf-8"))
    assert written == {"project": str(checkout), "verify": "make verify"}
    assert f"cloned https://github.com/org/foo.git to {checkout}" in capsys.readouterr().out


def test_init_reuses_a_checkout_and_keeps_an_existing_config(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.write_example()
    (world.repos / "foo").mkdir(parents=True)
    config = world.write_config("foo", '{"mine": true}')

    assert world.cf("init", "https://x/foo.git") == 0
    assert world.git.cloned == []
    assert config.read_text(encoding="utf-8") == '{"mine": true}'
    assert "exists, kept" in capsys.readouterr().out


def test_init_treats_an_already_registered_project_as_success(world: World) -> None:
    world.write_example()
    world.t3.existing_project = True

    assert world.cf("init", "https://x/foo.git") == 0
    assert (world.root / "config" / "repos" / "foo.json").exists()


def test_init_git_failure_is_one_line_and_leaves_no_config(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.write_example()
    world.git.fails = True

    assert world.cf("init", "https://x/foo.git") == 1
    assert capsys.readouterr().err == "cf init: git clone failed: fatal: repository not found\n"
    assert world.t3.calls == []
    assert not (world.root / "config" / "repos" / "foo.json").exists()


def test_init_t3_failure_is_prefixed_and_leaves_no_config(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.write_example()
    world.t3.failing = {"add_project"}

    assert world.cf("init", "https://x/foo.git") == 1
    assert "cf init: t3 workflow add_project failed" in capsys.readouterr().err
    assert not (world.root / "config" / "repos" / "foo.json").exists()


def test_init_without_the_deployed_example_fails_before_cloning(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert world.cf("init", "https://x/foo.git") == 1
    assert "run make t3.deploy" in capsys.readouterr().err
    assert world.git.cloned == []


def test_init_with_an_unreadable_example_says_so_and_writes_no_config(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    example = world.root / "config.example" / "repos" / "example.json"
    example.mkdir(parents=True)

    assert world.cf("init", "https://x/foo.git") == 1
    error_lines = capsys.readouterr().err.splitlines()
    assert len(error_lines) == 1
    assert error_lines[0].startswith(f"cannot read example config {example}: ")
    assert not (world.root / "config" / "repos" / "foo.json").exists()


def test_init_with_an_unwritable_config_dir_says_so(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.write_example()
    (world.root / "config").mkdir()
    (world.root / "config" / "repos").write_text("not a dir", encoding="utf-8")

    assert world.cf("init", "https://x/foo.git") == 1
    error_lines = capsys.readouterr().err.splitlines()
    assert len(error_lines) == 1
    assert error_lines[0].startswith(
        f"cannot write config {world.root / 'config' / 'repos' / 'foo.json'}: "
    )


@pytest.mark.parametrize(
    "argv", [("init",), ("init", "u", "bad name"), ("init", "u", "n", "extra")]
)
def test_init_rejects_bad_arguments(world: World, argv: tuple[str, ...]) -> None:
    world.write_example()

    assert world.cf(*argv) == 1
    assert world.git.cloned == []


MIRACARE = (
    '{"project": "/factory/repos/miracare", "baseRef": "main", "mergeMethod": "squash",'
    ' "mergeBatch": {"size": 4}}'
)


def batch_world(world: World) -> None:
    world.write_config("miracare", MIRACARE)
    world.t3.runs = [
        run("r1", "T-1 first", "waiting", repo="miracare"),
        run("r2", "T-2 second", "waiting", repo="miracare"),
        run("r9", "T-9 elsewhere", "waiting", repo="other"),
    ]


def test_merge_batch_starts_one_run_with_the_tasks_in_order_and_says_how_to_follow_it(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    batch_world(world)

    assert world.cf("merge-batch", "T-2", "T-1") == 0

    assert isinstance(world.t3.started, dict)
    assert world.t3.started["tasks"] == [
        {"id": "T-2", "title": "second"},
        {"id": "T-1", "title": "first"},
    ]
    assert world.t3.started["size"] == 4
    assert world.t3.started["isDryRun"] is False
    assert world.t3.started["repo"] == "miracare"
    assert world.t3.calls[-1].startswith("start cf-merge-batch cf-merge-batch/miracare/")
    out = capsys.readouterr().out
    assert "new-run  merge-batch miracare: 2 PRs, size 4" in out
    assert "cf show new-run" in out
    assert world.sleeps == []


def test_merge_batch_size_flag_beats_the_config(world: World) -> None:
    batch_world(world)

    assert world.cf("merge-batch", "T-1", "--size", "1") == 0
    assert isinstance(world.t3.started, dict)
    assert world.t3.started["size"] == 1


def test_merge_batch_refuses_a_held_repo_before_starting_anything(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    batch_world(world)
    world.t3.store["cf/hold/miracare"] = {"since": "s", "reason": "live test failed"}

    assert world.cf("merge-batch", "T-1") == 1

    assert capsys.readouterr().err == (
        "miracare is on hold: cf unhold miracare first (cf status lists the holds)\n"
    )
    assert world.t3.started is None


def test_a_hold_on_another_repo_does_not_stop_a_batch(world: World) -> None:
    batch_world(world)
    world.t3.store["cf/hold/other"] = {"since": "s", "reason": "x"}

    assert world.cf("merge-batch", "T-1") == 0


def test_merge_batch_refuses_tasks_of_two_repos_an_unknown_task_and_a_missing_config(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    batch_world(world)

    assert world.cf("merge-batch", "T-1", "T-9") == 1
    assert "tasks of different repos (miracare, other)" in capsys.readouterr().err
    assert world.cf("merge-batch", "T-5") == 1
    assert capsys.readouterr().err == "no cf run for T-5\n"
    world.t3.runs.append(run("r3", "T-3 third", "waiting", repo="norepo"))
    assert world.cf("merge-batch", "T-3") == 1
    assert "no repo config" in capsys.readouterr().err
    assert world.t3.started is None


def test_merge_batch_with_no_task_prints_usage(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert world.cf("merge-batch") == 1
    assert "cf merge-batch <T-NNNN ...>" in capsys.readouterr().err


def planned(text: str) -> RunDetail:
    return RunDetail(run("new-run", "merge-batch", "completed"), (), text)


def test_a_dry_run_waits_for_the_plan_and_prints_it(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    batch_world(world)
    working = RunDetail(run("new-run", "merge-batch", "running"), (), None)
    world.t3.details["new-run"] = [working, working, planned("chunk 1/1: ...")]

    assert world.cf("merge-batch", "T-1", "--dry-run") == 0

    assert isinstance(world.t3.started, dict)
    assert world.t3.started["isDryRun"] is True
    assert capsys.readouterr().out == "chunk 1/1: ...\n"
    assert world.sleeps == [2.0, 2.0]


def test_a_dry_run_that_the_plan_refuses_prints_why_and_fails(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    batch_world(world)
    stopped = Run(
        "new-run", "cf-merge-batch", 1, "merge-batch", "stopped", "refused: T-1: no PR", "miracare"
    )
    world.t3.details["new-run"] = [RunDetail(stopped, (), None)]

    assert world.cf("merge-batch", "T-1", "--dry-run") == 1

    captured = capsys.readouterr()
    assert captured.out == "refused: T-1: no PR\n"
    assert captured.err == "dry run: refused, nothing would be merged\n"


def test_a_dry_run_that_never_ends_says_where_to_look(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    batch_world(world)
    world.t3.details["new-run"] = [RunDetail(run("new-run", "merge-batch", "running"), (), None)]

    assert world.cf("merge-batch", "T-1", "--dry-run") == 1

    assert capsys.readouterr().err == "the dry run new-run did not end in time: cf show new-run\n"
    assert len(world.sleeps) == 90
