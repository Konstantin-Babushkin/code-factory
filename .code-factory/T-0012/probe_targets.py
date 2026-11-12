import sys

from code_factory.models import GateMode
from code_factory.pipeline import check_pipeline, default_pipeline

CASES = {
    "forward_on_fail": {"run_checks": {"on_fail": "human_review"}},
    "on_reject_gate_none": {"implement": {"on_reject": "discuss"}},
    "valid_targets": {
        "discuss": {"gate": GateMode.AUTO, "gate_field": "ambiguity", "on_reject": "discuss"},
        "plan": {"on_reject": "discuss"},
        "human_review": {"on_reject": "human_review"},
        "ai_review": {"on_fail": "ai_review"},
    },
    "default": {},
}

pipeline = default_pipeline()
changes = CASES[sys.argv[1]]
stages = [stage.model_copy(update=changes.get(stage.name, {})) for stage in pipeline.stages]
for problem in check_pipeline(pipeline.model_copy(update={"stages": stages})):
    print(problem)
print("END")
