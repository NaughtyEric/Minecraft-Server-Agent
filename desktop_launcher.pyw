"""Windowed entry point used by the Windows release and local source checkouts."""

import sys


def smoke_test() -> None:
    """Verify the frozen Tk and LangGraph dependencies without contacting a server."""
    import tkinter as tk
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from minecraft_server_agent.interfaces.desktop import ServerWindow
    from minecraft_server_agent.interfaces.display import enable_dpi_awareness

    class Probe:
        def complete(self, messages, tools):
            if messages[-1]["role"] == "tool":
                if "stopped" not in messages[-1]["content"]:
                    raise RuntimeError("Unexpected server status")
                return {"role": "assistant", "content": "ok"}
            return {"role": "assistant", "tool_calls": [
                {"id": "test", "function": {"name": "server_status", "arguments": "{}"}}]}

    with TemporaryDirectory() as directory:
        enable_dpi_awareness()
        root = tk.Tk()
        root.withdraw()
        jar = Path(directory) / "server.jar"
        jar.touch()
        window = ServerWindow(root, jar, java=sys.executable, client=Probe(), path=jar.with_suffix(".json"))
        if not window.session or window.session.agent.engine != "langgraph":
            raise RuntimeError("LangGraph could not be loaded")
        if window.session.execute("status") != "ok":
            raise RuntimeError("Graph routing failed")
        root.destroy()


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        try:
            smoke_test()
        except Exception:
            import traceback
            from pathlib import Path
            import tempfile

            Path(tempfile.gettempdir(), "mcagent-self-test.log").write_text(traceback.format_exc(), encoding="utf-8")
            raise SystemExit(1)
    else:
        from minecraft_server_agent.interfaces.desktop import main

        main()
