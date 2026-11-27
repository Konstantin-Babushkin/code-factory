import subprocess
from pathlib import Path

from cf.errors import MISSING_BINARY_EXIT_CODE, SpendError, first_line
from cf.jsonvalue import ShapeError, as_list, as_object, parse_json, required_float, required_str
from cf.model import SpendReport


def parse_spend_report(text: str, task_ids: list[str]) -> SpendReport:
    data = as_object(parse_json(text), "spend report")
    tasks = as_object(data.get("tasks"), "tasks")
    unknown = as_list(data.get("unknownModels"), "unknownModels")
    if not all(isinstance(model, str) for model in unknown):
        raise ShapeError("unknownModels holds a non-string")
    return SpendReport(
        time_zone=required_str(data, "timeZone"),
        day_usd=required_float(data, "dayUsd"),
        task_usd={task_id: required_float(tasks, task_id) for task_id in task_ids},
        unknown_models=tuple(str(model) for model in unknown),
    )


class NodeSpend:
    def __init__(self, script: Path, config_dir: Path) -> None:
        self._script = script
        self._config_dir = config_dir

    def report(self, task_ids: list[str]) -> SpendReport:
        command = "spend"
        try:
            out = subprocess.run(
                ["node", str(self._script), str(self._config_dir), *task_ids],
                capture_output=True,
                text=True,
                check=False,
            )
        except FileNotFoundError as error:
            raise SpendError(
                command, MISSING_BINARY_EXIT_CODE, "node not on PATH", is_missing_binary=True
            ) from error
        if out.returncode != 0:
            raise SpendError(
                command, out.returncode, first_line(out.stderr) or first_line(out.stdout)
            )
        try:
            return parse_spend_report(out.stdout, task_ids)
        except ShapeError as error:
            raise SpendError(command, 0, f"unexpected output: {error}") from error
