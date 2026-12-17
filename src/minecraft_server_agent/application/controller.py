"""Manage a trusted server process and serialize operator actions."""

import re
import threading
import time
from collections import deque
from pathlib import Path

from ..infrastructure.server_process import Server
from ..infrastructure.storage import ServerStorage, read_tail


class MinecraftController:
    """Own the configured server, its recent console output and action lock."""

    def __init__(self, jar: Path, java: str = "java", memory: str = "2G", on_log=None):
        self.jar = jar.resolve()
        if not self.jar.is_file():
            raise FileNotFoundError(f"Server JAR does not exist: {self.jar}")
        self.java = java
        self.memory = memory
        self.on_log = on_log or (lambda line: None)
        self.server: Server | None = None
        self.storage = ServerStorage(self.jar.parent)
        self.actions = threading.Lock()
        self._players_ready = threading.Event()
        self._players: dict[str, object] = {}
        self._ready = threading.Event()
        self._logs: deque[str] = deque(maxlen=1000)
        self._lock = threading.Lock()

    @property
    def log_path(self) -> Path:
        """Return the expected latest log location for display."""
        return self.jar.parent / "logs" / "latest.log"

    def _on_log(self, line: str) -> None:
        with self._lock:
            self._logs.append(line[:2048])
        players = re.search(r"\[Server thread/INFO\]: There are (\d+) of a max of (\d+) players online:\s*(.*)$", line)
        if players:
            names = [part.strip() for part in players[3].split(",") if part.strip()]
            self._players = {"online": int(players[1]), "max": int(players[2]), "players": names[:100]}
            self._players_ready.set()
        if "Done (" in line and "For help" in line:
            self._ready.set()
        self.on_log(line)

    def status(self) -> dict[str, object]:
        """Report process state to the local application."""
        server = self.server
        running = server is not None and server.is_running
        return {
            "state": "running" if running else "stopped",
            "pid": server.pid if running else None,
            "jar": str(self.jar),
        }

    def launch(self) -> None:
        """Spawn the server process and return without waiting for it to become ready."""
        self.storage.check_ready()
        if self.server is not None:
            if self.server.is_running:
                raise RuntimeError("Server is already running")
            self.server.wait()

        self._ready.clear()
        with self._lock:
            self._logs.clear()
        server = Server(
            [self.java, f"-Xmx{self.memory}", "-jar", self.jar.name, "nogui"],
            self.jar.parent,
            self._on_log,
        )
        server.start()
        # Assigned only after a successful spawn, so self.server is always a started process.
        self.server = server

    def start(self, timeout: float = 180) -> dict[str, object]:
        """Launch the server and wait until Minecraft logs that it is ready."""
        self.launch()
        server = self.server
        assert server is not None
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._ready.wait(0.25):
                return self.status()
            if not server.is_running:
                code = server.wait()
                raise RuntimeError(f"Server exited during startup (exit code {code})")

        server.stop()
        try:
            server.wait(timeout=15)
        except TimeoutError:
            pass
        raise TimeoutError(f"Server did not become ready within {timeout:g} seconds")

    def send_command(self, command: str) -> str:
        """Write a single validated line to the trusted local console."""
        if not isinstance(command, str) or not command.strip():
            raise ValueError("Command must not be empty")
        if "\n" in command or "\r" in command:
            raise ValueError("Command must be a single line")
        if any(ord(character) < 32 for character in command):
            raise ValueError("Command contains control characters")
        if self.server is None:
            raise RuntimeError("Server is not running")
        self.server.send_command(command.strip())
        return "Command sent to the server console."

    def players(self) -> dict[str, object]:
        """Wait briefly for Minecraft's list response instead of guessing from logs."""
        self._players_ready.clear()
        self.send_command("list")
        if not self._players_ready.wait(3):
            return {"sent": "list", "response": "未收到可解析的在线名单，请检查日志。"}
        return self._players

    def request_stop(self) -> None:
        """Send Minecraft's stop command without waiting for the process to exit."""
        if self.server is not None:
            self.server.stop()

    def wait(self) -> int:
        """Block until the server process exits and return its exit code."""
        if self.server is None:
            raise RuntimeError("Server has not been started")
        return self.server.wait()

    def stop(self, timeout: float = 120) -> dict[str, object]:
        """Send Minecraft's stop command and wait up to ``timeout`` seconds for the exit.

        The returned ``outcome`` is "already_stopped", "stopped" (with ``exit_code``) or
        "still_running" (with ``waited_seconds``; the command was sent but the process
        has not exited yet).
        """
        server = self.server
        if server is None:
            return {"outcome": "already_stopped"}
        if not server.is_running:
            server.wait()
            return {"outcome": "already_stopped"}
        server.stop()
        try:
            code = server.wait(timeout=timeout)
        except TimeoutError:
            return {"outcome": "still_running", "waited_seconds": timeout}
        return {"outcome": "stopped", "exit_code": code}

    def recent_logs(self, lines: int = 30) -> str:
        """Prefer the current process buffer and fall back to the bounded log tail."""
        if not 1 <= lines <= 100:
            raise ValueError("lines must be between 1 and 100")
        return self.diagnostic_logs(lines)

    def diagnostic_logs(self, lines: int = 1000) -> str:
        """Include older causes that may precede a long stack trace."""
        if not 1 <= lines <= 1000:
            raise ValueError("lines must be between 1 and 1000")
        with self._lock:
            content = list(self._logs)[-lines:]
        if content:
            return "\n".join(content)
        try:
            return read_tail(self.jar.parent, lines) or "Log file is empty."
        except FileNotFoundError:
            return "No server log is available yet."
