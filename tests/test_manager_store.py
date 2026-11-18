from pathlib import Path

import pytest
from factories import FIXED_NOW

from code_factory.manager import (
    CandidateKind,
    DecisionRecord,
    HumanOutcomeRecord,
    ManagerRecord,
    ManagerVerdict,
    VerdictKind,
)
from code_factory.manager_store import (
    DecisionLogCorruptError,
    GlobalSoulMissingError,
    ManagerFileUnreadableError,
    ManagerRun,
    ManagerStore,
    StartFailure,
)
from code_factory.models import ManagerMode
from code_factory.task_store import StoreError

DECISION_ID = "T-0001-discuss-4"


def make_store(tmp_path: Path, customizations: bool = True) -> ManagerStore:
    tasks_dir = tmp_path / "tasks"
    customizations_dir = tmp_path / "customizations" if customizations else None
    return ManagerStore(tasks_dir, customizations_dir)


def approve_verdict() -> ManagerVerdict:
    return ManagerVerdict(verdict=VerdictKind.APPROVE, reason="fits", clauses=["C1"])


def decision_record(decision_id: str = DECISION_ID) -> DecisionRecord:
    return DecisionRecord(
        kind="decision",
        decision_id=decision_id,
        task_id="T-0001",
        stage="discuss",
        journal_len=4,
        mode=ManagerMode.SHADOW,
        verdict=approve_verdict(),
        soul_hash="abc123",
        thread_id=None,
        is_applied=False,
        forced_reason=None,
        at=FIXED_NOW,
    )


