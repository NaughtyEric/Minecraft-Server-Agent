import sys
import tempfile
import threading
import unittest
from pathlib import Path

from minecraft_server_agent.infrastructure.server_process import Server


class ServerTests(unittest.TestCase):
    def test_streams_stdout_and_stderr_before_exit(self):
        lines = []
        received = threading.Event()

        def on_log(line):
            lines.append(line)
            if len(lines) == 2:
                received.set()

        script = "import sys; print('ready', flush=True); print('warning', file=sys.stderr, flush=True); input()"
        with tempfile.TemporaryDirectory() as directory:
            server = Server([sys.executable, "-u", "-c", script], Path(directory), on_log)
            server.start()
            try:
                self.assertTrue(received.wait(5), "Output was not delivered while the server was running")
                self.assertTrue(server.is_running)
            finally:
                server.stop()
                server.wait()
        self.assertEqual(lines, ["ready", "warning"])

    def test_output_command_and_graceful_stop(self):
        lines = []
        script = (
            "import sys\n"
            "print('ready', flush=True)\n"
            "for line in sys.stdin:\n"
            " print('received: ' + line.strip(), flush=True)\n"
            " if line.strip() == 'stop': break\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            server = Server([sys.executable, "-u", "-c", script], Path(directory), lines.append)
            server.start()
            server.send_command("say hello")
            server.stop()
            self.assertEqual(server.wait(), 0)
        self.assertEqual(lines, ["ready", "received: say hello", "received: stop"])

    def test_rejects_multiline_command(self):
        with tempfile.TemporaryDirectory() as directory:
            server = Server([sys.executable, "-c", "input()"], Path(directory), lambda _: None)
            server.start()
            with self.assertRaises(ValueError):
                server.send_command("one\ntwo")
            server.stop()
            server.wait()

    def test_reports_running_state_and_wait_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            server = Server([sys.executable, "-c", "input()"], Path(directory), lambda _: None)
            self.assertFalse(server.is_running)
            self.assertIsNone(server.pid)
            server.start()
            try:
                self.assertTrue(server.is_running)
                self.assertIsInstance(server.pid, int)
                with self.assertRaises(TimeoutError):
                    server.wait(timeout=0.05)
                self.assertTrue(server.is_running)
            finally:
                server.stop()
                code = server.wait(timeout=10)
            self.assertEqual(code, 0)
            self.assertFalse(server.is_running)


if __name__ == "__main__":
    unittest.main()
