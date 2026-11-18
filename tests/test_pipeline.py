from importlib import resources
from pathlib import Path

import pytest
import yaml
from factories import make_config

from code_factory.models import (
    FactoryConfig,
    FieldSpec,
    FieldType,
    GateMode,
    ManagerConfig,
    Pipeline,
    ProducesSpec,
    PrRole,
    StageKind,
    StageSpec,
    TargetConfig,
)
from code_factory.pipeline import (
    PipelineError,
    build_pipeline,
    check_pipeline,
    default_pipeline,
    default_stages,
    parse_pinned,
    read_prompt,
    resolve_pipeline,
    unknown_config_stage_keys,
)
from code_factory.task_store import TaskStore, dump_yaml

AGENT_STAGES = {"discuss", "plan", "implement", "ai_review", "acceptance_run"}
DEFAULT_ORDER = [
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


def config_with(lifecycle: list[StageSpec]) -> FactoryConfig:
    return FactoryConfig(
        target=TargetConfig(repo_url="git@github.com:o/r.git"), lifecycle=lifecycle
    )


def test_default_pipeline_has_nine_stages_and_six_templates() -> None:
    pipeline = default_pipeline()

    assert len(pipeline.stages) == 9
    assert set(pipeline.prompts) == AGENT_STAGES | {"human_review"}


def test_default_pipeline_marks_the_fields_the_pr_body_shows() -> None:
    roles = {
        (stage.produces.name, field): spec.pr
        for stage in default_pipeline().stages
        if stage.produces is not None
        for field, spec in stage.produces.fields.items()
        if spec.pr is not None
    }

    assert roles[("spec", "reviewer_summary")] is PrRole.SUMMARY
    for artifact, field in (
        ("implementation", "review_notes"),
        ("verdict", "issues"),
        ("acceptance_report", "review_notes"),
    ):
        assert roles[(artifact, field)] is PrRole.NOTE
    assert roles[("spec", "spec_file")] is PrRole.HIDDEN


def test_default_pipeline_order_runs_rebase_before_verification() -> None:
    pipeline = default_pipeline()
    review = pipeline.stages[-1]

    assert [stage.name for stage in pipeline.stages] == DEFAULT_ORDER
    assert review.consumes == [
        "spec",
        "implementation",
        "verify_log",
        "e2e_log",
        "verdict",
        "acceptance_report",
    ]


def test_shipped_files_are_package_resources() -> None:
    package = resources.files("code_factory")

    assert (package / "default_pipeline.yaml").is_file()
    for prompt in (
        "discuss",
        "plan",
        "implement",
        "ai_review",
        "acceptance_run",
        "pr_body",
        "manager_floor",
        "manager_decide",
        "soul_starter",
        "desk",
    ):
        assert (package / "prompts" / f"{prompt}.md").is_file()


def test_read_prompt_prefers_templates_dir_over_shipped_file(tmp_path: Path) -> None:
    (tmp_path / "discuss.md").write_text("custom discuss", encoding="utf-8")

    assert read_prompt("discuss.md", (tmp_path,)) == "custom discuss"
    assert read_prompt("discuss.md", ()) != "custom discuss"
    assert read_prompt("nope.md", (tmp_path,)) is None


def test_duplicate_stage_names_name_the_stage() -> None:
    problems = check_pipeline(pipeline_of(agent("build"), agent("build")))

    assert [problem.stage for problem in problems] == ["build"]


def test_resolve_pipeline_raises_on_duplicate_stage_names() -> None:
    stage = StageSpec(name="build", kind=StageKind.AGENT, prompt="discuss.md")

    with pytest.raises(PipelineError, match="stage build"):
        resolve_pipeline(config_with([stage, stage]), ())


def test_read_prompt_takes_the_first_directory_that_has_the_file(tmp_path: Path) -> None:
    store, user = tmp_path / "store", tmp_path / "user"
    store.mkdir()
    user.mkdir()
    (user / "gate.md").write_text("user gate", encoding="utf-8")
    (user / "plan.md").write_text("user plan", encoding="utf-8")
    (store / "plan.md").write_text("store plan", encoding="utf-8")

    assert read_prompt("plan.md", (store, user)) == "store plan"
    assert read_prompt("gate.md", (store, user)) == "user gate"
    assert read_prompt("discuss.md", (store, user)) == read_prompt("discuss.md", ())


def test_store_template_dirs_put_the_store_before_customizations(tmp_path: Path) -> None:
    custom = tmp_path / "custom"

    assert TaskStore(tmp_path).template_dirs == (tmp_path / "templates",)
    assert TaskStore(tmp_path, custom).template_dirs == (
        tmp_path / "templates",
        custom / "templates",
    )


def test_resolve_pipeline_reports_every_missing_prompt() -> None:
    stages = [
        StageSpec(name="think", kind=StageKind.AGENT, prompt="nope.md"),
        StageSpec(name="act", kind=StageKind.AGENT, prompt="gone.md"),
    ]

    with pytest.raises(PipelineError) as raised:
        resolve_pipeline(config_with(stages), ())

    assert [problem.stage for problem in raised.value.problems] == ["think", "act"]


def test_parse_pinned_round_trips_the_default_pipeline() -> None:
    pipeline = default_pipeline()

    assert parse_pinned(yaml.safe_load(dump_yaml(pipeline))) == pipeline


def test_parse_pinned_rejects_agent_stage_without_prompt_text() -> None:
    raw = {"stages": [{"name": "think", "kind": "agent", "prompt": "think.md"}], "prompts": {}}

    with pytest.raises(PipelineError, match="stage think"):
        parse_pinned(raw)


def test_parse_pinned_names_the_stage_of_a_shape_error() -> None:
    raw = {"stages": [{"name": "ship", "kind": "deploy"}]}

    with pytest.raises(PipelineError, match="stage ship"):
        parse_pinned(raw)


def agent(
    name: str,
    *,
    produces: ProducesSpec | None = None,
    consumes: list[str] | None = None,
    gate: GateMode = GateMode.NONE,
    gate_field: str | None = None,
) -> StageSpec:
    return StageSpec(
        name=name,
        kind=StageKind.AGENT,
        prompt=f"{name}.md",
        consumes=consumes or [],
        produces=produces,
        gate=gate,
        gate_field=gate_field,
    )


def idea_of(field_type: FieldType) -> ProducesSpec:
    return ProducesSpec(name="idea", fields={"score": FieldSpec(type=field_type)})


def pipeline_of(*stages: StageSpec, prompts: dict[str, str] | None = None) -> Pipeline:
    default_prompts = {
        stage.name: "$task"
        for stage in stages
        if (stage.kind is StageKind.AGENT and stage.prompt) or stage.kind is StageKind.PUBLISH_PR
    }
    return Pipeline(stages=list(stages), prompts={**default_prompts, **(prompts or {})})


def test_gate_field_of_a_consumed_artifact_passes() -> None:
    pipeline = pipeline_of(
        agent("think", produces=idea_of(FieldType.FLOAT)),
        agent("judge", consumes=["idea"], gate=GateMode.AUTO, gate_field="score"),
    )

    assert check_pipeline(pipeline) == []


def test_gate_field_of_the_stage_own_schema_passes() -> None:
    pipeline = pipeline_of(
        agent("think", produces=idea_of(FieldType.INT), gate=GateMode.AUTO, gate_field="score")
    )

    assert check_pipeline(pipeline) == []


@pytest.mark.parametrize(
    ("produces", "gate_field", "expected"),
    [
        pytest.param(idea_of(FieldType.FLOAT), "confidence", "not declared", id="undeclared"),
        pytest.param(idea_of(FieldType.STR), "score", "not numeric", id="str field"),
        pytest.param(idea_of(FieldType.BOOL), "score", "not numeric", id="bool field"),
        pytest.param(idea_of(FieldType.FLOAT), "outcome", "not numeric", id="outcome"),
    ],
)
def test_auto_gate_field_must_be_a_declared_numeric_field(
    produces: ProducesSpec, gate_field: str, expected: str
) -> None:
    pipeline = pipeline_of(
        agent("think", produces=produces, gate=GateMode.AUTO, gate_field=gate_field)
    )

    problems = check_pipeline(pipeline)

    assert [problem.stage for problem in problems] == ["think"]
    assert gate_field in problems[0].message
    assert expected in problems[0].message


def think_stage(**changes: object) -> StageSpec:
    return agent("think", produces=idea_of(FieldType.FLOAT)).model_copy(update=changes)


def ship_stage(**changes: object) -> StageSpec:
    return StageSpec(name="ship", kind=StageKind.PUBLISH_PR, consumes=["idea"]).model_copy(
        update=changes
    )


def with_fields(**fields: FieldSpec) -> StageSpec:
    return think_stage(produces=ProducesSpec(name="idea", fields=fields))


def enum_spec(**changes: object) -> FieldSpec:
    return FieldSpec(type=FieldType.ENUM, values=["a", "b"]).model_copy(update=changes)


def two_stages(think: StageSpec | None = None, ship: StageSpec | None = None) -> Pipeline:
    return pipeline_of(think or think_stage(), ship or ship_stage())


def test_a_valid_two_stage_pipeline_has_no_problems() -> None:
    assert check_pipeline(two_stages()) == []


RULE_ROWS = [
    pytest.param(
        two_stages(ship=ship_stage(consumes=["idea", "ghost"])),
        "ship",
        "ghost",
        id="consumes an artifact no stage produces",
    ),
    pytest.param(
        pipeline_of(agent("early", consumes=["idea"]), think_stage()),
        "early",
        "idea",
        id="consumes an artifact produced by a later stage",
    ),
    pytest.param(
        two_stages(think=think_stage(on_fail="ghost")),
        "think",
        "ghost",
        id="on_fail names an unknown stage",
    ),
    pytest.param(
        two_stages(ship=ship_stage(on_reject="ghost", gate=GateMode.HUMAN)),
        "ship",
        "ghost",
        id="on_reject names an unknown stage",
    ),
    pytest.param(
        two_stages(think=think_stage(on_fail="ship")),
        "think",
        "later stage ship",
        id="on_fail names a later stage",
    ),
    pytest.param(
        two_stages(ship=ship_stage(on_reject="think")),
        "ship",
        "only valid with gate human or auto",
        id="on_reject on a gate none stage",
    ),
    pytest.param(
        pipeline_of(think_stage(), ship_stage(), prompts={"think": "Do $nope."}),
        "think",
        "nope",
        id="unknown prompt placeholder",
    ),
    pytest.param(
        pipeline_of(think_stage(), ship_stage(), prompts={"think": "Cost: $1"}),
        "think",
        "placeholder",
        id="invalid prompt placeholder syntax",
    ),
    pytest.param(
        two_stages(ship=ship_stage(produces=ProducesSpec(name="idea"))),
        "ship",
        "idea",
        id="duplicate artifact name",
    ),
    pytest.param(
        two_stages(ship=ship_stage(produces=ProducesSpec(name="task"))),
        "ship",
        "task",
        id="reserved artifact name",
    ),
    pytest.param(
        two_stages(think=think_stage(prompt=None)),
        "think",
        "prompt",
        id="agent stage without prompt",
    ),
    pytest.param(
        two_stages(ship=StageSpec(name="ship", kind=StageKind.COMMAND, prompt="ship.md")),
        "ship",
        "prompt",
        id="command stage with prompt",
    ),
    pytest.param(
        two_stages(ship=StageSpec(name="ship", kind=StageKind.COMMAND, verifier=True)),
        "ship",
        "verifier is only valid on an agent stage",
        id="verifier on a command stage",
    ),
    pytest.param(
        two_stages(think=think_stage(run="make")),
        "think",
        "run",
        id="run on an agent stage",
    ),
    pytest.param(
        two_stages(
            ship=StageSpec(
                name="ship",
                kind=StageKind.COMMAND,
                produces=ProducesSpec(name="log", fields={"x": FieldSpec(type=FieldType.STR)}),
            )
        ),
        "ship",
        "fields",
        id="fields on a command stage",
    ),
    pytest.param(
        two_stages(think=think_stage(gate=GateMode.AUTO)),
        "think",
        "gate_field",
        id="gate auto without gate_field",
    ),
    pytest.param(
        two_stages(ship=ship_stage(gate=GateMode.HUMAN, gate_field="score")),
        "ship",
        "gate_field",
        id="gate_field with gate human",
    ),
    pytest.param(
        two_stages(think=with_fields(outcome=FieldSpec(type=FieldType.STR))),
        "think",
        "outcome",
        id="field named outcome",
    ),
    pytest.param(
        two_stages(think=with_fields(**{"class": FieldSpec(type=FieldType.STR)})),
        "think",
        "class",
        id="field named after a keyword",
    ),
    pytest.param(
        two_stages(think=with_fields(schema=FieldSpec(type=FieldType.STR))),
        "think",
        "schema",
        id="field named after a BaseModel attribute",
    ),
    pytest.param(
        two_stages(think=with_fields(questions=FieldSpec(type=FieldType.STR))),
        "think",
        "questions is reserved",
        id="field named questions",
    ),
    pytest.param(
        two_stages(think=with_fields(n=FieldSpec(type=FieldType.STR, minimum=0))),
        "think",
        "minimum/maximum is only valid on an int or float field",
        id="bounds on a str field",
    ),
    pytest.param(
        two_stages(think=with_fields(n=FieldSpec(type=FieldType.INT, minimum=5, maximum=1))),
        "think",
        "minimum must not exceed maximum",
        id="minimum above maximum",
    ),
    pytest.param(
        two_stages(
            think=with_fields(
                n=FieldSpec(type=FieldType.FLOAT, required=False, default=2, maximum=1)
            )
        ),
        "think",
        "default 2 is outside minimum/maximum",
        id="default above maximum",
    ),
    pytest.param(
        two_stages(
            think=with_fields(
                n=FieldSpec(type=FieldType.INT, required=False, default=-1, minimum=0)
            )
        ),
        "think",
        "default -1 is outside minimum/maximum",
        id="default below minimum",
    ),
    pytest.param(
        pipeline_of(StageSpec(name="build", kind=StageKind.COMMAND), ship_stage(consumes=[])),
        "build",
        "first stage must be an agent stage",
        id="first stage is not an agent stage",
    ),
    pytest.param(
        two_stages(think=with_fields(kind=FieldSpec(type=FieldType.ENUM))),
        "think",
        "values",
        id="enum without values",
    ),
    pytest.param(
        two_stages(think=with_fields(kind=enum_spec(values=["a", "a"]))),
        "think",
        "values",
        id="enum with duplicate values",
    ),
    pytest.param(
        two_stages(think=with_fields(note=FieldSpec(type=FieldType.STR, values=["a"]))),
        "think",
        "values",
        id="values on a str field",
    ),
    pytest.param(
        two_stages(think=with_fields(note=FieldSpec(type=FieldType.STR, default="x"))),
        "think",
        "default",
        id="required field with default",
    ),
    pytest.param(
        two_stages(think=with_fields(n=FieldSpec(type=FieldType.INT, required=False, default="x"))),
        "think",
        "default",
        id="int field with a str default",
    ),
    pytest.param(
        two_stages(
            think=with_fields(flag=FieldSpec(type=FieldType.BOOL, required=False, default=1))
        ),
        "think",
        "default",
        id="bool field with an int default",
    ),
    pytest.param(
        two_stages(think=with_fields(kind=enum_spec(required=False, default="z"))),
        "think",
        "default",
        id="enum default not in values",
    ),
]


@pytest.mark.parametrize(("pipeline", "stage", "fragment"), RULE_ROWS)
def test_each_rule_reports_one_problem_naming_the_stage(
    pipeline: Pipeline, stage: str, fragment: str
) -> None:
    problems = check_pipeline(pipeline)

    assert [problem.stage for problem in problems] == [stage]
    assert fragment in problems[0].message


@pytest.mark.parametrize(
    "pipeline",
    [
        pytest.param(
            two_stages(
                think=think_stage(on_fail="think"),
                ship=ship_stage(gate=GateMode.HUMAN, on_reject="think"),
            ),
            id="self on_fail and earlier on_reject",
        ),
        pytest.param(
            two_stages(ship=ship_stage(gate=GateMode.HUMAN, on_reject="ship")),
            id="self on_reject on a human gate",
        ),
        pytest.param(
            two_stages(
                think=think_stage(gate=GateMode.AUTO, gate_field="score", on_reject="think")
            ),
            id="on_reject on an auto gate",
        ),
    ],
)
def test_self_and_earlier_targets_pass(pipeline: Pipeline) -> None:
    assert check_pipeline(pipeline) == []


def test_consuming_brief_is_always_allowed() -> None:
    pipeline = pipeline_of(agent("first", consumes=["brief"]))

    assert check_pipeline(pipeline) == []


def test_a_consumed_artifact_is_a_valid_placeholder() -> None:
    pipeline = pipeline_of(
        think_stage(),
        agent("judge", consumes=["idea"]),
        prompts={"judge": "Judge $idea for $task, $feedback, $produces_schema."},
    )

    assert check_pipeline(pipeline) == []


def test_an_unconsumed_artifact_is_not_a_valid_placeholder() -> None:
    pipeline = pipeline_of(think_stage(), agent("judge"), prompts={"judge": "Judge $idea."})

    assert [problem.stage for problem in check_pipeline(pipeline)] == ["judge"]


def test_all_problems_of_one_pipeline_are_reported_together() -> None:
    pipeline = pipeline_of(
        think_stage(on_fail="ghost", run="make"),
        ship_stage(consumes=["idea", "phantom"]),
        prompts={"think": "Do $nope."},
    )

    problems = check_pipeline(pipeline)

    assert sorted(problem.stage or "" for problem in problems) == [
        "ship",
        "think",
        "think",
        "think",
    ]
    with pytest.raises(PipelineError) as raised:
        parse_pinned(pipeline.model_dump(mode="json"))
    assert len(raised.value.problems) >= 3


def test_parse_pinned_rechecks_the_prompts_of_a_pinned_copy() -> None:
    raw = yaml.safe_load(dump_yaml(default_pipeline()))
    raw["prompts"]["plan"] += "\nAlso $nope."

    with pytest.raises(PipelineError, match="nope"):
        parse_pinned(raw)


def config_with_keys(
    *, caps: dict[str, int] | None = None, timeouts: dict[str, int] | None = None
) -> FactoryConfig:
    return FactoryConfig(
        target=TargetConfig(repo_url="git@github.com:o/r.git"),
        stage_caps=caps or {},
        stage_timeout_minutes=timeouts or {},
    )


@pytest.mark.parametrize(
    ("config", "message"),
    [
        pytest.param(
            config_with_keys(caps={"deploy": 1}),
            "pipeline: stage_caps names unknown stage deploy",
            id="stage_caps",
        ),
        pytest.param(
            config_with_keys(timeouts={"align": 20}),
            "pipeline: stage_timeout_minutes names unknown stage align",
            id="stage_timeout_minutes",
        ),
    ],
)
def test_resolve_pipeline_rejects_config_keys_naming_no_stage(
    config: FactoryConfig, message: str
) -> None:
    with pytest.raises(PipelineError) as raised:
        resolve_pipeline(config, ())

    assert [str(problem) for problem in raised.value.problems] == [message]


def test_resolve_pipeline_accepts_config_keys_naming_stages() -> None:
    config = config_with_keys(caps={"implement": 2}, timeouts={"discuss": 20})

    assert resolve_pipeline(config, ()) == default_pipeline()


def test_config_keys_are_checked_against_the_resolved_pipeline(tmp_path: Path) -> None:
    (tmp_path / "pr_body.md").write_text("$task\n", encoding="utf-8")
    stages = [
        StageSpec(name="build", kind=StageKind.AGENT, prompt="discuss.md", consumes=["brief"]),
        StageSpec(name="ship", kind=StageKind.PUBLISH_PR),
    ]
    config = config_with_keys(caps={"implement": 2}).model_copy(update={"lifecycle": stages})

    with pytest.raises(PipelineError, match="stage_caps names unknown stage implement"):
        resolve_pipeline(config, (tmp_path,))


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        pytest.param(config_with_keys(caps={"implement": 1}), [], id="no unknown key"),
        pytest.param(
            config_with_keys(caps={"deploy": 1}, timeouts={"align": 5}),
            [
                "pipeline: stage_caps names unknown stage deploy",
                "pipeline: stage_timeout_minutes names unknown stage align",
            ],
            id="one unknown key in each field",
        ),
    ],
)
def test_unknown_config_stage_keys(config: FactoryConfig, expected: list[str]) -> None:
    problems = unknown_config_stage_keys(config, frozenset({"implement", "discuss"}))

    assert [str(problem) for problem in problems] == expected