def test_records_round_trip_in_order(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    records: list[ManagerRecord] = [
        decision_record("T-0001-discuss-4"),
        HumanOutcomeRecord(
            kind="human_outcome",
            decision_id="T-0001-discuss-4",
            outcome=VerdictKind.APPROVE,
            at=FIXED_NOW,
        ),
        decision_record("T-0001-plan-6"),
    ]
    for record in records:
        store.append_record(record)

    assert store.read_records() == records


def test_no_decision_log_reads_as_empty(tmp_path: Path) -> None:
    assert make_store(tmp_path).read_records() == []


def test_corrupt_decision_line_raises_store_error(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.append_record(decision_record())
    log = tmp_path / "tasks" / "manager" / "decisions.jsonl"
    with log.open("a", encoding="utf-8") as handle:
        handle.write("{not json\n")

    with pytest.raises(StoreError, match="line 2"):
        store.read_records()


def manager_run(decision_id: str = DECISION_ID) -> ManagerRun:
    return ManagerRun(
        decision_id=decision_id,
        task_id="T-0001",
        stage="discuss",
        kind=CandidateKind.GATE,
        journal_len=4,
        branch="factory/T-0001",
        thread_id="thread-9",
        agent_run_id=None,
        started_at=FIXED_NOW,
    )


def test_run_record_round_trips(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    run = manager_run()

    assert store.read_run(DECISION_ID) is None
    store.write_run(run)

    assert store.read_run(DECISION_ID) == run
    assert run.is_released is False
    assert store.run_dir(DECISION_ID) == tmp_path / "tasks" / "manager" / "runs" / DECISION_ID


def test_list_run_ids_names_only_directories_holding_a_run_record(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    assert store.list_run_ids() == []
    store.write_run(manager_run("T-0002-plan-7"))
    store.write_run(manager_run(DECISION_ID))
    store.write_verdict("T-0003-discuss-2", approve_verdict())

    assert store.list_run_ids() == [DECISION_ID, "T-0002-plan-7"]


def test_start_failure_round_trips(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    failure = StartFailure(attempts=2, last_error="t3 down", at=FIXED_NOW)

    assert store.read_start_failure(DECISION_ID) is None
    store.write_start_failure(DECISION_ID, failure)

    assert store.read_start_failure(DECISION_ID) == failure
    assert store.list_run_ids() == []


def test_corrupt_start_failure_file_is_unreadable(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.run_dir(DECISION_ID).mkdir(parents=True)
    (store.run_dir(DECISION_ID) / "start.json").write_text("{", encoding="utf-8")

    with pytest.raises(ManagerFileUnreadableError):
        store.read_start_failure(DECISION_ID)


def test_verdict_round_trips(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.write_verdict(DECISION_ID, approve_verdict())

    assert store.read_verdict(DECISION_ID) == approve_verdict()


def test_absent_verdict_file_reads_as_none(tmp_path: Path) -> None:
    assert make_store(tmp_path).read_verdict(DECISION_ID) is None


def test_invalid_verdict_file_reads_as_none(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    run_dir = store.run_dir(DECISION_ID)
    run_dir.mkdir(parents=True)
    (run_dir / "verdict.json").write_text('{"verdict": "reject", "reason": "no"}', encoding="utf-8")

    assert store.read_verdict(DECISION_ID) is None


def test_global_soul_is_read_from_customizations(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    (tmp_path / "customizations").mkdir()
    (tmp_path / "customizations" / "soul.md").write_text("be kind", encoding="utf-8")

    assert store.read_global_soul() == "be kind"


def test_global_soul_missing_names_the_expected_path(tmp_path: Path) -> None:
    store = make_store(tmp_path)

    with pytest.raises(GlobalSoulMissingError) as raised:
        store.read_global_soul()

    expected = tmp_path / "customizations" / "soul.md"
    assert raised.value.path == expected
    assert str(expected) in str(raised.value)


def test_global_soul_unset_customizations_dir_raises(tmp_path: Path) -> None:
    store = make_store(tmp_path, customizations=False)

    with pytest.raises(GlobalSoulMissingError, match="customizations_dir is not set"):
        store.read_global_soul()


def test_project_soul_absent_is_none(tmp_path: Path) -> None:
    assert make_store(tmp_path).read_project_soul() is None


@pytest.mark.parametrize("layer", ["global", "project"])
def test_non_utf8_soul_raises_the_typed_error_naming_the_path(tmp_path: Path, layer: str) -> None:
    store = make_store(tmp_path)
    path = soul_path(store, layer)
    path.write_bytes(b"\xff\xfe soul")

    with pytest.raises(ManagerFileUnreadableError, match="not valid UTF-8") as raised:
        read_soul(store, layer)
    assert raised.value.path == path


def test_non_utf8_global_soul_raises_the_typed_error_naming_the_path(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    path = soul_path(store, "global")
    path.write_bytes(b"\xff\xfe soul")

    with pytest.raises(ManagerFileUnreadableError) as raised:
        store.read_global_soul()
    assert str(path) in str(raised.value)


@pytest.mark.parametrize("layer", ["global", "project"])
def test_unreadable_soul_raises_the_typed_error_naming_the_path(
    tmp_path: Path, layer: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make_store(tmp_path)
    path = soul_path(store, layer)
    path.write_text("be kind", encoding="utf-8")

    def refuse(self: Path, **_: str) -> str:
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "read_text", refuse)

    with pytest.raises(ManagerFileUnreadableError, match="cannot read") as raised:
        read_soul(store, layer)
    assert raised.value.path == path


def soul_path(store: ManagerStore, layer: str) -> Path:
    path = store.global_soul_path if layer == "global" else store.tasks_dir / "soul.md"
    assert path is not None
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def read_soul(store: ManagerStore, layer: str) -> str | None:
    return store.read_global_soul() if layer == "global" else store.read_project_soul()


def test_project_soul_round_trips(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.write_project_soul("prefer small diffs")

    assert store.read_project_soul() == "prefer small diffs"
    assert (tmp_path / "tasks" / "soul.md").is_file()


def test_desk_thread_round_trips(tmp_path: Path) -> None:
    store = make_store(tmp_path)

    assert store.read_desk_thread() is None
    store.write_desk_thread("desk-thread-1")

    assert store.read_desk_thread() == "desk-thread-1"


def test_well_formed_json_of_the_wrong_shape_in_decision_log_raises(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.manager_dir.mkdir(parents=True)
    store.decisions_path.write_text('{"kind": "decision"}\n', encoding="utf-8")

    with pytest.raises(DecisionLogCorruptError, match="line 1"):
        store.read_records()


def test_corrupt_run_file_raises(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    run_dir = store.run_dir(DECISION_ID)
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text("{not json", encoding="utf-8")

    with pytest.raises(ManagerFileUnreadableError):
        store.read_run(DECISION_ID)


def test_corrupt_desk_file_raises(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.manager_dir.mkdir(parents=True)
    (store.manager_dir / "desk.json").write_text("{}", encoding="utf-8")

    with pytest.raises(ManagerFileUnreadableError):
        store.read_desk_thread()


def test_non_utf8_verdict_file_reads_as_none(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    run_dir = store.run_dir(DECISION_ID)
    run_dir.mkdir(parents=True)
    (run_dir / "verdict.json").write_bytes(b"\xff\xfe\x00")

    assert store.read_verdict(DECISION_ID) is None


def manager_file(store: ManagerStore, name: str) -> Path:
    paths = {
        "decision log": store.decisions_path,
        "run record": store.run_dir(DECISION_ID) / "run.json",
        "start failure": store.run_dir(DECISION_ID) / "start.json",
        "desk file": store.manager_dir / "desk.json",
    }
    path = paths[name]
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def read_manager_file(store: ManagerStore, name: str) -> object:
    match name:
        case "decision log":
            return store.read_records()
        case "run record":
            return store.read_run(DECISION_ID)
        case "start failure":
            return store.read_start_failure(DECISION_ID)
        case _:
            return store.read_desk_thread()


MANAGER_FILES = ["decision log", "run record", "start failure", "desk file"]


@pytest.mark.parametrize("name", MANAGER_FILES)
def test_non_utf8_manager_file_raises_unreadable(tmp_path: Path, name: str) -> None:
    store = make_store(tmp_path)
    manager_file(store, name).write_bytes(b'{"kind": "\xff\xfe"}\n')

    with pytest.raises(ManagerFileUnreadableError, match="not valid UTF-8"):
        read_manager_file(store, name)


@pytest.mark.parametrize("name", MANAGER_FILES)
def test_manager_file_that_cannot_be_read_raises_unreadable(tmp_path: Path, name: str) -> None:
    store = make_store(tmp_path)
    manager_file(store, name).mkdir()

    with pytest.raises(ManagerFileUnreadableError, match="cannot read"):
        read_manager_file(store, name)
