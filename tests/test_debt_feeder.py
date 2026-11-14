import logging
from datetime import date
from pathlib import Path

import pytest
from factories import make_task, resume_for, seed_task
from fakes import FakeSourceControl, missing_path_error
from tick_harness import Rig, rig_for

from code_factory.debt_feeder import (
    MAX_ITEM_CHARS,
    DebtFeeder,
    DebtItem,
    Effort,
    Severity,
    label_value,
    parse_item,
    pick_item,
    rank_key,
)
from code_factory.lifecycle import DecisionReason
from code_factory.models import (
    DebtFeederConfig,
    DebtPreference,
    FactoryConfig,
    TargetConfig,
    Task,
    TaskKind,
)
from code_factory.ports import SourceControlError
from code_factory.status import Status
from code_factory.task_store import LoadedTasks
from code_factory.tick import Tick

BACKLOG = "docs/tech_debt/active"
LABELS = DebtFeederConfig(enabled=True)


def item_text(
    title: str = "Some debt", severity: str | None = None, effort: str | None = None, day: str = ""
) -> str:
    lines = [f"# {title}", ""]
    lines += [f"Severity: {severity}"] if severity else []
    lines += [f"Effort: {effort}"] if effort else []
    lines += [f"Date: {day}"] if day else []
    return "\n".join([*lines, "", "## Context", "text", ""])


def ranked(
    name: str, severity: Severity | None, effort: Effort | None, filed: date | None = None
) -> DebtItem:
    return DebtItem(f"{BACKLOG}/{name}.md", name, "", severity, effort, filed)


def rig_with(tmp_path: Path, files: dict[str, str]) -> Rig:
    rig = rig_for(tmp_path)
    rig.configure(debt_feeder=DebtFeederConfig(enabled=True))
    rig.source_control.files_at_ref.update(files)
    return rig


def feed(rig: Rig) -> Task | None:
    feeder = DebtFeeder(rig.store, rig.source_control, rig.clock)
    return feeder.feed(rig.store.load_tasks(), rig.store.load_config())


def seed(rig: Rig, task_id: str, status: Status, *, source: str | None = None) -> None:
    task = make_task(
        status,
        task_id=task_id,
        slug=f"seed-{task_id.lower()}",
        resume_status=resume_for(status),
        source=source,
        kind=TaskKind.DEBT if source else TaskKind.FEATURE,
    )
    seed_task(rig.store, task)


def records(caplog: pytest.LogCaptureFixture, message: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.message == message]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Severity: must", Severity.MUST),
        (" severity:   BLOCKER ", Severity.BLOCKER),
        ("Severity: nice (for now)", Severity.NICE),
        ("Severity: <blocker | must | nice>", None),
        ("Severity: urgent", None),
        ("Severity:", None),
    ],
)
def test_severity_is_the_first_word_of_the_label_line_case_insensitive(
    line: str, expected: Severity | None
) -> None:
    assert parse_item("a.md", f"# T\n{line}\n", LABELS).severity is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("# T\nEffort: low\n", Effort.LOW),
        ("# T\nEffort: high\n", Effort.HIGH),
        ("# T\nSeverity: must\n", None),
        ("# T\nEffort: <low | high>\n", None),
    ],
)
def test_effort_is_none_when_the_line_is_missing_or_unknown(
    text: str, expected: Effort | None
) -> None:
    assert parse_item("a.md", text, LABELS).effort is expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Date: 2026-11-09", date(2026, 11, 9)),
        ("Date: 2026-11-09 (filed late)", date(2026, 11, 9)),
        ("Date: soon", None),
        ("Date: YYYY-MM-DD", None),
    ],
)
def test_filed_date_is_the_iso_prefix_of_the_label_value_or_none(
    line: str, expected: date | None
) -> None:
    assert parse_item("a.md", f"# T\n{line}\n", LABELS).filed == expected


def test_custom_labels_from_the_config_are_honored() -> None:
    config = DebtFeederConfig(
        enabled=True, severity_label="Sev:", effort_label="Size:", date_label="Filed:"
    )

    item = parse_item("a.md", "# T\nSev: must\nSize: low\nFiled: 2026-01-02\n", config)

    assert (item.severity, item.effort, item.filed) == (Severity.MUST, Effort.LOW, date(2026, 1, 2))


