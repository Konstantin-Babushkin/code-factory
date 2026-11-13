import logging
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 7332
ROOT_PATH = "/"
NOT_RENDERED = b"dashboard not rendered yet\n"


def handler_for(page: Path) -> type[BaseHTTPRequestHandler]:
    class DashboardHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self._respond(include_body=True)

        def do_HEAD(self) -> None:
            self._respond(include_body=False)

        def do_POST(self) -> None:
            self.send_error(HTTPStatus.METHOD_NOT_ALLOWED)

        def log_request(self, code: int | str = "-", _size: int | str = "-") -> None:
            logger.info(
                "dashboard request",
                extra={"command": self.command, "path": self.path, "http_status": code},
            )

        def log_message(self, format: str, *args: object) -> None:
            logger.warning("dashboard request failed", extra={"reason": format % args})

        def _respond(self, *, include_body: bool) -> None:
            if urlsplit(self.path).path != ROOT_PATH:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            try:
                body = page.read_bytes()
            except FileNotFoundError:
                self._send(HTTPStatus.SERVICE_UNAVAILABLE, "text/plain", NOT_RENDERED, include_body)
                return
            self._send(HTTPStatus.OK, "text/html", body, include_body)

        def _send(
            self, status: HTTPStatus, content_type: str, body: bytes, include_body: bool
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if include_body:
                self.wfile.write(body)

    return DashboardHandler


def make_server(page: Path, host: str, port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), handler_for(page))


def serve(page: Path, host: str, port: int) -> None:
    server = make_server(page, host, port)
    logger.info("dashboard serving", extra={"host": host, "port": port, "path": str(page)})
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("dashboard stopped", extra={"reason": "interrupted"})
    finally:
        server.server_close()
