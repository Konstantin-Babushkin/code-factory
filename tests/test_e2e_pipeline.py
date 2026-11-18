import json
import os
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from factories import SHAPED_GATE_NOTE, init_store, run_cli, snapshot_store, without_last_tick
from fakes import (
    FakeAgentIDE,
    FakeCodeHost,
    FakeSourceControl,
    FakeUsageSource,
    claude_composite,
)
from test_lifecycle_command import criterion_four_override

from code_factory import lifecycle
from code_factory.models import (
    AgentChoice,
    FieldSpec,
    FieldType,
    GateMode,
    ModelPrice,
    ProducesSpec,
    PrState,
    StageKind,
    StageSpec,
    T3Config,
    Task,
    TokenUsage,
    VerifierConfig,
)
from code_factory.stages.command import EXIT_FILE, LOG_FILE
from code_factory.status import Status
from code_factory.task_store import TaskStore, dump_yaml, write_text_atomic
from code_factory.tick import Collaborators

TASK_ID = "T-0001"
CHECKOUT = Path("/factory/repos/r")
IMPLEMENTER = T3Config(provider="claudeAgent", model="claude-opus-5-5")
VERIFIER = VerifierConfig(provider="claudeAgent", model="claude-sonnet-5-5")
PRICE = ModelPrice(input=3.0, output=15.0, cache_write=3.75, cache_read=0.3)
PRICES = {IMPLEMENTER.model: PRICE, VERIFIER.model: PRICE}
DEFAULT_BRIEF = "# Retry cap\n\nMake the retry cap configurable.\n"
COMMAND_WAIT_SECONDS = 10.0
MAX_INTERNAL_TICKS = 5

SPEC_REPORT: dict[str, object] = {
    "outcome": "ok",
    "goal": "retry cap lives in factory.yaml",
    "non_goals": [],
    "acceptance_checks": ["cap read from config"],
    "open_questions": [],
    "ambiguity": 0.1,
    "e2e_waiver": "no behavior change",
    "spec_file": "spec.md",
    "gate_note": SHAPED_GATE_NOTE,
}
DECLARED_E2E_TEST = "tests/e2e/test_cap.py"
DECLARED_SPEC_REPORT: dict[str, object] = {
    **{name: value for name, value in SPEC_REPORT.items() if name != "e2e_waiver"},
    "e2e_tests": [DECLARED_E2E_TEST],
}
E2E_RUN_RECORD = "e2e-runs.txt"
E2E_SUITE_COMMAND = f'test -n "$CF_E2E_PORT" && echo ran >> {E2E_RUN_RECORD}'
PLAN_REPORT: dict[str, object] = {
    "outcome": "ok",
    "summary": "read the cap from config",
    "steps": ["edit config loader"],
    "plan_file": "plan.md",
    "gate_note": SHAPED_GATE_NOTE,
}
IMPLEMENT_REPORT: dict[str, object] = {
    "outcome": "ok",
    "summary": "cap is configurable",
    "files_touched": ["config.py"],
}
VERDICT_REPORT: dict[str, object] = {
    "outcome": "ok",
    "goal_met": True,
    "checks_run": ["cap read from config"],
    "issues": [],
}
ACCEPTANCE_CASE = (
    "1. cap read from config | ran: uv run pytest -q | expected: exit 0 | observed: 3 passed | pass"
)
ACCEPTANCE_REPORT: dict[str, object] = {
    "outcome": "ok",
    "cases": [ACCEPTANCE_CASE],
    "all_passed": True,
}


@dataclass(frozen=True)
class Effects:
    files: dict[str, bytes]
    sent: int
    started: int
    pull_requests: int
    pushes: int
    rebases: int
    cleanups: int


