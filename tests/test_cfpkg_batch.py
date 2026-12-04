import re
from datetime import UTC, datetime

import pytest
from cf import batch
from cf.errors import CliError, UsageError
from cf.jsonvalue import Json, ShapeError
from cf.model import Run, RunDetail


def cf_run(title: str, repo: str | None = "miracare", status: str = "waiting") -> Run:
    return Run("r-" + title[:5], "cf", 10, title, status, None, repo)


def parsed(*argv: str) -> batch.BatchArgs:
    return batch.parse_batch_args(list(argv))


def test_task_ids_size_and_dry_run_are_read_in_any_order() -> None:
    assert parsed("T-1", "--dry-run", "T-22", "--size", "3") == batch.BatchArgs(
        ("T-1", "T-22"), 3, True
    )
    assert parsed("T-1") == batch.BatchArgs(("T-1",), None, False)


@pytest.mark.parametrize("argv", [[], ["--size", "2"], ["T-1", "--size"], ["--dry-run"]])
def test_no_task_or_a_flag_without_its_value_is_a_usage_error(argv: list[str]) -> None:
    with pytest.raises(UsageError):
        batch.parse_batch_args(argv)


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["T-1", "T-2", "T-1"], "task listed twice: T-1"),
        (["T-1", "T-2", "T-1", "T-2"], "task listed twice: T-1, T-2"),
        (["T-1", "--size", "0"], "--size must be at least 1"),
        (["T-1", "--size", "-3"], "--size must be at least 1"),
        (["T-1", "--size", "ten"], "--size needs a whole number, got 'ten'"),
        (["T-1", "--force"], "unknown flag --force"),
        (["T-1", "miracare"], "miracare is not a task id (T-NNNN)"),
    ],
)
def test_a_bad_argument_is_named(argv: list[str], message: str) -> None:
    with pytest.raises(CliError, match=re.escape(message)) as error:
        batch.parse_batch_args(argv)
    assert not isinstance(error.value, UsageError)


def test_size_one_is_allowed() -> None:
    assert parsed("T-1", "--size", "1").size == 1


def test_the_size_is_the_flag_then_the_repo_config_then_ten() -> None:
    assert batch.resolve_size(4, {"mergeBatch": {"size": 7}}) == 4
    assert batch.resolve_size(None, {"mergeBatch": {"size": 7}}) == 7
    assert batch.resolve_size(None, {"mergeBatch": {}}) == 10
    assert batch.resolve_size(None, {"mergeBatch": {"size": None}}) == 10
    assert batch.resolve_size(None, {}) == 10
    assert batch.DEFAULT_BATCH_SIZE == 10


def test_a_config_size_below_one_is_refused_not_replaced() -> None:
    with pytest.raises(CliError, match=r"mergeBatch\.size in the repo config must be at least 1"):
        batch.resolve_size(None, {"mergeBatch": {"size": 0}})


def test_a_task_is_its_id_and_the_title_of_its_run() -> None:
    assert batch.task_of(cf_run("T-0102 reacts to a merged PR")) == {
        "id": "T-0102",
        "title": "reacts to a merged PR",
    }


def test_one_batch_is_one_repo() -> None:
    assert batch.single_repo([cf_run("T-1 a"), cf_run("T-2 b")]) == "miracare"
    with pytest.raises(CliError, match=r"different repos \(miracare, other\)"):
        batch.single_repo([cf_run("T-1 a"), cf_run("T-2 b", "other")])
    with pytest.raises(CliError, match="has no repo tag"):
        batch.single_repo([cf_run("T-1 a", None)])


REPO_CONFIG: dict[str, Json] = {
    "project": "/factory/repos/miracare",
    "baseRef": "main",
    "mergeMethod": "squash",
    "verifyCommand": "make verify",
    "implementer": {"instanceId": "claudeAgent", "model": "m"},
    "debt": {"enabled": False},
    "runtime": {"enabled": False, "composeFiles": ["compose.yaml"], "service": "web"},
    "postMerge": {"command": "make live", "timeoutMinutes": 30, "other": 1},
    "mergeBatch": {"size": 4, "ignoreWorkflows": ["ci.yml"], "deployTimeoutMinutes": 20, "x": 1},
}


