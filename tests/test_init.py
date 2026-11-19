import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from factories import snapshot_store
from fakes import FakeAgentIDE
from redaction import assert_secret_absent
from stubs import Stub, make_stub, write_script

from code_factory import cli, init_defaults
from code_factory.operations import InitResult, Operations
from code_factory.ports import AgentIDEError, AgentIDEUnavailable
from code_factory.task_store import TaskStore

URL = "git@github.com:o/r.git"
NOW = datetime(2026, 11, 6, 10, 0, tzinfo=UTC)
ADDED = "Added project p-1 (r) at /somewhere.\n"
ALREADY_EXISTS = (
    "ProjectAlreadyExistsError: An active project already exists for '/c'.\n    at x (y.js:1:1)"
)
SERVER_DOWN = "No running T3 Code server uses /home/factory/.t3. Start T3 Code, then retry."


def install_t3(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    stdout: str = ADDED,
    stderr: str = "",
    exit_code: int = 0,
) -> Stub:
    bin_dir = tmp_path / "bin"
    stub = make_stub(bin_dir, "t3", stdout=stdout, stderr=stderr, exit_code=exit_code)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return stub


def main_with_real_client(
    capsys: pytest.CaptureFixture[str], store: Path, checkout: Path
) -> tuple[int, str, str]:
    argv = ["--tasks-dir", str(store), "init", "--target", URL, "--checkout", str(checkout)]
    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def error_lines(err: str) -> list[str]:
    return [line for line in err.splitlines() if line.startswith("code-factory:")]


def test_init_registers_checkout_through_real_client_then_writes_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stub = install_t3(monkeypatch, tmp_path)
    store = tmp_path / "store"
    checkout = tmp_path / "repo"

    code, out, err = main_with_real_client(capsys, store, checkout)

    assert code == 0
    assert out.strip() == f"created {store}/factory.yaml"
    assert stub.argv() == ["project", "add", str(checkout)]
    assert TaskStore(store).load_config().target.checkout == checkout
    records = [json.loads(line) for line in err.splitlines() if line.startswith("{")]
    assert any(
        r["event"] == "process finished" and r["command"] == "t3" and r["exit_code"] == 0
        for r in records
    )


def test_init_stores_and_registers_an_absolute_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stub = install_t3(monkeypatch, tmp_path)
    monkeypatch.chdir(tmp_path)
    store = tmp_path / "store"

    code, _, _ = main_with_real_client(capsys, store, Path("rel/repo"))

    assert code == 0
    assert stub.argv() == ["project", "add", str(tmp_path / "rel/repo")]
    assert TaskStore(store).load_config().target.checkout == tmp_path / "rel/repo"


def test_init_treats_an_already_registered_project_as_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    install_t3(monkeypatch, tmp_path, stdout=ALREADY_EXISTS, stderr="", exit_code=1)
    store = tmp_path / "store"

    with caplog.at_level(logging.INFO):
        code, _, _ = main_with_real_client(capsys, store, tmp_path / "repo")

    assert code == 0
    assert (store / "factory.yaml").is_file()
    assert any(
        r.name == "code_factory.clients.t3" and r.getMessage() == "t3 project already exists"
        for r in caplog.records
    )


def test_init_fails_without_config_when_t3_server_is_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install_t3(monkeypatch, tmp_path, stdout="", stderr=SERVER_DOWN, exit_code=1)
    store = tmp_path / "store"

    code, _, err = main_with_real_client(capsys, store, tmp_path / "repo")

    assert code == 1
    (line,) = error_lines(err)
    assert line.startswith("code-factory: project add failed:")
    assert "No running T3 Code server" in line
    assert not (store / "factory.yaml").exists()


def test_init_fails_without_config_on_any_other_t3_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install_t3(monkeypatch, tmp_path, stdout="", stderr="boom", exit_code=2)
    store = tmp_path / "store"

    code, _, err = main_with_real_client(capsys, store, tmp_path / "repo")

    assert code == 1
    assert "boom" in err
    assert not (store / "factory.yaml").exists()


def test_init_fails_without_config_when_t3_binary_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    store = tmp_path / "store"

    code, _, err = main_with_real_client(capsys, store, tmp_path / "repo")

    assert code == 1
    assert error_lines(err)
    assert not (store / "factory.yaml").exists()


