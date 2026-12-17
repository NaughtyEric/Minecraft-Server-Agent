"""Regression checks for the graph's real conditional execution and limits."""

from unittest.mock import Mock

import pytest

from app.agent.runtime import AgentRuntime, resolve_engine
from app.tools.dispatcher import ToolDispatcher
from app.tools.registry import ToolRegistry
from minecraft_server_agent.application.agent import MinecraftAgent
from minecraft_server_agent.application.commands import CommandSession
from minecraft_server_agent.application.controller import MinecraftController


def test_graph_and_loop_deliver_identical_tool_results_and_compact_requests(tmp_path):
    jar = tmp_path / "server.jar"
    jar.touch()
    controller = MinecraftController(jar)
    controller._on_log("[12:00:00] [main/ERROR]: Caused by: missing mod")
    transcripts = []
    for engine in ("simple", "langgraph"):
        progress, requests = [], []
        client = Mock()
        confirm = Mock(return_value=False)

        def model(messages, schemas):
            requests.append((messages.copy(), schemas))
            if len(requests) != 1:
                return {"role": "assistant", "content": "ok"}
            return {"role": "assistant", "tool_calls": [
                {"id": str(i), "function": {"name": name, "arguments": "{}"}}
                for i, name in enumerate(("read_recent_logs", "start_server", "unknown"))]}

        client.complete.side_effect = model
        agent = MinecraftAgent(client, controller, confirm, engine=engine, progress=progress.append)
        assert agent.engine == engine
        assert agent.ask("diagnose") == agent.ask("next") == "ok"
        assert len(requests) == 3
        assert "missing mod" in str(requests[1]) and "missing mod" not in str(requests[2])
        confirm.assert_called_once_with("start_server", {})
        assert controller.server is None
        assert progress[0] == "正在整理上下文" and "工具" in progress[2] and progress[-1] == "任务完成"
        transcripts.append(requests)
    assert transcripts[0] == transcripts[1]


def test_graph_limit_does_not_commit_partial_turn():
    client = Mock()
    client.complete.return_value = {"role": "assistant", "tool_calls": [
        {"id": "1", "function": {"name": "unknown", "arguments": "{}"}}]}
    agent = AgentRuntime(client, ToolDispatcher(ToolRegistry()), "system", engine="langgraph", graph_limit=3)
    with pytest.raises(RuntimeError, match="Graph step limit"):
        agent.ask("loop")
    assert client.complete.call_count == 1
    assert len(agent.messages) == 1


@pytest.mark.parametrize("engine", ["langgraph", "simple"])
def test_timeout_stops_future_calls(monkeypatch, engine):
    now = [1.0]
    monkeypatch.setattr("app.agent.runtime.time", Mock(monotonic=lambda: now[0]))

    def late_reply(*args):
        now[0] += 10
        return {"role": "assistant", "tool_calls": [
            {"id": "1", "function": {"name": "write", "arguments": "{}"}}]}

    dispatch = ToolDispatcher(ToolRegistry())
    dispatch.dispatch = Mock()
    agent = AgentRuntime(Mock(complete=late_reply), dispatch, "system", engine=engine, timeout=5)
    with pytest.raises(TimeoutError):
        agent.ask("write")
    dispatch.dispatch.assert_not_called()
    assert len(agent.messages) == 1


def test_auto_selection_and_direct_command(tmp_path, monkeypatch):
    jar = tmp_path / "server.jar"
    jar.touch()
    client = Mock()
    session = CommandSession(MinecraftController(jar), lambda *_: False, client=client)
    assert session.agent.engine == "langgraph"
    assert session.execute("/status") == "已停止"
    client.complete.assert_not_called()
    monkeypatch.setattr("app.agent.runtime.find_spec", lambda _: None)
    assert resolve_engine("auto") == "simple"
    with pytest.raises(ValueError):
        resolve_engine("langgraph")