def test_default_pipeline_starts_with_an_agent_stage() -> None:
    assert default_pipeline().stages[0].kind is StageKind.AGENT


def test_a_default_inside_the_bounds_passes() -> None:
    bounded = FieldSpec(type=FieldType.FLOAT, required=False, default=0.5, minimum=0, maximum=1)

    assert check_pipeline(two_stages(think=with_fields(n=bounded))) == []


def default_stage_specs() -> list[StageSpec]:
    return default_pipeline().stages


def test_prompt_template_that_is_not_utf8_is_a_pipeline_problem(tmp_path: Path) -> None:
    (tmp_path / "discuss.md").write_bytes(b"\xff\xfe\x00")

    with pytest.raises(PipelineError) as raised:
        resolve_pipeline(config_with(default_stage_specs()), (tmp_path,))

    assert [str(p) for p in raised.value.problems] == [
        "stage discuss: prompt discuss.md is not valid UTF-8"
    ]


def test_gate_note_that_is_not_utf8_is_a_pipeline_problem(tmp_path: Path) -> None:
    (tmp_path / "gate.md").write_bytes(b"\xff")

    with pytest.raises(PipelineError) as raised:
        resolve_pipeline(config_with(default_stage_specs()), (tmp_path,))

    assert [str(p) for p in raised.value.problems] == [
        "pipeline: prompt gate.md is not valid UTF-8"
    ]


