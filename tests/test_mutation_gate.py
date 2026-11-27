import json
from pathlib import Path

import pytest
from check_score import main


def stats_file(tmp_path: Path, killed: int, total: int, skipped: int = 0) -> Path:
    path = tmp_path / "stats.json"
    path.write_text(
        json.dumps({"killed": killed, "total": total, "skipped": skipped}), encoding="utf-8"
    )
    return path


@pytest.mark.parametrize(
    ("killed", "total", "skipped", "expected_exit"),
    [
        (80, 100, 0, 0),
        (79, 100, 0, 1),
        (100, 100, 0, 0),
        (0, 0, 0, 0),
        (8, 10, 0, 0),
        (7, 10, 3, 0),
    ],
)
def test_the_gate_passes_from_the_threshold_up(
    tmp_path: Path, killed: int, total: int, skipped: int, expected_exit: int
) -> None:
    assert main(stats_file(tmp_path, killed, total, skipped), 80) == expected_exit


def test_the_gate_names_the_score(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(stats_file(tmp_path, 9, 10), 80)
    assert capsys.readouterr().out == "mutmut: 90.0% of mutants killed (threshold 80%)\n"