def test_the_first_matching_line_wins() -> None:
    item = parse_item("a.md", "# T\nSeverity: nice\nSeverity: blocker\n", LABELS)

    assert item.severity is Severity.NICE


def test_label_value_ignores_text_that_only_contains_the_label() -> None:
    assert label_value("see Severity: must here\n", "Severity:") is None


def test_title_is_the_first_heading_else_the_file_stem() -> None:
    with_heading = parse_item(f"{BACKLOG}/a-b.md", "intro\n# The title\n## Context\n", LABELS)
    without_heading = parse_item(f"{BACKLOG}/a-b.md", "no heading\n", LABELS)

    assert (with_heading.title, without_heading.title) == ("The title", "a-b")


def test_ranking_by_severity_then_effort_then_oldest_date_then_path() -> None:
    items = [
        ranked("blocker-high", Severity.BLOCKER, Effort.HIGH),
        ranked("must-low", Severity.MUST, Effort.LOW),
        ranked("blocker-low", Severity.BLOCKER, Effort.LOW),
        ranked("nice-none", Severity.NICE, None),
        ranked("none-low", None, Effort.LOW),
    ]

    order = [i.title for i in sorted(items, key=lambda i: rank_key(i, DebtPreference.SEVERITY))]

    assert order == ["blocker-low", "blocker-high", "must-low", "nice-none", "none-low"]
    assert pick_item(items, DebtPreference.SEVERITY) == items[2]


def test_equal_ranks_pick_the_older_date_and_a_missing_date_sorts_after_any_date() -> None:
    older = ranked("b", Severity.MUST, Effort.LOW, date(2026, 1, 1))
    newer = ranked("a", Severity.MUST, Effort.LOW, date(2026, 2, 1))
    undated = ranked("0", Severity.MUST, Effort.LOW)

    picked = pick_item([undated, newer, older], DebtPreference.SEVERITY)

    assert picked == older
    assert pick_item([undated, newer], DebtPreference.SEVERITY) == newer


def test_a_full_tie_falls_back_to_path_order() -> None:
    first, second = ranked("a", None, None), ranked("b", None, None)

    assert pick_item([second, first], DebtPreference.SEVERITY) == first


def test_preferring_effort_puts_low_before_high_before_missing_then_severity() -> None:
    items = [
        ranked("must-high", Severity.MUST, Effort.HIGH),
        ranked("nice-low", Severity.NICE, Effort.LOW),
        ranked("blocker-none", Severity.BLOCKER, None),
        ranked("blocker-low", Severity.BLOCKER, Effort.LOW),
    ]

    order = [i.title for i in sorted(items, key=lambda i: rank_key(i, DebtPreference.EFFORT))]

    assert order == ["blocker-low", "nice-low", "must-high", "blocker-none"]


def test_no_items_pick_nothing() -> None:
    assert pick_item([], DebtPreference.SEVERITY) is None


def test_the_best_ranked_item_becomes_the_task_with_its_ranks_in_the_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_with(
        tmp_path,
        {
            f"{BACKLOG}/a-nice.md": item_text("Nice one", "nice"),
            f"{BACKLOG}/b-must.md": item_text("Must one", "must"),
            f"{BACKLOG}/c-none.md": item_text("Plain one"),
        },
    )
    caplog.set_level(logging.INFO)

    task = feed(rig)

    assert task is not None
    assert (task.source, task.title, task.slug) == (f"{BACKLOG}/b-must.md", "Must one", "b-must")
    created = records(caplog, "debt task created")[0]
    assert created.__dict__["reason"] == "severity must, effort none"
    assert "text" not in created.getMessage()


def test_the_task_is_read_at_the_fetched_sha_not_the_ref_name(tmp_path: Path) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": item_text()})
    rig.source_control.fetched_sha = "sha-fresh"

    feed(rig)

    assert [ref for _, ref, _ in rig.source_control.listed] == ["sha-fresh"]
    assert [ref for _, ref, _ in rig.source_control.read] == ["sha-fresh"]


