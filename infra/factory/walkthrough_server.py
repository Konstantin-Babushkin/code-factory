#!/usr/bin/env python3
# Serves only <repos>/<repo>/.pr-walkthroughs/*.html (L80):
# never another file of a repo, which may hold secrets.
import html
import os
import re
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

PAGES_DIR = ".pr-walkthroughs"
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")
PAGE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*\.html")
PAGE_URL_PARTS = 3  # "", repo, page


def page_path(repos: Path, url_path: str) -> Path | None:
    parts = unquote(urlsplit(url_path).path).split("/")
    if len(parts) != PAGE_URL_PARTS or parts[0] != "":
        return None
    repo, page = parts[1], parts[2]
    if NAME.fullmatch(repo) is None or PAGE.fullmatch(page) is None:
        return None
    return repos / repo / PAGES_DIR / page


def index_html(repos: Path) -> str:
    links = [
        f'<li><a href="/{html.escape(repo.name)}/{html.escape(page.name)}">'
        f"{html.escape(repo.name)} / {html.escape(page.name)}</a></li>"
        for repo in sorted(repos.iterdir())
        if NAME.fullmatch(repo.name) is not None and (repo / PAGES_DIR).is_dir()
        for page in sorted((repo / PAGES_DIR).iterdir())
        if PAGE.fullmatch(page.name) is not None
    ]
    return "<!doctype html><title>PR walkthroughs</title><ul>" + "".join(links) + "</ul>"


def handler_for(repos: Path) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if urlsplit(self.path).path == "/":
                self.reply(HTTPStatus.OK, index_html(repos).encode())
                return
            path = page_path(repos, self.path)
            if path is None or not path.is_file() or path.resolve().parent != path.parent.resolve():
                self.reply(HTTPStatus.NOT_FOUND, b"not found")
                return
            self.reply(HTTPStatus.OK, path.read_bytes())

        def reply(self, status: HTTPStatus, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


def main() -> None:
    repos = Path(os.environ.get("WALKTHROUGH_REPOS", "/factory/repos"))
    port = int(os.environ.get("WALKTHROUGH_PORT", "8765"))
    bind = os.environ.get("WALKTHROUGH_BIND", "0.0.0.0")
    where = f"{repos}/*/{PAGES_DIR} on {bind}:{port}"
    print(f"factory-walkthroughs: serving {where}", file=sys.stderr, flush=True)
    ThreadingHTTPServer((bind, port), handler_for(repos)).serve_forever()


if __name__ == "__main__":
    main()
