import json
from pathlib import Path

import pytest
from cf.jsonvalue import ShapeError
from cf.model import Run, Step, StoreEntry
from cf.ports.spend import parse_spend_report
from cf.ports.t3 import parse_run_detail, parse_runs, parse_started, parse_store_entries

FIXTURES = Path(__file__).parent / "fixtures" / "t3" / "0.1.12"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_the_recorded_run_list_parses_into_typed_runs() -> None:
    runs = parse_runs(fixture("workflow-list.json"))

    assert len(runs) == 6
    assert runs[0].title.startswith("T-0146 cf-ports 11")
    assert runs[0] == Run(
        run_id="e0558db5dcef723d6d3facf50c995c8f",
        workflow="cf",
        version=4,
        title=runs[0].title,
        status="waiting",
        detail="agent implement",
        repo="code-factory",
        started_at="2026-11-27T02:09:32.799Z",
    )
    completed = next(r for r in runs if r.status == "completed" and r.workflow == "cf")
    assert completed.detail is None
    assert {r.workflow for r in runs} == {"cf", "cf-watch"}
    assert {r.repo for r in runs if r.workflow == "cf"} == {"code-factory"}
    assert {r.repo for r in runs if r.workflow == "cf-watch"} == {None}


def run_with_tags(tags: object) -> str:
    return json.dumps([{"runId": "r", "tags": tags}])


@pytest.mark.parametrize(
    ("tags", "repo"),
    [
        (["cf", "enji-guard-radar", "T-0235", "debt"], "enji-guard-radar"),
        (["cf", "code-factory", "T-0146"], "code-factory"),
        (["cf"], None),
        ([], None),
        (None, None),
        (["cf-watch", "code-factory"], None),
    ],
)
def test_the_repo_is_the_tag_after_the_leading_cf_tag(
    tags: list[str] | None, repo: str | None
) -> None:
    assert parse_runs(run_with_tags(tags))[0].repo == repo


def test_a_run_without_a_tags_key_has_no_repo() -> None:
    assert parse_runs('[{"runId": "r"}]')[0].repo is None


@pytest.mark.parametrize("tags", ["cf", {"0": "cf"}, ["cf", 7]])
def test_malformed_tags_are_a_shape_error(tags: object) -> None:
    with pytest.raises(ShapeError):
        parse_runs(run_with_tags(tags))


def test_the_recorded_run_detail_parses_run_steps_and_result() -> None:
    detail = parse_run_detail(fixture("workflow-show.json"))

    assert detail.run.title.startswith("T-0143 cf-ports 13")
    assert detail.run.status == "completed"
    assert detail.steps[0] == Step(name="id", kind="step", status="completed")
    assert {s.kind for s in detail.steps} >= {"step", "agent"}
    assert isinstance(detail.result, dict)
    assert detail.result["outcome"] == "merged, live test passed"


def test_a_run_detail_without_a_result_has_none() -> None:
    text = json.dumps({"run": {"runId": "r", "result": None}, "steps": []})
    assert parse_run_detail(text).result is None


def test_the_recorded_store_list_keeps_string_and_number_values() -> None:
    entries = parse_store_entries(fixture("store-list.json"))

    assert StoreEntry("cf/alerts/hold/code-factory", "off") in entries
    assert StoreEntry("cf/next-id", 147) in entries
    assert len(entries) == 5


def test_the_recorded_empty_question_list_is_an_empty_json_list() -> None:
    assert json.loads(fixture("workflow-questions.json")) == []


def test_a_started_run_reads_its_id_and_status() -> None:
    text = json.dumps({"run": {"runId": "r1", "status": "running", "workflow": "cf"}})
    assert parse_started(text).run_id == "r1"
    assert parse_started(text).status == "running"


@pytest.mark.parametrize(
    "text",
    ["not json", "{}", '{"run": {}}', '[{"workflow": "cf"}]', '[{"runId": "r", "version": "4"}]'],
)
def test_output_that_does_not_fit_the_model_is_a_shape_error(text: str) -> None:
    with pytest.raises(ShapeError):
        parse_runs(text)


def test_parsers_reject_the_wrong_top_level_shape() -> None:
    with pytest.raises(ShapeError):
        parse_run_detail("[]")
    with pytest.raises(ShapeError):
        parse_run_detail('{"run": {"runId": "r"}, "steps": {}}')
    with pytest.raises(ShapeError):
        parse_store_entries("{}")
    with pytest.raises(ShapeError):
        parse_store_entries('[{"value": 1}]')
    with pytest.raises(ShapeError):
        parse_started("{}")


def test_the_spend_report_keeps_the_asked_tasks_and_the_unknown_models() -> None:
    text = json.dumps(
        {
            "timeZone": "Asia/Singapore",
            "dayUsd": 83.74,
            "tasks": {"T-1": 4.09, "T-2": 0, "T-9": 1},
            "unknownModels": ["claude-new"],
        }
    )
    report = parse_spend_report(text, ["T-1", "T-2"])

    assert report.time_zone == "Asia/Singapore"
    assert report.day_usd == 83.74
    assert report.task_usd == {"T-1": 4.09, "T-2": 0.0}
    assert report.unknown_models == ("claude-new",)


@pytest.mark.parametrize(
    "data",
    [
        {"dayUsd": 1, "tasks": {}, "unknownModels": []},
        {"timeZone": "UTC", "dayUsd": 1, "tasks": {}, "unknownModels": [1]},
        {"timeZone": "UTC", "dayUsd": 1, "tasks": {}, "unknownModels": []},
    ],
)
def test_a_spend_report_missing_a_field_or_a_requested_task_is_a_shape_error(
    data: dict[str, object],
) -> None:
    with pytest.raises(ShapeError):
        parse_spend_report(json.dumps(data), ["T-1"] if "timeZone" in data else [])
