from pathlib import Path

from code_factory.clients.gsd import VERSION_PATH, GsdInstall


def write_version(home: Path, content: str) -> None:
    path = home.joinpath(*VERSION_PATH)
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")


def test_installed_version_is_stripped_file_content(tmp_path: Path) -> None:
    write_version(tmp_path, "1.20.1\n")

    assert GsdInstall(tmp_path).installed_version() == "1.20.1"


def test_missing_version_file_is_none(tmp_path: Path) -> None:
    assert GsdInstall(tmp_path).installed_version() is None


def test_empty_version_file_is_empty_string(tmp_path: Path) -> None:
    write_version(tmp_path, "")

    assert GsdInstall(tmp_path).installed_version() == ""


def test_from_environ_reads_that_home(tmp_path: Path) -> None:
    write_version(tmp_path, "2.0.0\n")

    assert GsdInstall.from_environ({"HOME": str(tmp_path)}).installed_version() == "2.0.0"