@dataclass
class Scene:
    capsys: pytest.CaptureFixture[str]
    monkeypatch: pytest.MonkeyPatch
    store: TaskStore
    ide: FakeAgentIDE
    host: FakeCodeHost
    source_control: FakeSourceControl
    usage: FakeUsageSource
    collaborators: Collaborators
    replays_checked: int = 0
    usage_messages: int = 0

    def cli(self, *argv: str) -> str:
        code, out, err = run_cli(
            self.capsys,
            "--tasks-dir",
            str(self.store.tasks_dir),
            *argv,
            ide=self.ide,
            collaborators=self.collaborators,
        )
        assert code == 0, f"code-factory {' '.join(argv)} exited {code}: {err}"
        return out

    def task(self) -> Task:
        return self.store.load_task(TASK_ID)

    def effects(self) -> Effects:
        return Effects(
            files=without_last_tick(snapshot_store(self.store.tasks_dir)),
            sent=len(self.ide.sent),
            started=len(self.ide.started),
            pull_requests=len(self.host.created),
            pushes=len(self.source_control.pushed),
            rebases=len(self.source_control.rebased),
            cleanups=len(self.source_control.cleaned),
        )

    def tick(self) -> None:
        self.cli("tick")
        for _ in range(MAX_INTERNAL_TICKS):
            kind = self.in_flight_kind()
            if kind is None or kind is StageKind.AGENT:
                break
            self.settle_internal_stage(kind)
        else:
            pytest.fail("a runner-owned stage did not settle")
        self.assert_replay_changes_nothing()

    def settle_internal_stage(self, kind: StageKind) -> None:
        if kind is StageKind.COMMAND:
            self.wait_for_command_exit()
            self.cli("tick")
            return
        before = self.effects()
        self.cli("tick")
        after = self.effects()
        assert replace(after, files={}) == replace(before, files={}), "polling re-ran the stage"

    def assert_replay_changes_nothing(self) -> None:
        settled = self.effects()
        self.cli("tick")
        replayed = self.effects()
        changed = sorted(
            name
            for name in settled.files.keys() | replayed.files.keys()
            if settled.files.get(name) != replayed.files.get(name)
        )
        assert replayed == settled, f"a repeated tick changed the world: {changed}"
        self.replays_checked += 1

    def in_flight_kind(self) -> StageKind | None:
        task = self.task()
        if not lifecycle.has_run_in_flight(task) or task.stage is None:
            return None
        pipeline = self.store.load_pinned(task.id).pipeline
        return lifecycle.stage_spec(pipeline, task.stage).kind

    def wait_for_command_exit(self) -> None:
        task = self.task()
        assert task.run is not None
        exit_file = self.store.run_dir_path(task.id, task.run.run_dir) / EXIT_FILE
        deadline = time.monotonic() + COMMAND_WAIT_SECONDS
        while not exit_file.is_file():
            if time.monotonic() > deadline:
                pytest.fail(f"command of {task.run.run_dir} did not finish")
            time.sleep(0.01)

    def add_usage(self, worktree: Path, model: str) -> None:
        self.usage_messages += 1
        turn = TokenUsage(
            message_id=f"message-{self.usage_messages}",
            model=model,
            at=datetime.now(UTC),
            input_tokens=10_000,
            output_tokens=2_000,
            cache_write_tokens=0,
            cache_read_tokens=0,
        )
        self.usage.by_cwd.setdefault(worktree, []).append(turn)


def drive(scene: Scene, *, until: Callable[[Task], bool], max_ticks: int = 20) -> Task:
    for _ in range(max_ticks):
        task = scene.task()
        if until(task):
            return task
        scene.tick()
    task = scene.task()
    if until(task):
        return task
    pytest.fail(f"not reached in {max_ticks} ticks; task is {task.stage} {task.status}")


def agent_turn(scene: Scene, report: Mapping[str, object], *, files: Sequence[str] = ()) -> None:
    task = scene.task()
    run, stage = task.run, task.stage
    assert run is not None
    assert stage is not None
    session = run.session
    thread_id = session.thread_id if session else task.thread_id
    worktree = session.worktree if session else task.worktree
    assert thread_id is not None
    assert worktree is not None
    worktree.mkdir(parents=True, exist_ok=True)
    for name in files:
        (worktree / name).write_text(f"# {name}\n", encoding="utf-8")
    report_file = worktree / f"report-{stage}.json"
    report_file.write_text(json.dumps(report), encoding="utf-8")
    scene.monkeypatch.chdir(worktree)
    scene.cli("report", task.id, stage, "--file", str(report_file))
    pipeline = scene.store.load_pinned(task.id).pipeline
    is_verifier = lifecycle.stage_spec(pipeline, stage).verifier
    scene.add_usage(worktree, VERIFIER.model if is_verifier else IMPLEMENTER.model)
    scene.ide.finish(thread_id)


