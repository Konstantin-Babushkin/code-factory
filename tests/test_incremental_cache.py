from pathlib import Path

import pytest
from incremental_cache import main, publish, seed


def test_seed_copies_the_cache_into_a_worktree_without_a_local_file(tmp_path: Path) -> None:
    cache = tmp_path / "cache" / "inc.json"
    cache.parent.mkdir()
    cache.write_text("cached", encoding="utf-8")
    local = tmp_path / "wt" / "t3" / "reports" / "inc.json"

    seed(cache, local)

    assert local.read_text(encoding="utf-8") == "cached"


def test_seed_keeps_an_existing_local_file(tmp_path: Path) -> None:
    cache = tmp_path / "inc-cache.json"
    cache.write_text("cached", encoding="utf-8")
    local = tmp_path / "inc.json"
    local.write_text("local", encoding="utf-8")

    seed(cache, local)

    assert local.read_text(encoding="utf-8") == "local"


def test_seed_without_a_cache_leaves_no_local_file(tmp_path: Path) -> None:
    local = tmp_path / "inc.json"

    message = seed(tmp_path / "missing.json", local)

    assert not local.exists()
    assert "full pass" in message


def test_publish_creates_the_cache_directory_and_leaves_no_staging_file(tmp_path: Path) -> None:
    local = tmp_path / "inc.json"
    local.write_text("fresh", encoding="utf-8")
    cache = tmp_path / "home" / ".cache" / "inc.json"

    publish(cache, local)

    assert cache.read_text(encoding="utf-8") == "fresh"
    assert [p.name for p in cache.parent.iterdir()] == ["inc.json"]


def test_publish_replaces_an_older_cache(tmp_path: Path) -> None:
    cache = tmp_path / "cache.json"
    cache.write_text("old", encoding="utf-8")
    local = tmp_path / "inc.json"
    local.write_text("new", encoding="utf-8")

    publish(cache, local)

    assert cache.read_text(encoding="utf-8") == "new"


@pytest.mark.parametrize("local_content", [None, ""])
def test_publish_keeps_the_old_cache_when_the_local_file_is_missing_or_empty(
    tmp_path: Path, local_content: str | None
) -> None:
    cache = tmp_path / "cache.json"
    cache.write_text("old", encoding="utf-8")
    local = tmp_path / "inc.json"
    if local_content is not None:
        local.write_text(local_content, encoding="utf-8")

    message = publish(cache, local)

    assert cache.read_text(encoding="utf-8") == "old"
    assert "nothing to publish" in message


def test_main_runs_the_named_action_and_reports_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    local = tmp_path / "inc.json"
    local.write_text("x", encoding="utf-8")
    cache = tmp_path / "cache.json"

    assert main(["publish", str(cache), str(local)]) == 0

    assert cache.read_text(encoding="utf-8") == "x"
    assert "published" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [[], ["seed", "a"], ["wipe", "a", "b"], ["seed", "a", "b", "c"]])
def test_main_rejects_bad_arguments(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(argv) == 2
    assert "usage" in capsys.readouterr().err