@pytest.mark.parametrize("status", [Status.WAITING, Status.BLOCKED, Status.FAILED, Status.HELD])
def test_a_waiting_blocked_failed_or_held_task_does_not_stop_feeding(
    tmp_path: Path, status: Status
) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": item_text()})
    seed(rig, "T-0001", status)

    assert feed(rig) is not None


@pytest.mark.parametrize("status", [Status.QUEUED, Status.RUNNING])
def test_a_queued_or_running_task_stops_feeding(tmp_path: Path, status: Status) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": item_text()})
    seed(rig, "T-0001", status)

    assert feed(rig) is None
    assert rig.source_control.fetched == []


@pytest.mark.parametrize("status", [Status.DONE, Status.CANCELLED])
def test_a_path_any_finished_task_carries_is_never_fed_again(
    tmp_path: Path, status: Status
) -> None:
    rig = rig_with(
        tmp_path, {f"{BACKLOG}/a.md": item_text(severity="blocker"), f"{BACKLOG}/b.md": item_text()}
    )
    seed(rig, "T-0001", status, source=f"{BACKLOG}/a.md")

    task = feed(rig)

    assert task is not None
    assert task.source == f"{BACKLOG}/b.md"


@pytest.mark.parametrize(
    "failed_ids", [["T-0001"], ["T-0002", "T-0001"]], ids=["one-failed", "lowest-id-named"]
)
def test_a_failed_debt_task_stops_feeding_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, failed_ids: list[str]
) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/b.md": item_text()})
    for task_id, name in zip(failed_ids, ["a", "c"], strict=False):
        seed(rig, task_id, Status.FAILED, source=f"{BACKLOG}/{name}.md")

    assert feed(rig) is None
    assert rig.source_control.fetched == []
    skipped = records(caplog, "debt feed skipped")[0]
    assert skipped.__dict__["reason"] == "debt task T-0001 is failed"


def test_a_cancelled_debt_task_releases_the_brake(tmp_path: Path) -> None:
    rig = rig_with(
        tmp_path, {f"{BACKLOG}/a.md": item_text(severity="blocker"), f"{BACKLOG}/b.md": item_text()}
    )
    seed(rig, "T-0001", Status.CANCELLED, source=f"{BACKLOG}/a.md")

    task = feed(rig)

    assert task is not None
    assert task.source == f"{BACKLOG}/b.md"


@pytest.mark.parametrize("status", [Status.WAITING, Status.HELD])
def test_a_waiting_or_held_debt_task_does_not_stop_feeding(tmp_path: Path, status: Status) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/b.md": item_text()})
    seed(rig, "T-0001", status, source=f"{BACKLOG}/a.md")

    assert feed(rig) is not None


def seed_waiting(rig: Rig, count: int, stage: str = "discuss") -> None:
    for number in range(1, count + 1):
        task_id = f"T-{number:04d}"
        task = make_task(Status.WAITING, stage=stage, task_id=task_id, slug=f"wait-{number}")
        seed_task(rig.store, task)


def test_feeding_continues_with_five_tasks_waiting_at_the_first_gate(tmp_path: Path) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": item_text()})
    seed_waiting(rig, 5)

    assert feed(rig) is not None