def test_pr_body_default_is_pinned_under_the_publish_stage() -> None:
    pipeline = default_pipeline()

    assert pipeline.prompts["human_review"] == read_prompt("pr_body.md", ())
    assert "$details" in pipeline.prompts["human_review"]


def test_pr_body_in_the_store_overrides_the_shipped_one(tmp_path: Path) -> None:
    (tmp_path / "pr_body.md").write_text("Task $task: $spec\n", encoding="utf-8")

    pipeline = resolve_pipeline(config_with(default_stage_specs()), (tmp_path,))

    assert pipeline.prompts["human_review"] == "Task $task: $spec\n"


def test_the_gate_note_is_pinned_from_the_shipped_template() -> None:
    assert default_pipeline().gate_note == read_prompt("gate.md", ())
    assert default_pipeline().gate_note.startswith("Result:")


def test_a_gate_note_in_the_store_overrides_the_shipped_one(tmp_path: Path) -> None:
    (tmp_path / "gate.md").write_text("Сделано: <строка>\n", encoding="utf-8")

    pipeline = resolve_pipeline(config_with(default_stage_specs()), (tmp_path,))

    assert pipeline.gate_note == "Сделано: <строка>\n"


@pytest.mark.parametrize("placeholder", ["feedback", "unknown", "produces_schema"])
def test_pr_body_with_a_placeholder_the_stage_does_not_provide_is_a_load_error(
    tmp_path: Path, placeholder: str
) -> None:
    (tmp_path / "pr_body.md").write_text(f"Body ${placeholder}\n", encoding="utf-8")

    with pytest.raises(
        PipelineError, match=rf"stage human_review: prompt uses unknown placeholder \${placeholder}"
    ):
        resolve_pipeline(config_with(default_stage_specs()), (tmp_path,))