def is_at(stage: str, status: Status) -> Callable[[Task], bool]:
    return lambda task: task.stage == stage and task.status is status


def make_scene(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    *,
    verify_command: str = "true",
    e2e_command: str | None = None,
    extra_environ: Mapping[str, str] | None = None,
    lifecycle_override: list[StageSpec] | None = None,
    templates: Mapping[str, str] | None = None,
) -> Scene:
    store = init_store(tmp_path / "tasks")
    config = store.load_config()
    config = config.model_copy(
        update={
            "target": config.target.model_copy(
                update={"verify_command": verify_command, "e2e_command": e2e_command}
            ),
            "t3": IMPLEMENTER,
            "verifier": VERIFIER,
            "prices": PRICES,
            "lifecycle": lifecycle_override,
        }
    )
    write_text_atomic(store.config_path, dump_yaml(config))
    for name, text in (templates or {}).items():
        store.templates_dir.mkdir(parents=True, exist_ok=True)
        write_text_atomic(store.templates_dir / name, text)
    ide = FakeAgentIDE(worktree_root=tmp_path / "worktrees", clock=lambda: datetime.now(UTC))
    host, source_control, usage = FakeCodeHost(), FakeSourceControl(), FakeUsageSource()
    environ = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), **(extra_environ or {})}
    collaborators = Collaborators(
        ide=ide,
        code_host_for=lambda _checkout: host,
        source_control=source_control,
        environ=environ,
        usage=claude_composite(usage),
        gsd_version=lambda: None,
    )
    return Scene(capsys, monkeypatch, store, ide, host, source_control, usage, collaborators)


def add_task(scene: Scene, tmp_path: Path, brief: str = DEFAULT_BRIEF) -> None:
    brief_file = tmp_path / "brief.md"
    brief_file.write_text(brief, encoding="utf-8")
    scene.cli("add", "Make retry cap configurable", "--brief", str(brief_file))


def run_to_review_gate(
    scene: Scene,
    tmp_path: Path,
    *,
    brief: str = DEFAULT_BRIEF,
    implement_summary: str | None = None,
    spec_report: Mapping[str, object] = SPEC_REPORT,
    changed_files: Sequence[str] = (),
) -> Task:
    add_task(scene, tmp_path, brief)
    drive(scene, until=is_at("discuss", Status.RUNNING))
    agent_turn(scene, spec_report, files=["spec.md"])
    drive(scene, until=is_at("discuss", Status.WAITING))
    scene.cli("approve", TASK_ID)
    drive(scene, until=is_at("plan", Status.RUNNING))
    agent_turn(scene, PLAN_REPORT, files=["plan.md"])
    drive(scene, until=is_at("plan", Status.WAITING))
    scene.cli("approve", TASK_ID)
    drive(scene, until=is_at("implement", Status.RUNNING))
    scene.source_control.changed[scene.task().worktree or Path()] = list(changed_files)
    summary = implement_summary or str(IMPLEMENT_REPORT["summary"])
    agent_turn(scene, {**IMPLEMENT_REPORT, "summary": summary})
    drive(scene, until=is_at("ai_review", Status.RUNNING))
    agent_turn(scene, VERDICT_REPORT)
    drive(scene, until=is_at("acceptance_run", Status.RUNNING))
    agent_turn(scene, ACCEPTANCE_REPORT)
    return drive(scene, until=is_at("human_review", Status.WAITING))


