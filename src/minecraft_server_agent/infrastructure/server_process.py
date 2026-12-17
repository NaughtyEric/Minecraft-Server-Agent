"""Subprocess adapter for a Minecraft server console."""

import os
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from pathlib import Path


class Server:
    """Manage one server process and forward its combined output line by line."""

    def __init__(self, command: Sequence[str], directory: Path, on_log: Callable[[str], None]):
        self.command = list(command)
        self.directory = directory
        self.on_log = on_log
        self.process: subprocess.Popen[str] | None = None
        self._reader: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    @property
    def pid(self) -> int | None:
        return self.process.pid if self.process is not None else None

    def start(self) -> None:
        if self.process is not None:
            raise RuntimeError("Server has already been started")
        env = {key: value for key, value in os.environ.items()
               if key.upper() not in {"MCAGENT_TOKEN", "OPENAI_API_KEY"}}
        if getattr(sys, "frozen", False):
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        self.process = subprocess.Popen(
            self.command, cwd=self.directory, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace", bufsize=1,
            env=env,
            # Keep Ctrl+C in the agent so it can request a graceful save/stop.
            creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
                           if os.name == "nt" else 0),
            start_new_session=os.name != "nt",
        )
        self._reader = threading.Thread(target=self._read_output, daemon=True)
        self._reader.start()

    def _read_output(self) -> None:
        assert self.process is not None and self.process.stdout is not None
        for line in self.process.stdout:
            self.on_log(line.rstrip("\r\n"))

    def send_command(self, command: str) -> None:
        if self.process is None or self.process.poll() is not None or self.process.stdin is None:
            raise RuntimeError("Server is not running")
        if "\n" in command or "\r" in command:
            raise ValueError("Command must be a single line")
        self.process.stdin.write(command + "\n")
        self.process.stdin.flush()

    def stop(self) -> None:
        if self.is_running:
            try:
                self.send_command("stop")
            except (BrokenPipeError, OSError, RuntimeError):
                pass

    def wait(self, timeout: float | None = None) -> int:
        """Wait for the process to exit, release its pipes and return the exit code.

        Raises TimeoutError if the process is still running after ``timeout`` seconds.
        """
        if self.process is None:
            raise RuntimeError("Server has not been started")
        try:
            code = self.process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            raise TimeoutError(f"Server did not exit within {timeout:g} seconds") from None
        if self._reader is not None:
            self._reader.join()
        if self.process.stdin is not None:
            self.process.stdin.close()
        if self.process.stdout is not None:
            self.process.stdout.close()
        return code
