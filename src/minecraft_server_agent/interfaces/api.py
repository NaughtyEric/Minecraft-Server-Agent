"""Optional authenticated loopback JSON API for local bot integrations."""

import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ..application.controller import MinecraftController
from ..application.operations import Actor, ServerDispatcher

READ = {"/v1/status": "server_status", "/v1/logs": "read_recent_logs", "/v1/mods": "list_mods",
        "/v1/players": "players"}
CONTROL = {"/v1/start": "start_server", "/v1/stop": "stop_server",
           "/v1/save": "send_server_command", "/v1/say": "send_server_command"}


class _LocalServer(ThreadingHTTPServer):
    daemon_threads = False
    request_queue_size = 8

    def __init__(self, address: tuple[str, int], handler: type[BaseHTTPRequestHandler]):
        self._slots = threading.BoundedSemaphore(8)
        super().__init__(address, handler)

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(5)
        return connection, address

    def process_request(self, request, client_address) -> None:
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


class LocalAPI:
    """Own the socket, authenticated dispatcher and graceful server shutdown."""

    def __init__(self, controller: MinecraftController, port: int, token: str, control: bool = False):
        if (not 0 <= port <= 65535 or len(token) < 32 or not token.isascii()
                or not token.isprintable() or " " in token):
            raise ValueError("请设置有效端口和至少 32 位无空格 ASCII 环境变量 MCAGENT_TOKEN。")
        dispatcher = ServerDispatcher(controller, Actor.BOT if control else Actor.OBSERVER,
                                      lambda *_: False)
        self.closed = threading.Event()
        closing = self.closed

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                # Request lines are untrusted and may include misplaced credentials.
                return

            def respond(self, code: int, data: dict) -> None:
                payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(payload)

            def deny(self, code: int, message: str) -> None:
                self.respond(code, {"ok": False, "error": message})

            def do_GET(self) -> None:
                auth = self.headers.get_all("Authorization", [])
                if (len(auth) != 1 or not auth[0].isascii()
                        or not hmac.compare_digest(auth[0], "Bearer " + token)):
                    return self.deny(401, "Unauthorized")
                if "Origin" in self.headers or "Transfer-Encoding" in self.headers:
                    return self.deny(403, "Forbidden")
                post = self.command == "POST"
                tool = (CONTROL if post else READ).get(self.path)
                if not tool:
                    return self.deny(404, "Unknown endpoint")
                if post and not control:
                    return self.deny(403, "Read only")
                try:
                    lengths = self.headers.get_all("Content-Length", ["0"])
                    if len(lengths) != 1 or not lengths[0].isdigit():
                        raise ValueError
                    size = int(lengths[0])
                    if size > 4096 or (size and not post):
                        raise ValueError
                    if size and self.headers.get_content_type() != "application/json":
                        return self.deny(415, "Expected application/json")
                    body = self.rfile.read(size)
                    if len(body) != size:
                        raise ValueError
                    data = json.loads(body.decode("utf-8")) if body else {}
                    args = {}
                    if self.path == "/v1/say":
                        if (not isinstance(data, dict) or set(data) != {"message"}
                                or not isinstance(data["message"], str)):
                            raise ValueError
                        args = {"command": "say " + data["message"]}
                    elif data != {}:
                        raise ValueError
                    elif self.path == "/v1/save":
                        args = {"command": "save-all flush"}
                except (ValueError, RecursionError, OSError):
                    return self.deny(400, "Invalid request")
                if closing.is_set():
                    return self.deny(503, "Closing")
                result = dispatcher.dispatch(tool, args)
                code = 200 if result["ok"] else 400 if result["error"] == "Invalid tool arguments" else 409
                self.respond(code, result)

            do_POST = do_GET

        self.server = _LocalServer(("127.0.0.1", port), Handler)
        self.port = self.server.server_port
        self._thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1},
                                        name="minecraft-local-api", daemon=True)

    def start(self) -> None:
        """Start listening in a background thread."""
        self._thread.start()

    def close(self) -> None:
        """Stop accepting requests and wait for in-flight operations."""
        if not self.closed.is_set():
            self.closed.set()
            if self._thread.is_alive():
                self.server.shutdown()
                self._thread.join()
            self.server.server_close()