def test_pr_body_may_use_cost_and_attempts(tmp_path: Path) -> None:
    (tmp_path / "pr_body.md").write_text("$task $cost $attempts $verdict\n", encoding="utf-8")

    pipeline = resolve_pipeline(config_with(default_stage_specs()), (tmp_path,))

    assert pipeline.prompts["human_review"] == "$task $cost $attempts $verdict\n"


def test_the_shipped_pr_body_fits_a_stage_that_consumes_nothing() -> None:
    stages = [
        StageSpec(name="build", kind=StageKind.AGENT, prompt="discuss.md", consumes=["brief"]),
        StageSpec(name="ship", kind=StageKind.PUBLISH_PR),
    ]

    pipeline = resolve_pipeline(config_with(stages), ())

    assert [stage.name for stage in pipeline.stages] == ["build", "ship"]


def test_pr_body_missing_from_a_pinned_publish_stage_is_a_load_error() -> None:
    raw = yaml.safe_load(dump_yaml(default_pipeline()))
    del raw["prompts"]["human_review"]

    with pytest.raises(PipelineError, match=r"stage human_review: prompt pr_body\.md has no text"):
        parse_pinned(raw)


def test_pr_body_that_is_not_found_anywhere_is_a_load_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("code_factory.pipeline_rules.PR_BODY_TEMPLATE", "gone.md")

    with pytest.raises(PipelineError, match=r"gone\.md not found in templates/ or shipped prompts"):
        default_pipeline()


