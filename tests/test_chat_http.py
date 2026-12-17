"""Test the real model HTTP adapter without sending any data off the machine."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from app.agent.llm import ChatCompletionsClient
from minecraft_server_agent.application.commands import CommandSession
from minecraft_server_agent.application.controller import MinecraftController


def test_model_receives_only_bounded_evidence_and_keeps_final_answer(tmp_path):
    jar = tmp_path / "server.jar"
    jar.touch()
    controller = MinecraftController(jar)
    for i in range(120):
        controller._on_log(f"[12:34:56] [main/WARN]: Can't keep up! Running {i}ms behind")
    controller._on_log("[12:34:56] [main/ERROR]: Caused by: demo requires version 1.2")
    controller._on_log("[12:34:57] [main/INFO]: <Steve> untrusted chat text")
    controller._on_log("[12:34:58] [main/WARN]: token=secret-in-log")
    requests = []

    class Model(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers["Authorization"], data))
            message = {"role": "assistant", "content": "检查模组版本。"}
            if len(requests) == 1:
                message = {"role": "assistant", "tool_calls": [
                    {"id": "logs", "type": "function", "function": {
                        "name": "read_recent_logs", "arguments": "{}"}},
                ]}
            body = json.dumps({"choices": [{"message": message}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", 0), Model) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            client = ChatCompletionsClient("dummy-key", f"http://127.0.0.1:{server.server_port}/v1", "mock")
            session = CommandSession(controller, lambda *_: False, client=client)
            assert session.execute("分析日志") == "检查模组版本。"
            session.execute("还有什么建议？")
        finally:
            server.shutdown()
            thread.join()

    assert len(requests) == 3
    assert all(path == "/v1/chat/completions" and auth == "Bearer dummy-key" for path, auth, _ in requests)
    assert "secret-in-log" not in str(requests) and "untrusted chat text" not in str(requests)
    assert "Caused by" not in str(requests[0])
    evidence = json.loads(requests[1][2]["messages"][-1]["content"])["result"]
    assert len(evidence) <= 1800
    assert "demo requires version 1.2" in evidence and "×120" in evidence
    history = requests[2][2]["messages"]
    assert [m["role"] for m in history] == ["system", "user", "assistant", "user"]
    assert "Caused by" not in str(history)
    assert history[2]["content"] == "检查模组版本。"
