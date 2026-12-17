import json
from io import BytesIO
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from minecraft_server_agent.application.agent import MinecraftAgent
from app.agent.chat_format import ToolCall
from app.agent.llm import ChatCompletionsClient
from app.config.settings import load_api_config


class ApiConfigTests(unittest.TestCase):
    def test_loads_key_value_config_without_logging_secret(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "agent-api.txt"
            path.write_text('api_key="secret-value"\nbase_url="https://example.test/v1",\n', encoding="utf-8")
            key, url = load_api_config(path)
        self.assertEqual(key, "secret-value")
        self.assertEqual(url, "https://example.test/v1")

    def test_rejects_url_with_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "agent-api.txt"
            path.write_text("api_key=secret\nbase_url=https://user:pass@example.test/v1\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must not contain credentials"):
                load_api_config(path)

    def test_chat_request_uses_agent_user_agent(self):
        payload = json.dumps({"choices": [{"message": {"content": "OK"}}]}).encode()
        client = ChatCompletionsClient("not-printed", "https://example.test/v1", "gpt-6-luna")
        with patch("app.agent.llm.urllib.request.urlopen", return_value=BytesIO(payload)) as open_url:
            reply = client.complete([{"role": "user", "content": "test"}], [])

        request = open_url.call_args.args[0]
        self.assertEqual(reply["content"], "OK")
        self.assertEqual(request.get_header("User-agent"), "MinecraftServerAgent/0.1")
        self.assertNotIn("tools", json.loads(request.data))

    def test_chat_request_includes_tools_when_present(self):
        payload = json.dumps({"choices": [{"message": {"content": "OK"}}]}).encode()
        client = ChatCompletionsClient("secret", "https://example.test/v1", "model")
        tools = [{"type": "function", "function": {"name": "example"}}]
        with patch("app.agent.llm.urllib.request.urlopen", return_value=BytesIO(payload)) as open_url:
            client.complete([], tools)
        request_body = json.loads(open_url.call_args.args[0].data)
        self.assertEqual(request_body["tools"], tools)
        self.assertEqual(request_body["tool_choice"], "auto")

    def test_rejects_invalid_configuration_and_unexpected_response(self):
        with self.assertRaises(ValueError):
            ChatCompletionsClient("secret", "https://user:pass@example.test/v1", "model")
        client = ChatCompletionsClient("secret", "https://example.test/v1", "model")
        with patch("app.agent.llm.urllib.request.urlopen", return_value=BytesIO(b'{"choices":[]}')):
            with self.assertRaisesRegex(RuntimeError, "unexpected response"):
                client.complete([], [])


class AgentTests(unittest.TestCase):
    def test_read_only_tool_dispatch(self):
        client = Mock()
        client.complete.side_effect = [
            {"role": "assistant", "tool_calls": [{
                "id": "call-1",
                "function": {"name": "server_status", "arguments": "{}"},
            }]},
            {"role": "assistant", "content": "服务器已停止。"},
        ]
        controller = Mock()
        controller.status.return_value = {"state": "stopped"}
        agent = MinecraftAgent(client, controller, confirm=lambda *_: self.fail("read-only tool prompted"))

        self.assertEqual(agent.ask("检查状态"), "服务器已停止。")
        controller.status.assert_called_once_with()
        self.assertEqual(agent.messages[-2]["role"], "tool")

    def test_declined_mutating_tool_is_not_dispatched(self):
        client = Mock()
        client.complete.side_effect = [
            {"role": "assistant", "tool_calls": [{
                "id": "call-2",
                "function": {"name": "stop_server", "arguments": "{}"},
            }]},
            {"role": "assistant", "content": "操作已取消。"},
        ]
        controller = Mock()
        agent = MinecraftAgent(client, controller, confirm=lambda *_: False)

        self.assertEqual(agent.ask("关闭服务器"), "操作已取消。")
        controller.stop.assert_not_called()

    def run_single_tool_call(self, name, arguments):
        client = Mock()
        client.complete.side_effect = [
            {"role": "assistant", "tool_calls": [{
                "id": "call-3",
                "function": {"name": name, "arguments": arguments},
            }]},
            {"role": "assistant", "content": "完成。"},
        ]
        controller = Mock()
        controller.status.return_value = {"state": "stopped"}
        controller.stop.return_value = {"outcome": "stopped", "exit_code": 0}
        agent = MinecraftAgent(client, controller, confirm=lambda *_: True)
        agent.ask("执行")
        return client, controller, agent.messages[-2]

    def test_stop_outcome_reaches_model_as_structured_data(self):
        _, controller, tool_message = self.run_single_tool_call("stop_server", "{}")

        controller.stop.assert_called_once_with()
        self.assertEqual(
            json.loads(tool_message["content"]),
            {"ok": True, "result": {"outcome": "stopped", "exit_code": 0}},
        )

    def test_default_format_is_openai_chat_completions(self):
        client, _, tool_message = self.run_single_tool_call("server_status", "{}")

        messages, tools = client.complete.call_args.args
        self.assertEqual([message["role"] for message in messages[:2]], ["system", "user"])
        self.assertEqual({tool["type"] for tool in tools}, {"function"})
        self.assertIn("send_server_command", [tool["function"]["name"] for tool in tools])
        self.assertEqual(tool_message["tool_call_id"], "call-3")

    def test_overlong_agent_command_does_not_reach_controller(self):
        _, controller, tool_message = self.run_single_tool_call(
            "send_server_command", json.dumps({"command": "x" * 501})
        )

        controller.send_command.assert_not_called()
        self.assertFalse(json.loads(tool_message["content"])["ok"])

    def test_malformed_tool_arguments_are_reported_to_model(self):
        _, controller, tool_message = self.run_single_tool_call("stop_server", "{not json")

        controller.stop.assert_not_called()
        self.assertFalse(json.loads(tool_message["content"])["ok"])

    def test_custom_chat_format_replaces_message_shapes(self):
        class BlockFormat:
            def message(self, role, text):
                return {"from": role, "text": text}

            def tool_definitions(self, tools):
                return [tool["name"] for tool in tools]

            def parse_reply(self, reply):
                calls = [ToolCall(call["id"], call["tool"], call["input"]) for call in reply.get("calls", [])]
                return reply.get("text"), calls

            def tool_result_messages(self, results):
                return [{"from": "tools", "results": [{"id": call.id, "output": result} for call, result in results]}]

        client = Mock()
        client.complete.side_effect = [
            {"from": "model", "calls": [
                {"id": "a", "tool": "server_status", "input": {}},
                {"id": "b", "tool": "read_recent_logs", "input": {"lines": 5}},
            ]},
            {"from": "model", "text": "服务器已停止。"},
        ]
        controller = Mock()
        controller.status.return_value = {"state": "stopped"}
        controller.recent_logs.return_value = "log line"
        agent = MinecraftAgent(client, controller, confirm=lambda *_: True, chat_format=BlockFormat())

        self.assertEqual(agent.ask("检查状态"), "服务器已停止。")
        controller.recent_logs.assert_called_once_with(5)
        self.assertIn("stop_server", client.complete.call_args.args[1])
        self.assertEqual(agent.messages[1], {"from": "user", "text": "检查状态"})
        self.assertEqual(agent.messages[3], {"from": "tools", "results": [
            {"id": "a", "output": {"ok": True, "result": {"state": "stopped"}}},
            {"id": "b", "output": {"ok": True, "result": "log line"}},
        ]})


if __name__ == "__main__":
    unittest.main()