def test_only_ai_review_is_a_verifier_in_the_default_pipeline() -> None:
    verifiers = [stage.name for stage in default_pipeline().stages if stage.verifier]

    assert verifiers == ["ai_review"]


def test_exactly_one_default_stage_is_an_acceptance_stage() -> None:
    acceptance = [stage.name for stage in default_pipeline().stages if stage.acceptance]

    assert acceptance == ["acceptance_run"]


def test_default_artifact_names_verify_log_and_verdict_are_unchanged() -> None:
    produced = {s.produces.name for s in default_pipeline().stages if s.produces is not None}

    assert {"verify_log", "verdict", "acceptance_report"} <= produced


def verdict_produces(**fields: FieldSpec) -> ProducesSpec:
    return ProducesSpec(name="idea", fields=fields)


def test_a_verifier_on_an_agent_stage_passes() -> None:
    verifier = think_stage(
        verifier=True, produces=verdict_produces(goal_met=FieldSpec(type=FieldType.BOOL))
    )

    assert check_pipeline(two_stages(think=verifier)) == []


def test_an_acceptance_stage_on_an_agent_stage_passes() -> None:
    acceptance = think_stage(
        acceptance=True,
        produces=verdict_produces(all_passed=FieldSpec(type=FieldType.BOOL)),
    )

    assert check_pipeline(two_stages(think=acceptance)) == []


