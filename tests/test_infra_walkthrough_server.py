import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from walkthrough_server import handler_for, index_html, page_path

REPOS = Path("/repos")


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("/miracare/260.html", REPOS / "miracare" / ".pr-walkthroughs" / "260.html"),
        ("/miracare/260.html?x=1", REPOS / "miracare" / ".pr-walkthroughs" / "260.html"),
        ("/code-factory/12.html", REPOS / "code-factory" / ".pr-walkthroughs" / "12.html"),
    ],
)
def test_a_page_url_maps_into_the_repo_walkthrough_dir(url: str, expected: Path) -> None:
    assert page_path(REPOS, url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "/miracare/.env",
        "/miracare/260.json",
        "/miracare/../secret.html",
        "/miracare/%2e%2e/secret.html",
        "/../miracare/260.html",
        "/.git/260.html",
        "/miracare/sub/260.html",
        "/miracare/.hidden.html",
        "/miracare",
        "//260.html",
    ],
)
def test_anything_but_a_walkthrough_page_is_refused(url: str) -> None:
    assert page_path(REPOS, url) is None


def test_the_index_lists_only_walkthrough_pages(tmp_path: Path) -> None:
    pages = tmp_path / "miracare" / ".pr-walkthroughs"
    pages.mkdir(parents=True)
    (pages / "260.html").write_text("page")
    (pages / "260.json").write_text("{}")
    (tmp_path / "miracare" / "secret.html").write_text("no")
    (tmp_path / "other").mkdir()

    index = index_html(tmp_path)

    assert '<a href="/miracare/260.html">' in index
    assert "260.json" not in index
    assert "secret" not in index
    assert "other" not in index


@pytest.fixture
def served(tmp_path: Path) -> Iterator[str]:
    pages = tmp_path / "miracare" / ".pr-walkthroughs"
    pages.mkdir(parents=True)
    (pages / "260.html").write_text("<p>walkthrough</p>")
    (tmp_path / "miracare" / "leak.html").write_text("secret")
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(tmp_path))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_the_server_returns_a_page(served: str) -> None:
    with urllib.request.urlopen(f"{served}/miracare/260.html", timeout=5) as response:
        assert response.read() == b"<p>walkthrough</p>"


@pytest.mark.parametrize("path", ["/miracare/leak.html", "/miracare/404.html"])
def test_the_server_never_returns_a_file_outside_the_pages_dir(served: str, path: str) -> None:
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(f"{served}{path}", timeout=5)
    error.value.close()
    assert error.value.code == 404