def test_feeding_stops_with_more_than_five_tasks_waiting_at_the_first_gate(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": item_text()})
    seed_waiting(rig, 6)

    with caplog.at_level(logging.INFO):
        assert feed(rig) is None

    assert rig.source_control.fetched == []
    [record] = records(caplog, "debt feed skipped: first-stage gate backlog")
    assert (record.count, record.reason) == (6, "limit 5")  # type: ignore[attr-defined]


def test_tasks_waiting_past_the_first_stage_do_not_count_toward_the_limit(tmp_path: Path) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": item_text()})
    seed_waiting(rig, 6, stage="plan")

    assert feed(rig) is not None


def test_the_limit_is_configurable(tmp_path: Path) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": item_text()})
    rig.configure(debt_feeder=DebtFeederConfig(enabled=True, max_waiting_at_first_stage=1))
    seed_waiting(rig, 2)

    assert feed(rig) is None


def test_a_blocked_debt_task_keeps_feeding(tmp_path: Path) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/b.md": item_text()})
    seed(rig, "T-0001", Status.BLOCKED, source=f"{BACKLOG}/a.md")

    assert feed(rig) is not None


def test_with_every_item_taken_nothing_is_fed_and_the_empty_backlog_is_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": item_text()})
    seed(rig, "T-0001", Status.DONE, source=f"{BACKLOG}/a.md")
    caplog.set_level(logging.INFO)

    assert feed(rig) is None
    assert len(records(caplog, "debt backlog empty")) == 1


def test_unreadable_task_directories_stop_feeding_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": item_text()})
    broken = rig.store.tasks_dir / "T-0007-broken"
    broken.mkdir()
    (broken / "task.yaml").write_text("not: [valid", encoding="utf-8")
    assert rig.store.load_tasks().errors

    assert feed(rig) is None
    skipped = records(caplog, "debt feed skipped")[0]
    assert skipped.__dict__["reason"] == "unreadable tasks"
    assert rig.source_control.fetched == []


def test_an_unset_checkout_feeds_nothing_and_says_why(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": item_text()})
    rig.configure(target=TargetConfig(repo_url="git@github.com:o/r.git"))

    assert feed(rig) is None
    assert len(records(caplog, "debt feed skipped")) == 1


@pytest.mark.parametrize("step", ["fetch", "list"])
def test_a_fetch_or_list_failure_feeds_nothing_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, step: str
) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": item_text()})
    rig.source_control = FailsAt(step, files_at_ref=rig.source_control.files_at_ref)

    assert feed(rig) is None
    assert len(records(caplog, "debt feed skipped")) == 1
    assert rig.store.load_tasks().tasks == []


class FailsAt(FakeSourceControl):
    def __init__(self, step: str, files_at_ref: dict[str, str]) -> None:
        super().__init__(files_at_ref=files_at_ref)
        self.step = step

    def fetch_base(self, worktree: Path, base_ref: str) -> str:
        if self.step == "fetch":
            error = SourceControlError("git fetch", "network")
            raise error
        return super().fetch_base(worktree, base_ref)

    def list_files_at_ref(self, checkout: Path, ref: str, glob: str) -> list[str]:
        if self.step == "list":
            error = SourceControlError("git ls-tree", "bad ref")
            raise error
        return super().list_files_at_ref(checkout, ref, glob)


class UnreadableAt(FakeSourceControl):
    def __init__(self, path: str, files_at_ref: dict[str, str]) -> None:
        super().__init__(files_at_ref=files_at_ref)
        self.unreadable = path

    def read_file_at_ref(self, checkout: Path, ref: str, path: str) -> str:
        if path == self.unreadable:
            raise missing_path_error()
        return super().read_file_at_ref(checkout, ref, path)


def test_one_unreadable_item_is_skipped_with_a_warning_and_the_next_is_fed(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    files = {
        f"{BACKLOG}/a.md": item_text(severity="blocker"),
        f"{BACKLOG}/b.md": item_text("Second", "nice"),
    }
    rig = rig_with(tmp_path, files)
    rig.source_control = UnreadableAt(f"{BACKLOG}/a.md", files)

    task = feed(rig)

    assert task is not None
    assert task.source == f"{BACKLOG}/b.md"
    assert records(caplog, "debt item skipped")[0].__dict__["source"] == f"{BACKLOG}/a.md"


def test_an_item_over_the_size_cap_is_skipped_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_with(
        tmp_path,
        {
            f"{BACKLOG}/a.md": item_text(severity="blocker") + "x" * MAX_ITEM_CHARS,
            f"{BACKLOG}/b.md": item_text("Small"),
        },
    )

    task = feed(rig)

    assert task is not None
    assert task.source == f"{BACKLOG}/b.md"
    assert len(records(caplog, "debt item skipped")) == 1


def test_an_oversized_item_is_warned_about_once_across_ticks(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": item_text() + "x" * MAX_ITEM_CHARS})
    caplog.set_level(logging.WARNING)

    assert feed(rig) is None
    assert feed(rig) is None

    skipped = records(caplog, "debt item skipped")
    assert len(skipped) == 1
    assert skipped[0].levelno == logging.WARNING
    recorded = (rig.store.tasks_dir / "debt_skipped.txt").read_text(encoding="utf-8")
    assert recorded == f"{BACKLOG}/a.md\n"


def test_an_item_exactly_at_the_size_cap_is_fed(tmp_path: Path) -> None:
    text = "# Big\n" + "x" * (MAX_ITEM_CHARS - len("# Big\n"))
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": text})

    assert feed(rig) is not None


def test_an_invalid_pipeline_feeds_nothing_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": item_text()})
    rig.configure(stage_caps={"no_such_stage": 1})

    assert feed(rig) is None
    assert len(records(caplog, "debt feed skipped")) == 1
    assert rig.store.load_tasks().tasks == []


def test_a_non_utf8_item_arrives_as_replacement_characters_and_is_fed(tmp_path: Path) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": "# Caf� debt\nSeverity: must\n"})

    task = feed(rig)

    assert task is not None
    assert task.title == "Caf� debt"


def test_feeding_twice_never_makes_a_second_task_for_the_same_path(tmp_path: Path) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": item_text()})

    first = feed(rig)
    second = feed(rig)

    assert first is not None
    assert second is None
    assert [t.id for t in rig.store.load_tasks().tasks] == ["T-0001"]


def test_the_brief_holds_the_title_the_path_the_sha_and_the_full_text(tmp_path: Path) -> None:
    text = item_text("Retry cap", "must")
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": text})
    rig.source_control.fetched_sha = "abc123"

    task = feed(rig)

    assert task is not None
    brief = rig.store.read_brief(task.id)
    assert brief.startswith("# Retry cap\n")
    assert f"{BACKLOG}/a.md" in brief
    assert "abc123" in brief
    assert text in brief


def test_the_created_task_starts_at_the_first_stage_with_a_fed_journal_entry(
    tmp_path: Path,
) -> None:
    rig = rig_with(tmp_path, {f"{BACKLOG}/a.md": item_text()})

    task = feed(rig)

    assert task is not None
    assert (task.kind, task.status, task.priority) == (TaskKind.DEBT, Status.QUEUED, 2)
    assert [e.reason for e in rig.store.read_journal(task.id)] == ["fed from backlog"]


class ExplodingFeeder(DebtFeeder):
    def __init__(self, rig: Rig, error: BaseException) -> None:
        super().__init__(rig.store, rig.source_control, rig.clock)
        self.error = error

    def feed(self, loaded: LoadedTasks, config: FactoryConfig) -> Task | None:
        del loaded, config
        raise self.error


def tick_with(rig: Rig, error: BaseException) -> Tick:
    tick = rig.make_tick()
    tick.feeder = ExplodingFeeder(rig, error)
    return tick


def test_a_feeder_crash_is_logged_with_a_traceback_and_dispatch_still_runs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = rig_for(tmp_path)
    rig.seed("discuss", has_thread=False)

    report = tick_with(rig, RuntimeError("boom")).run()

    failed = records(caplog, "debt feed failed")[0]
    assert failed.exc_info is not None
    assert [d.task_id for d in report.decisions] == ["T-0001"]
    assert report.decisions[0].stage is not None


def test_an_assertion_error_from_the_feeder_is_not_swallowed(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)

    with pytest.raises(AssertionError):
        tick_with(rig, AssertionError("invariant")).run()


def test_a_feature_task_added_after_a_debt_task_is_dispatched_ahead_of_it(tmp_path: Path) -> None:
    rig = rig_for(tmp_path)
    rig.configure(max_running=1)
    seed(rig, "T-0001", Status.QUEUED, source=f"{BACKLOG}/a.md")
    seed(rig, "T-0002", Status.QUEUED)

    report = rig.tick()

    decided = {d.task_id: d for d in report.decisions}
    assert decided["T-0002"].stage is not None
    assert decided["T-0001"].stage is None
    assert decided["T-0001"].reason is not DecisionReason.HELD