def test_the_payload_carries_the_repo_the_tasks_the_size_and_only_the_config_the_run_reads() -> (
    None
):
    payload = batch.batch_payload("miracare", [cf_run("T-1 a b")], 5, REPO_CONFIG, is_dry_run=True)
    assert payload == {
        "repo": "miracare",
        "tasks": [{"id": "T-1", "title": "a b"}],
        "size": 5,
        "config": {
            "project": "/factory/repos/miracare",
            "baseRef": "main",
            "mergeMethod": "squash",
            "runtime": {"enabled": False},
            "postMerge": {"command": "make live", "timeoutMinutes": 30},
            "mergeBatch": {
                "size": 4,
                "ignoreWorkflows": ["ci.yml"],
                "deployTimeoutMinutes": 20,
            },
        },
        "isDryRun": True,
    }


def test_blocks_the_config_does_not_have_are_left_out_and_a_missing_base_is_an_error() -> None:
    minimal: dict[str, Json] = {"project": "/p", "baseRef": "main", "mergeMethod": "squash"}
    assert batch.batch_config(minimal) == minimal
    for missing in ("project", "baseRef", "mergeMethod"):
        broken = {k: v for k, v in minimal.items() if k != missing}
        with pytest.raises(ShapeError, match=f"field {missing} is not a string"):
            batch.batch_config(broken)
    with pytest.raises(ShapeError, match="postMerge is not an object"):
        batch.batch_config({**minimal, "postMerge": "make live"})


def test_a_key_names_the_batch_and_the_minute_so_a_later_batch_is_a_new_run() -> None:
    at = datetime(2026, 12, 4, 10, 5, 59, tzinfo=UTC)
    key = batch.batch_key("miracare", parsed("T-1", "T-2"), 10, at)
    assert key.startswith("cf-merge-batch/miracare/")
    assert key.endswith("/20261204T1005")
    assert key == batch.batch_key("miracare", parsed("T-1", "T-2"), 10, at.replace(second=1))
    later = batch.batch_key("miracare", parsed("T-1", "T-2"), 10, at.replace(minute=6))
    assert later != key
    others = [
        batch.batch_key("miracare", parsed("T-2", "T-1"), 10, at),
        batch.batch_key("miracare", parsed("T-1", "T-2"), 5, at),
        batch.batch_key("miracare", parsed("T-1", "T-2", "--dry-run"), 10, at),
        batch.batch_key("other", parsed("T-1", "T-2"), 10, at),
    ]
    assert len({key, *others}) == 5


def detail(status: str, result: str | None, run_detail: str | None = None) -> RunDetail:
    run = Run("r", "cf-merge-batch", 1, "merge-batch", status, run_detail, "miracare")
    return RunDetail(run=run, steps=(), result=result)


def test_a_dry_run_is_ended_when_its_status_is_an_end_status() -> None:
    assert not batch.is_ended(detail("running", None))
    assert not batch.is_ended(detail("waiting", None))
    for status in ("completed", "stopped", "cancelled", "skipped"):
        assert batch.is_ended(detail(status, None))


def test_a_completed_dry_run_prints_its_plan_and_a_stopped_one_its_reason() -> None:
    assert batch.dry_run_text(detail("completed", "the plan")) == ("the plan", True)
    assert batch.dry_run_text(detail("stopped", None, "refused: T-1: no PR")) == (
        "refused: T-1: no PR",
        False,
    )
    assert batch.dry_run_text(detail("failed", None)) == ("the dry run ended failed", False)
    assert batch.dry_run_text(detail("completed", None)) == ("the dry run ended completed", False)