def test_acceptance_on_a_command_stage_is_a_load_error_naming_the_stage() -> None:
    stage = StageSpec(name="ship", kind=StageKind.COMMAND, acceptance=True)

    problems = check_pipeline(two_stages(ship=stage))

    assert ("ship", "acceptance is only valid on an agent stage") in [
        (p.stage, p.message) for p in problems
    ]


def test_a_stage_cannot_be_both_verifier_and_acceptance() -> None:
    both = think_stage(
        verifier=True,
        acceptance=True,
        produces=verdict_produces(
            goal_met=FieldSpec(type=FieldType.BOOL), all_passed=FieldSpec(type=FieldType.BOOL)
        ),
    )

    problems = check_pipeline(two_stages(think=both))

    assert ("think", "a stage cannot be both verifier and acceptance") in [
        (p.stage, p.message) for p in problems
    ]


@pytest.mark.parametrize(
    "produces",
    [
        pytest.param(None, id="no produces"),
        pytest.param(verdict_produces(), id="no fields"),
        pytest.param(verdict_produces(goal_met=FieldSpec(type=FieldType.BOOL)), id="no all_passed"),
        pytest.param(
            verdict_produces(all_passed=FieldSpec(type=FieldType.STR)), id="all_passed str"
        ),
        pytest.param(
            verdict_produces(
                all_passed=FieldSpec(type=FieldType.BOOL, required=False, default=True)
            ),
            id="all_passed not required",
        ),
    ],
)
def test_an_acceptance_stage_must_produce_a_required_bool_all_passed(
    produces: ProducesSpec | None,
) -> None:
    problems = check_pipeline(two_stages(think=think_stage(acceptance=True, produces=produces)))

    [acceptance_problem] = [p for p in problems if "all_passed" in p.message]
    assert acceptance_problem.stage == "think"


