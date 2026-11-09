import subprocess
from pathlib import Path

from stubs import Route, make_dispatch_stub


def call(script: Path, *args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(script), *args], input=stdin, capture_output=True, text=True, check=False
    )


def test_dispatch_stub_routes_by_glob_and_emits_the_first_match(tmp_path: Path) -> None:
    stub = make_dispatch_stub(
        tmp_path / "bin",
        "t3",
        [
            Route("thread show mcp:1 *", stdout="first"),
            Route("thread show *", stdout="second", stderr="warn", exit_code=3),
        ],
    )

    first = call(stub.script, "thread", "show", "mcp:1", "--json")
    second = call(stub.script, "thread", "show", "mcp:2", "--json")

    assert (first.stdout, first.returncode) == ("first", 0)
    assert (second.stdout, second.stderr, second.returncode) == ("second", "warn", 3)


def test_dispatch_stub_records_argv_and_stdin_per_call_in_order(tmp_path: Path) -> None:
    stub = make_dispatch_stub(tmp_path / "bin", "t3", [Route("*")])

    call(stub.script, "thread", "start", "a b", stdin="line one\nline two")
    call(stub.script, "thread", "send", "-x")

    assert stub.calls() == [["thread", "start", "a b"], ["thread", "send", "-x"]]
    assert stub.stdin_of(0) == "line one\nline two"
    assert stub.stdin_of(1) == ""


def test_dispatch_stub_fails_an_unrouted_call_with_exit_97(tmp_path: Path) -> None:
    stub = make_dispatch_stub(tmp_path / "bin", "t3", [Route("thread list *")])

    result = call(stub.script, "thread", "archive", "x")

    assert result.returncode == 97
    assert "unrouted: thread archive x" in result.stderr
    assert stub.calls() == [["thread", "archive", "x"]]


def test_dispatch_stub_without_calls_has_no_records(tmp_path: Path) -> None:
    assert make_dispatch_stub(tmp_path / "bin", "t3", []).calls() == []