def test_a_task_travels_the_default_pipeline_to_a_draft_pr_at_the_review_gate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = make_scene(tmp_path, capsys, monkeypatch)

    task = run_to_review_gate(scene, tmp_path)

    assert task.pr_url is not None
    [draft] = scene.host.created
    assert draft.head == task.branch
    assert draft.body == (scene.store.tasks_dir / next_task_dir(scene) / "review.md").read_text(
        encoding="utf-8"
    )
    assert dispatched_stages(scene) == [
        "discuss",
        "plan",
        "implement",
        "rebase",
        "run_checks",
        "run_e2e",
        "ai_review",
        "acceptance_run",
        "human_review",
    ]
    assert scene.source_control.pushed == [(task.worktree, task.branch)]


def test_a_waived_task_passes_run_e2e_without_a_suite_and_the_pr_shows_the_waiver(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = make_scene(tmp_path, capsys, monkeypatch)

    task = run_to_review_gate(scene, tmp_path)

    assert task.worktree is not None
    assert not (task.worktree / E2E_RUN_RECORD).exists()
    [draft] = scene.host.created
    assert "**e2e_log**\n- exit 0 \u2014 waived: no behavior change" in draft.body
    verifier_thread = next(t for t in scene.ide.started if "Stage: ai_review" in t.message)
    assert "waived: no behavior change" in verifier_thread.message


def test_declared_tests_run_the_configured_suite_once_with_a_free_port(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = make_scene(tmp_path, capsys, monkeypatch, e2e_command=E2E_SUITE_COMMAND)

    task = run_to_review_gate(
        scene, tmp_path, spec_report=DECLARED_SPEC_REPORT, changed_files=[DECLARED_E2E_TEST]
    )

    assert task.worktree is not None
    assert (task.worktree / E2E_RUN_RECORD).read_text(encoding="utf-8") == "ran\n"
    assert dispatched_stages(scene).count("run_e2e") == 1
    [draft] = scene.host.created
    assert "**e2e_log**\n- exit 0" in draft.body
    assert "waived" not in draft.body


def test_acceptance_run_reproduces_the_checks_in_a_third_thread_and_the_pr_carries_the_cases(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = make_scene(tmp_path, capsys, monkeypatch)

    task = run_to_review_gate(scene, tmp_path)

    [_, verifier_thread, acceptance_thread] = scene.ide.started
    assert verifier_thread.spec.agent == AgentChoice(VERIFIER.provider, VERIFIER.model)
    assert "Stage: acceptance_run" in acceptance_thread.message
    assert acceptance_thread.spec.agent == AgentChoice(IMPLEMENTER.provider, IMPLEMENTER.model)
    assert acceptance_thread.spec.worktree_base == task.branch
    assert task.branch is not None
    assert acceptance_thread.spec.branch.startswith(f"{task.branch}-")
    assert acceptance_thread.spec.branch.endswith("-acceptance_run")
    assert all("Stage: acceptance_run" not in sent.message for sent in scene.ide.sent)
    cleaned_branches = [branch for _, _, branch in scene.source_control.cleaned]
    assert acceptance_thread.spec.branch in cleaned_branches
    [draft] = scene.host.created
    assert "✅ Checks passed" in draft.body
    assert "cap read from config" in draft.body
    assert "observed: 3 passed" in draft.body


def test_a_failed_acceptance_case_sends_the_task_back_to_implement_with_the_case_as_feedback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = make_scene(tmp_path, capsys, monkeypatch)
    add_task(scene, tmp_path)
    drive(scene, until=is_at("discuss", Status.RUNNING))
    agent_turn(scene, SPEC_REPORT, files=["spec.md"])
    drive(scene, until=is_at("discuss", Status.WAITING))
    scene.cli("approve", TASK_ID)
    drive(scene, until=is_at("plan", Status.RUNNING))
    agent_turn(scene, PLAN_REPORT, files=["plan.md"])
    drive(scene, until=is_at("plan", Status.WAITING))
    scene.cli("approve", TASK_ID)
    drive(scene, until=is_at("implement", Status.RUNNING))
    agent_turn(scene, IMPLEMENT_REPORT)
    drive(scene, until=is_at("ai_review", Status.RUNNING))
    agent_turn(scene, VERDICT_REPORT)
    drive(scene, until=is_at("acceptance_run", Status.RUNNING))
    failing_case = "1. cap | ran: uv run pytest -q | expected: exit 0 | observed: 1 failed | fail"
    agent_turn(scene, {"outcome": "fail", "cases": [failing_case], "all_passed": False})

    scene.tick()

    queued = scene.task()
    assert (queued.stage, queued.status) == ("implement", Status.QUEUED)
    feedback = " ".join(scene.store.read_feedback(TASK_ID, "implement").split())
    assert " ".join(failing_case.split()) in feedback


def next_task_dir(scene: Scene) -> str:
    return next(scene.store.tasks_dir.glob(f"{TASK_ID}-*")).name


def dispatched_stages(scene: Scene) -> list[str]:
    journal = scene.store.read_journal(TASK_ID)
    return [entry.to_stage or "" for entry in journal if entry.reason == "dispatch"]


def test_stage_messages_carry_the_approved_artifacts_and_the_runner_proof(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = make_scene(tmp_path, capsys, monkeypatch)

    run_to_review_gate(scene, tmp_path)

    implement_message = next(
        sent.message for sent in scene.ide.sent if "Stage: implement" in sent.message
    )
    assert "goal: retry cap lives in factory.yaml" in implement_message
    assert "- cap read from config" in implement_message
    assert "- edit config loader" in implement_message
    verifier_thread = next(t for t in scene.ide.started if "Stage: ai_review" in t.message)
    assert "exit_code: 0" in verifier_thread.message
    review = (scene.store.tasks_dir / next_task_dir(scene) / "review.md").read_text(
        encoding="utf-8"
    )
    assert "- exit 0" in review


def test_reject_reruns_implement_with_the_notes_and_a_merged_pr_ends_the_task(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = make_scene(tmp_path, capsys, monkeypatch)
    at_review = run_to_review_gate(scene, tmp_path)
    assert at_review.pr_url is not None

    scene.cli("reject", TASK_ID, "--notes", "FIX-THE-NAMING")
    drive(scene, until=is_at("implement", Status.RUNNING))

    feedback = scene.ide.sent[-1].message.split("## Feedback from the previous run")[1]
    assert "FIX-THE-NAMING" in feedback.split("## What to do")[0]

    agent_turn(scene, IMPLEMENT_REPORT)
    drive(scene, until=is_at("ai_review", Status.RUNNING))
    agent_turn(scene, VERDICT_REPORT)
    drive(scene, until=is_at("acceptance_run", Status.RUNNING))
    agent_turn(scene, ACCEPTANCE_REPORT)
    again = drive(scene, until=is_at("human_review", Status.WAITING))
    assert again.pr_url == at_review.pr_url

    scene.host.states[at_review.pr_url] = deque([PrState.MERGED])
    scene.tick()

    done = scene.task()
    assert done.status is Status.DONE
    assert scene.source_control.cleaned[-1] == (CHECKOUT, at_review.worktree, at_review.branch)


def auto_gate_pipeline() -> list[StageSpec]:
    return [
        StageSpec(
            name="spec",
            kind=StageKind.AGENT,
            prompt="discuss.md",
            consumes=["brief"],
            produces=ProducesSpec(
                name="spec",
                fields={
                    "goal": FieldSpec(type=FieldType.STR),
                    "ambiguity": FieldSpec(type=FieldType.FLOAT, minimum=0, maximum=1),
                },
            ),
            gate=GateMode.AUTO,
            gate_field="ambiguity",
        ),
        StageSpec(
            name="build",
            kind=StageKind.AGENT,
            prompt="build.md",
            consumes=["spec"],
            produces=ProducesSpec(
                name="build_result", fields={"summary": FieldSpec(type=FieldType.STR)}
            ),
            gate=GateMode.NONE,
        ),
        StageSpec(
            name="publish",
            kind=StageKind.PUBLISH_PR,
            consumes=["spec"],
            gate=GateMode.HUMAN,
        ),
    ]


OVERRIDE_TEMPLATES = {
    "build.md": "Build task $task\n\n$spec\n\n$feedback\n\n$produces_schema\n",
    "pr_body.md": "# $task\n\n$spec\n\nCost $cost over $attempts runs.\n",
}


def override_scene(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    *,
    stages: list[StageSpec] | None = None,
    templates: Mapping[str, str] = OVERRIDE_TEMPLATES,
    first_stage: str = "spec",
) -> Scene:
    scene = make_scene(
        tmp_path,
        capsys,
        monkeypatch,
        lifecycle_override=stages or auto_gate_pipeline(),
        templates=templates,
    )
    add_task(scene, tmp_path)
    drive(scene, until=is_at(first_stage, Status.RUNNING))
    return scene


def test_an_auto_gate_advances_on_low_ambiguity_and_a_gate_none_stage_needs_no_operator(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = override_scene(tmp_path, capsys, monkeypatch)

    agent_turn(scene, {"outcome": "ok", "goal": "g", "ambiguity": 0.1})
    drive(scene, until=is_at("build", Status.RUNNING))
    agent_turn(scene, {"outcome": "ok", "summary": "built"})
    task = drive(scene, until=is_at("publish", Status.WAITING))

    assert task.pr_url is not None
    approvals = [e for e in scene.store.read_journal(TASK_ID) if e.reason == "operator approve"]
    assert approvals == []


def test_an_auto_gate_waits_for_the_operator_on_high_ambiguity(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = override_scene(tmp_path, capsys, monkeypatch)

    agent_turn(scene, {"outcome": "ok", "goal": "g", "ambiguity": 0.5})
    drive(scene, until=is_at("spec", Status.WAITING))

    sent_before = len(scene.ide.sent)
    scene.tick()
    assert (scene.task().stage, len(scene.ide.sent)) == ("spec", sent_before)


def test_every_tick_of_the_scripted_run_is_replay_safe_and_journaled_once(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    scene = make_scene(tmp_path, capsys, monkeypatch)

    run_to_review_gate(scene, tmp_path)

    assert scene.replays_checked >= 7
    journal = scene.store.read_journal(TASK_ID)
    tick_lines = [
        (record.__dict__["reason"], record.__dict__["run_id"])
        for record in caplog.records
        if record.name == "code_factory.tick" and record.getMessage() == "task transition"
    ]
    runner_entries = [(e.reason, e.run_id) for e in journal if e.run_id is not None]
    assert sorted(runner_entries) == sorted(tick_lines)
    dispatched = [e.run_id for e in journal if e.reason == "dispatch"]
    assert len(dispatched) == len(set(dispatched))
    assert all(run_id is not None and ":" in run_id for run_id in dispatched)


def test_criterion_four_override_runs_its_command_stage_and_waits_at_human_review(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = override_scene(
        tmp_path,
        capsys,
        monkeypatch,
        stages=criterion_four_override("true"),
        first_stage="discuss",
    )
    agent_turn(scene, SPEC_REPORT, files=["spec.md"])
    drive(scene, until=is_at("discuss", Status.WAITING))
    scene.cli("approve", TASK_ID)
    drive(scene, until=is_at("plan", Status.RUNNING))
    agent_turn(scene, PLAN_REPORT, files=["plan.md"])
    drive(scene, until=is_at("plan", Status.WAITING))
    scene.cli("approve", TASK_ID)
    drive(scene, until=is_at("implement", Status.RUNNING))
    agent_turn(scene, IMPLEMENT_REPORT)
    drive(scene, until=is_at("ai_review", Status.RUNNING))
    agent_turn(scene, VERDICT_REPORT)

    task = drive(scene, until=is_at("human_review", Status.WAITING))

    assert dispatched_stages(scene) == [
        "discuss",
        "plan",
        "implement",
        "rebase",
        "run_checks",
        "import_contracts",
        "run_e2e",
        "ai_review",
        "human_review",
    ]
    [contracts_run] = (scene.store.tasks_dir / next_task_dir(scene) / "runs").glob(
        "*-import_contracts"
    )
    assert (contracts_run / LOG_FILE).is_file()
    assert task.pr_url is not None
    [draft] = scene.host.created
    assert "acceptance_report" not in draft.body