@pytest.mark.parametrize(
    "produces",
    [
        pytest.param(None, id="no produces"),
        pytest.param(verdict_produces(), id="no fields"),
        pytest.param(verdict_produces(score=FieldSpec(type=FieldType.BOOL)), id="no goal_met"),
        pytest.param(verdict_produces(goal_met=FieldSpec(type=FieldType.STR)), id="goal_met str"),
        pytest.param(
            verdict_produces(goal_met=FieldSpec(type=FieldType.BOOL, required=False, default=True)),
            id="goal_met not required",
        ),
    ],
)
def test_a_verifier_stage_must_produce_a_required_bool_goal_met(
    produces: ProducesSpec | None,
) -> None:
    problems = check_pipeline(two_stages(think=think_stage(verifier=True, produces=produces)))

    [verifier_problem] = [p for p in problems if "goal_met" in p.message]
    assert verifier_problem.stage == "think"


def stage_named(pipeline: Pipeline, name: str) -> StageSpec:
    return next(stage for stage in pipeline.stages if stage.name == name)


def test_yolo_removes_the_discuss_and_plan_gates_and_keeps_the_pr_gate() -> None:
    pipeline = resolve_pipeline(make_config(yolo=True), ())

    for name in ("discuss", "plan"):
        assert stage_named(pipeline, name).gate is GateMode.NONE
        assert stage_named(pipeline, name).on_reject is None
    review = stage_named(pipeline, "human_review")
    assert review.kind is StageKind.PUBLISH_PR
    assert review.gate is GateMode.HUMAN
    assert review.on_reject == "implement"
    assert pipeline.gate_note == ""


def test_yolo_also_removes_auto_gates() -> None:
    stages = [
        agent(
            "think",
            produces=idea_of(FieldType.FLOAT),
            consumes=["brief"],
            gate=GateMode.AUTO,
            gate_field="score",
        ).model_copy(update={"prompt": "discuss.md"}),
        StageSpec(name="ship", kind=StageKind.PUBLISH_PR, consumes=["idea"]),
    ]
    config = make_config(yolo=True).model_copy(update={"lifecycle": stages})

    pipeline = resolve_pipeline(config, ())

    think = stage_named(pipeline, "think")
    assert think.gate is GateMode.NONE
    assert think.gate_field is None
    assert check_pipeline(pipeline) == []


def test_without_yolo_the_pipeline_is_unchanged() -> None:
    assert resolve_pipeline(make_config(), ()) == build_pipeline(default_stages(), ())


def manager_config() -> ManagerConfig:
    return ManagerConfig(provider="codex", model="checker")


def test_yolo_with_manager_keeps_discuss_and_plan_human_gates_and_on_reject() -> None:
    pipeline = resolve_pipeline(make_config(yolo=True, manager=manager_config()), ())

    assert pipeline == build_pipeline(default_stages(), ())


def test_yolo_with_manager_still_strips_auto_gates() -> None:
    stages = [
        agent(
            "think",
            produces=idea_of(FieldType.FLOAT),
            consumes=["brief"],
            gate=GateMode.AUTO,
            gate_field="score",
        ).model_copy(update={"prompt": "discuss.md"}),
        StageSpec(name="ship", kind=StageKind.PUBLISH_PR, consumes=["idea"]),
    ]
    config = make_config(yolo=True, manager=manager_config()).model_copy(
        update={"lifecycle": stages}
    )

    think = stage_named(resolve_pipeline(config, ()), "think")

    assert think.gate is GateMode.NONE
    assert think.gate_field is None


def test_yolo_without_manager_is_unchanged() -> None:
    pipeline = resolve_pipeline(make_config(yolo=True), ())

    assert stage_named(pipeline, "discuss").gate is GateMode.NONE
    assert stage_named(pipeline, "plan").on_reject is None


def e2e_produces() -> ProducesSpec:
    return verdict_produces(
        e2e_tests=FieldSpec(type=FieldType.LIST_STR, required=False, default=[]),
        e2e_waiver=FieldSpec(type=FieldType.STR, required=False),
    )


def test_the_discuss_stage_declares_e2e_and_only_it_does() -> None:
    declaring = [stage.name for stage in default_pipeline().stages if stage.declares_e2e]

    assert declaring == ["discuss"]