def test_init_through_the_fake_seam_registers_the_checkout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeAgentIDE()
    store = tmp_path / "store"
    checkout = tmp_path / "repo"

    code = cli.main(
        ["--tasks-dir", str(store), "init", "--target", URL, "--checkout", str(checkout)],
        ide=fake,
    )

    assert code == 0
    assert fake.projects == [checkout]
    assert TaskStore(store).load_config().target.checkout == checkout
    capsys.readouterr()


def test_init_through_the_fake_seam_leaves_nothing_when_registration_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeAgentIDE(error=AgentIDEUnavailable("project add", "down"))
    store = tmp_path / "store"

    code = cli.main(
        ["--tasks-dir", str(store), "init", "--target", URL, "--checkout", str(tmp_path / "r")],
        ide=fake,
    )

    assert code == 1
    assert "code-factory: project add failed: down" in capsys.readouterr().err
    assert snapshot_store(store) == {}
    assert not store.exists()


def test_init_requires_checkout(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as usage_exit:
        cli.main(["--tasks-dir", str(tmp_path / "store"), "init", "--target", URL])

    assert usage_exit.value.code == 2


def test_operations_init_registers_the_project_before_creating_the_store(tmp_path: Path) -> None:
    store = tmp_path / "store"
    operations = Operations(
        TaskStore(store),
        now=lambda: NOW,
        ide=FakeAgentIDE(error=AgentIDEError("project add", "x")),
    )

    with pytest.raises(AgentIDEError):
        operations.init(URL, tmp_path / "repo")

    assert not store.exists()


def test_operations_init_logs_the_seeded_models(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = tmp_path / "store"
    operations = Operations(TaskStore(store), now=lambda: NOW, ide=FakeAgentIDE())

    with caplog.at_level(logging.INFO):
        result = operations.init(URL, tmp_path / "repo")

    assert result == InitResult(path=store / "factory.yaml")
    [record] = [
        r for r in caplog.records if r.getMessage() == "init seeded default agents and prices"
    ]
    assert record.name == "code_factory.operations"
    assert record.__dict__["models"] == sorted(init_defaults.PRICES)


def test_log_formatter_emits_client_keys_and_drops_unknown_extras() -> None:
    record = logging.makeLogRecord(
        {
            "name": "code_factory.clients.t3",
            "msg": "process finished",
            "command": "t3",
            "exit_code": 0,
            "duration_ms": 5,
            "token": "SECRET",
        }
    )

    payload = json.loads(cli.JsonLogFormatter().format(record))

    assert (payload["command"], payload["exit_code"], payload["duration_ms"]) == ("t3", 0, 5)
    assert "token" not in payload


def test_init_error_redacts_a_container_secret(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("GH_TOKEN", "SECRET-GH-0001")
    install_t3(
        monkeypatch, tmp_path, stdout="", stderr="auth failed for SECRET-GH-0001", exit_code=1
    )
    store = tmp_path / "store"

    with caplog.at_level(logging.INFO):
        code, out, err = main_with_real_client(capsys, store, tmp_path / "repo")

    assert code == 1
    assert "***" in err
    assert_secret_absent("SECRET-GH-0001", texts=[out, err], records=caplog.records, root=store)


def test_init_success_leaves_a_container_secret_out_of_output_logs_and_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("GH_TOKEN", "SECRET-GH-0001")
    install_t3(monkeypatch, tmp_path, stdout="Added project SECRET-GH-0001")
    store = tmp_path / "store"

    with caplog.at_level(logging.INFO):
        code, out, err = main_with_real_client(capsys, store, tmp_path / "repo")

    assert code == 0
    assert_secret_absent("SECRET-GH-0001", texts=[out, err], records=caplog.records, root=store)


def test_t3_child_env_is_only_path_and_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_script(bin_dir / "t3", f'env > "{bin_dir}/t3.env"\nprintf "Added project p-1"')
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("GH_TOKEN", "SECRET-GH-0001")
    monkeypatch.setenv("EDITOR", "vi")

    code, _, _ = main_with_real_client(capsys, tmp_path / "store", tmp_path / "repo")

    assert code == 0
    names = {line.split("=", 1)[0] for line in (bin_dir / "t3.env").read_text().splitlines()}
    assert {"PATH", "HOME"} <= names
    assert not {"GH_TOKEN", "EDITOR"} & names
