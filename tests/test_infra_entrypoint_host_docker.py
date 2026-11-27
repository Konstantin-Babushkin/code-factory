import socket
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from stubs import write_script
from test_infra_entrypoint_deploy import run_entrypoint

VERDICT_PREFIX = "factory-entrypoint host-docker: "


@contextmanager
def listening_socket(path: Path) -> Iterator[Path]:
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(path))
    try:
        yield path
    finally:
        server.close()


def host_docker_lines(stdout: str) -> list[str]:
    return [line[len(VERDICT_PREFIX) :] for line in stdout.splitlines() if VERDICT_PREFIX in line]


def stub_docker(tmp_path: Path, body: str) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    write_script(bin_dir / "docker", body)


def test_no_socket_logs_off_and_never_calls_docker(tmp_path: Path) -> None:
    called = tmp_path / "docker.called"
    stub_docker(tmp_path, f"touch {called}")

    result, _ = run_entrypoint(tmp_path, None)

    assert result.returncode == 0, result.stderr
    assert host_docker_lines(result.stdout) == ["off"]
    assert not called.exists()


def test_a_socket_that_answers_logs_on(tmp_path: Path) -> None:
    stub_docker(tmp_path, "echo 29.10.1")

    with listening_socket(tmp_path / "docker.sock") as path:
        result, _ = run_entrypoint(tmp_path, None, {"DOCKER_SOCKET_PATH": str(path)})

    assert result.returncode == 0, result.stderr
    assert host_docker_lines(result.stdout) == ["on"]


def test_a_socket_that_refuses_logs_the_first_line_of_the_error_and_still_starts(
    tmp_path: Path,
) -> None:
    stub_docker(
        tmp_path, "echo 'permission denied while trying to connect' >&2; echo second >&2; exit 1"
    )

    with listening_socket(tmp_path / "docker.sock") as path:
        result, _ = run_entrypoint(tmp_path, None, {"DOCKER_SOCKET_PATH": str(path)})

    assert result.returncode == 0, result.stderr
    assert host_docker_lines(result.stdout) == [
        "unreachable: permission denied while trying to connect"
    ]


def test_a_socket_that_never_answers_is_unreachable_within_the_timeout(tmp_path: Path) -> None:
    stub_docker(tmp_path, "exec sleep 30")

    with listening_socket(tmp_path / "docker.sock") as path:
        result, _ = run_entrypoint(
            tmp_path, None, {"DOCKER_SOCKET_PATH": str(path), "HOST_DOCKER_TIMEOUT": "1"}
        )

    assert result.returncode == 0, result.stderr
    assert host_docker_lines(result.stdout) == ["unreachable: no answer within 1s"]


def test_the_verdict_is_logged_before_t3_serve_takes_over(tmp_path: Path) -> None:
    result, record = run_entrypoint(tmp_path, None)

    assert result.returncode == 0, result.stderr
    assert result.stdout.index(VERDICT_PREFIX) > result.stdout.index("factory-entrypoint deploy:")
    assert record.exists()