def test_declares_e2e_on_an_agent_stage_passes() -> None:
    stage = think_stage(declares_e2e=True, produces=e2e_produces())

    assert check_pipeline(two_stages(think=stage)) == []


def test_declares_e2e_is_only_valid_on_an_agent_stage() -> None:
    stage = StageSpec(name="ship", kind=StageKind.COMMAND, declares_e2e=True)

    problems = check_pipeline(two_stages(ship=stage))

    assert ("ship", "declares_e2e is only valid on an agent stage") in [
        (p.stage, p.message) for p in problems
    ]


@pytest.mark.parametrize("other", ["verifier", "acceptance"])
def test_declares_e2e_cannot_combine_with_verifier_or_acceptance(other: str) -> None:
    stage = think_stage(
        declares_e2e=True,
        produces=verdict_produces(
            goal_met=FieldSpec(type=FieldType.BOOL), all_passed=FieldSpec(type=FieldType.BOOL)
        ),
        **{other: True},
    )

    problems = check_pipeline(two_stages(think=stage))

    assert ("think", "declares_e2e cannot be combined with verifier or acceptance") in [
        (p.stage, p.message) for p in problems
    ]


E2E_NEEDS_DECLARATION = (
    "e2e stage must consume an artifact produced by an earlier declares_e2e stage"
)


def e2e_ship(**changes: object) -> StageSpec:
    return StageSpec(name="ship", kind=StageKind.COMMAND, e2e=True, consumes=["idea"]).model_copy(
        update=changes
    )


def test_e2e_on_a_command_stage_passes() -> None:
    declaring = think_stage(declares_e2e=True, produces=e2e_produces())

    assert check_pipeline(two_stages(think=declaring, ship=e2e_ship())) == []


def test_the_default_pipeline_has_no_problems() -> None:
    assert check_pipeline(default_pipeline()) == []


def test_the_default_pipeline_runs_e2e_between_checks_and_review() -> None:
    names = [stage.name for stage in default_pipeline().stages]
    e2e_stage = stage_named(default_pipeline(), "run_e2e")

    assert names.index("run_e2e") == names.index("run_checks") + 1
    assert (e2e_stage.e2e, e2e_stage.consumes, e2e_stage.on_fail) == (True, ["spec"], "implement")
    assert e2e_stage.produces is not None
    assert e2e_stage.produces.name == "e2e_log"
    for consumer in ("ai_review", "human_review"):
        assert "e2e_log" in stage_named(default_pipeline(), consumer).consumes


def test_the_review_prompt_judges_a_waiver_and_leaves_a_ran_suite_alone() -> None:
    prompt = default_pipeline().prompts["ai_review"]

    assert "$e2e_log" in prompt
    assert "waived:" in prompt
    assert "goal_met` is false" in prompt
    assert "do not re-run" in prompt


@pytest.mark.parametrize(
    ("think", "ship"),
    [
        pytest.param(think_stage(), e2e_ship(consumes=[]), id="consumes nothing"),
        pytest.param(think_stage(), e2e_ship(), id="producer does not declare e2e"),
        pytest.param(
            think_stage(declares_e2e=True, produces=e2e_produces()),
            e2e_ship(consumes=[]),
            id="declaring stage not consumed",
        ),
    ],
)
def test_an_e2e_stage_must_consume_the_artifact_of_a_declaring_stage(
    think: StageSpec, ship: StageSpec
) -> None:
    problems = check_pipeline(two_stages(think=think, ship=ship))

    assert [(p.stage, p.message) for p in problems] == [("ship", E2E_NEEDS_DECLARATION)]


def test_an_e2e_stage_before_the_declaring_stage_is_rejected() -> None:
    declaring = think_stage(declares_e2e=True, produces=e2e_produces())
    early = e2e_ship(name="early")

    problems = check_pipeline(pipeline_of(early, declaring))

    assert ("early", E2E_NEEDS_DECLARATION) in [(p.stage, p.message) for p in problems]


@pytest.mark.parametrize(
    ("stage", "message"),
    [
        pytest.param(
            ship_stage(e2e=True),
            "e2e is only valid on a command stage",
            id="not a command stage",
        ),
        pytest.param(
            e2e_ship(run="make e2e"),
            "e2e takes its command from target.e2e_command, not run",
            id="with run",
        ),
    ],
)
def test_e2e_is_rejected_outside_a_runless_command_stage(stage: StageSpec, message: str) -> None:
    declaring = think_stage(declares_e2e=True, produces=e2e_produces())

    problems = check_pipeline(two_stages(think=declaring, ship=stage))

    assert [(p.stage, p.message) for p in problems] == [("ship", message)]
