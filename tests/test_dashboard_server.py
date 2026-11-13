import threading
from collections.abc import Iterator
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPResponse
from pathlib import Path

import pytest

from code_factory.dashboard_server import make_server

PAGE = b"<!doctype html><p>tasks</p>"


@dataclass(frozen=True)
class Served:
    page: Path
    port: int

    def request(self, method: str, path: str) -> tuple[HTTPResponse, bytes]:
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request(method, path)
            response = connection.getresponse()
            return response, response.read()
        finally:
            connection.close()


@pytest.fixture
def served(tmp_path: Path) -> Iterator[Served]:
    page = tmp_path / "dashboard.html"
    server = make_server(page, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield Served(page, server.server_address[1])
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_root_returns_dashboard(served: Served) -> None:
    served.page.write_bytes(PAGE)

    response, body = served.request("GET", "/")

    assert response.status == 200
    assert body == PAGE
    assert response.getheader("Content-Type") == "text/html; charset=utf-8"


def test_root_with_query_returns_dashboard(served: Served) -> None:
    served.page.write_bytes(PAGE)

    response, body = served.request("GET", "/?refresh=1")

    assert response.status == 200
    assert body == PAGE


def test_root_head_has_no_body(served: Served) -> None:
    served.page.write_bytes(PAGE)

    response, body = served.request("HEAD", "/")

    assert response.status == 200
    assert body == b""


@pytest.mark.parametrize("path", ["/dashboard.html", "/task.yaml", "/../task.yaml", "/x/"])
def test_other_paths_not_found(served: Served, path: str) -> None:
    served.page.write_bytes(PAGE)

    response, _body = served.request("GET", path)

    assert response.status == 404


def test_missing_file_is_unavailable(served: Served) -> None:
    response, body = served.request("GET", "/")

    assert response.status == 503
    assert b"not rendered yet" in body


def test_post_is_rejected_and_writes_nothing(served: Served) -> None:
    served.page.write_bytes(PAGE)

    response, _body = served.request("POST", "/")

    assert response.status == 405
    assert served.page.read_bytes() == PAGE
