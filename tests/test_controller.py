import contextlib
import io
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from minecraft_server_agent.application.controller import MinecraftController
from minecraft_server_agent.interfaces import cli


READY_LINE = '[12:00:00] [Server thread/INFO]: Done (1.234s)! For help, type "help"'


class FakeServer:
    """Stands in for infrastructure.Server so no real process is spawned."""

    def __init__(self, command, directory, on_log, startup_lines=(READY_LINE,), exit_code=None, exits_on_stop=True):
        self.command = list(command)
        self.directory = directory
        self.on_log = on_log
        self.startup_lines = startup_lines
        self.exits_on_stop = exits_on_stop
        self.commands = []
        self.started = False
        self._exit_code = exit_code  # An int makes the process die during start().
        self._exited = threading.Event()

    @property
    def is_running(self):
        return self.started and not self._exited.is_set()

    @property
    def pid(self):
        return 4321 if self.started else None

    def start(self):
        self.started = True
        for line in self.startup_lines:
            self.on_log(line)
        if self._exit_code is not None:
            self._exited.set()

    def send_command(self, command):
        if not self.is_running:
            raise RuntimeError("Server is not running")
        self.commands.append(command)
        if command == "stop" and self.exits_on_stop:
            self._exit_code = 0
            self._exited.set()

    def stop(self):
        if self.is_running:
            self.send_command("stop")

    def exit(self, code):
        """Simulate the process ending on its own."""
        self._exit_code = code
        self._exited.set()

    def wait(self, timeout=None):
        # Bounded even without a timeout so a broken test fails instead of hanging.
        if not self._exited.wait(5 if timeout is None else timeout):
            raise TimeoutError("Fake server is still running")
        return self._exit_code


class FakeServerTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.jar = Path(directory.name) / "server.jar"
        self.jar.touch()
        self.servers = []
        self.fake_options = {}

        def create_server(command, directory, on_log):
            server = FakeServer(command, directory, on_log, **self.fake_options)
            self.servers.append(server)
            return server

        patcher = patch("minecraft_server_agent.application.controller.Server", create_server)
        patcher.start()
        self.addCleanup(patcher.stop)


class ControllerTests(FakeServerTestCase):
    def setUp(self):
        super().setUp()
        self.controller = MinecraftController(self.jar, java="java21", memory="4G")

    def test_start_waits_for_ready_log_and_reports_running(self):
        status = self.controller.start(timeout=5)

        server = self.servers[0]
        self.assertEqual(server.command, ["java21", "-Xmx4G", "-jar", "server.jar", "nogui"])
        self.assertEqual(server.directory, self.jar.resolve().parent)
        self.assertEqual(status, {"state": "running", "pid": 4321, "jar": str(self.jar.resolve())})

    def test_start_reports_exit_during_startup(self):
        self.fake_options = {"startup_lines": ("Error: Unable to access jarfile",), "exit_code": 1}

        with self.assertRaisesRegex(RuntimeError, "exit code 1"):
            self.controller.start(timeout=5)
        self.assertEqual(self.controller.status()["state"], "stopped")

    def test_start_timeout_sends_stop(self):
        self.fake_options = {"startup_lines": ()}

        with self.assertRaisesRegex(TimeoutError, "did not become ready"):
            self.controller.start(timeout=0.1)
        self.assertEqual(self.servers[0].commands, ["stop"])
        self.assertEqual(self.controller.status()["state"], "stopped")

    def test_start_while_running_is_rejected(self):
        self.controller.start(timeout=5)

        with self.assertRaisesRegex(RuntimeError, "already running"):
            self.controller.start(timeout=5)
        self.assertEqual(len(self.servers), 1)

    def test_restart_after_stop_spawns_a_new_process(self):
        self.controller.start(timeout=5)
        self.controller.stop(timeout=5)
        self.controller.start(timeout=5)

        self.assertEqual(len(self.servers), 2)
        self.assertEqual(self.controller.status()["state"], "running")

    def test_stop_reports_exit_code(self):
        self.assertEqual(self.controller.stop(), {"outcome": "already_stopped"})
        self.controller.start(timeout=5)

        self.assertEqual(self.controller.stop(timeout=5), {"outcome": "stopped", "exit_code": 0})
        self.assertEqual(self.controller.stop(), {"outcome": "already_stopped"})
        self.assertEqual(self.controller.status(), {"state": "stopped", "pid": None, "jar": str(self.jar.resolve())})

    def test_stop_reports_server_that_has_not_exited(self):
        self.fake_options = {"exits_on_stop": False}
        self.controller.start(timeout=5)

        self.assertEqual(
            self.controller.stop(timeout=0.05), {"outcome": "still_running", "waited_seconds": 0.05}
        )
        self.assertEqual(self.servers[0].commands, ["stop"])
        self.assertEqual(self.controller.status()["state"], "running")

    def test_send_command_validates_then_forwards(self):
        self.controller.start(timeout=5)

        for invalid in ("", "   ", "one\ntwo", "tab\there", None):
            with self.subTest(command=invalid), self.assertRaises(ValueError):
                self.controller.send_command(invalid)
        self.controller.send_command("  say hello  ")
        self.controller.send_command("x" * 2000)
        self.assertEqual(self.servers[0].commands, ["say hello", "x" * 2000])

    def test_send_command_requires_running_server(self):
        with self.assertRaisesRegex(RuntimeError, "not running"):
            self.controller.send_command("say hello")

    def test_launch_does_not_wait_for_ready_log(self):
        self.fake_options = {"startup_lines": ()}

        self.controller.launch()
        self.assertEqual(self.controller.status()["state"], "running")
        self.controller.request_stop()
        self.assertEqual(self.controller.wait(), 0)


class ConsoleModeTests(FakeServerTestCase):
    def run_console(self, typed):
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch.object(sys, "argv", ["minecraft-server-agent", str(self.jar), "--memory", "3G"]),
            patch.object(sys, "stdin", io.StringIO(typed)),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
            self.assertRaises(SystemExit) as exit_info,
        ):
            cli.main()
        return exit_info.exception.code, stdout.getvalue(), stderr.getvalue()

    def test_console_commands_go_through_controller(self):
        code, stdout, stderr = self.run_console("say hi\n\nbad\tcommand\nstop\nnever sent\n")

        server = self.servers[0]
        self.assertEqual(code, 0)
        self.assertEqual(server.command, ["java", "-Xmx3G", "-jar", "server.jar", "nogui"])
        self.assertEqual(server.commands, ["say hi", "stop"])
        self.assertIn(READY_LINE, stdout)
        self.assertIn("Command rejected: Command contains control characters", stderr)

    def test_end_of_input_stops_server(self):
        code, _, _ = self.run_console("say hi\n")

        self.assertEqual(code, 0)
        self.assertEqual(self.servers[0].commands, ["say hi", "stop"])


if __name__ == "__main__":
    unittest.main()
