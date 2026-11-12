import socket
import struct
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
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RecordedRequest:
    path: str
    content_type: str
    body: bytes
    headers: dict[str, str] = field(default_factory=dict)


@dataclass
class RecordingServer:
    base_url: str
    requests: list[RecordedRequest] = field(default_factory=list)


def _handler_class(
    replies: Sequence[Reply], server: RecordingServer
) -> type[BaseHTTPRequestHandler]:
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.do_POST()

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            request = RecordedRequest(
                path=self.path,
                content_type=self.headers.get("Content-Type", ""),
                body=self.rfile.read(length),
                headers={name.lower(): value for name, value in self.headers.items()},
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
                for name, value in reply.headers.items():
                    self.send_header(name, value)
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


def _read_request(connection: socket.socket) -> None:
    received = b""
    while b"\r\n\r\n" not in received:
        chunk = connection.recv(4096)
        if not chunk:
            return
        received += chunk
    header, _, body = received.partition(b"\r\n\r\n")
    length = 0
    for line in header.split(b"\r\n"):
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"content-length":
            length = int(value.strip())
    while len(body) < length:
        chunk = connection.recv(4096)
        if not chunk:
            return
        body += chunk


def _answer_once(listener: socket.socket, reply: bytes, is_reset: bool) -> None:
    connection, _ = listener.accept()
    with connection:
        _read_request(connection)
        connection.sendall(reply)
        if is_reset:
            time.sleep(0.05)
            # linger 0 makes close() send a TCP reset instead of a clean FIN
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))


@contextmanager
def serve_raw(reply: bytes, *, is_reset: bool = False) -> Iterator[str]:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        thread = threading.Thread(
            target=_answer_once, args=(listener, reply, is_reset), daemon=True
        )
        thread.start()
        try:
            yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        finally:
            thread.join(timeout=5)
