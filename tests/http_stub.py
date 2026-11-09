import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


@dataclass(frozen=True)
class Reply:
    status: int = 200
    body: str = '{"ok": true, "result": {}}'
    delay_seconds: float = 0.0


@dataclass(frozen=True)
class RecordedRequest:
    path: str
    content_type: str
    body: bytes


@dataclass
class RecordingServer:
    base_url: str
    requests: list[RecordedRequest] = field(default_factory=list)


def _handler_class(
    replies: Sequence[Reply], server: RecordingServer
) -> type[BaseHTTPRequestHandler]:
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            request = RecordedRequest(
                path=self.path,
                content_type=self.headers.get("Content-Type", ""),
                body=self.rfile.read(length),
            )
            with lock:
                server.requests.append(request)
                reply = replies[min(len(server.requests), len(replies)) - 1]
            time.sleep(reply.delay_seconds)
            payload = reply.body.encode()
            try:
                self.send_response(reply.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            except OSError:
                return

        def log_message(self, _format: str, *_args: object) -> None:
            return

    return Handler


@contextmanager
def serve(replies: Sequence[Reply]) -> Iterator[RecordingServer]:
    http_server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    http_server.daemon_threads = True
    recording = RecordingServer(base_url=f"http://127.0.0.1:{http_server.server_address[1]}")
    http_server.RequestHandlerClass = _handler_class(replies, recording)
    thread = threading.Thread(target=http_server.serve_forever, daemon=True)
    thread.start()
    try:
        yield recording
    finally:
        http_server.shutdown()
        http_server.server_close()
        thread.join()
