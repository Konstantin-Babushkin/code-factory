import pytest

import code_factory


def test_main_writes_a_non_empty_line_to_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    code_factory.main()

    captured = capsys.readouterr()
    assert captured.out.strip() != ""
