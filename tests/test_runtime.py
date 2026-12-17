"""Exercise complete model/tool exchanges without network access."""

import json
from unittest.mock import Mock

import pytest
from pydantic import Field

from app.agent.runtime import AgentRuntime
from app.tools.dispatcher import ToolDispatcher
from app.tools.registry import ToolRegistry
from app.tools.schema import ToolArguments, ToolDefinition


class AddArguments(ToolArguments):
    left: int
    right: int = Field(ge=0, le=10)


def call(call_id, name, arguments):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


@pytest.fixture(params=["simple", "langgraph"])
def setup_runtime(request):
    handler = Mock(side_effect=lambda left, right: left + right)
    registry = ToolRegistry()
    registry.register(ToolDefinition("add", "Add numbers", AddArguments, handler))
    client = Mock()
    agent = AgentRuntime(client, ToolDispatcher(registry), "system", max_steps=3, engine=request.param)
    return agent, client, handler, registry


def test_registry_schema_and_duplicate_registration(setup_runtime):
    agent, _, handler, registry = setup_runtime
    schema = agent.tools[0]["function"]
    assert schema["name"] == "add"
    assert schema["parameters"]["additionalProperties"] is False
    assert set(schema["parameters"]["required"]) == {"left", "right"}
    with pytest.raises(ValueError, match="already registered"):
        registry.register(ToolDefinition("add", "duplicate", AddArguments, handler))
    with pytest.raises(ValueError, match="Invalid tool name"):
        registry.register(ToolDefinition("bad name", "invalid", AddArguments, handler))


@pytest.mark.parametrize("arguments", [
    {}, {"left": 1, "right": 11}, {"left": 1, "right": -1},
    {"left": True, "right": 1}, {"left": "1", "right": 1},
    {"left": 1, "right": 1, "extra": 2},
])
def test_invalid_arguments_do_not_execute(setup_runtime, arguments):
    agent, _, handler, _ = setup_runtime
    assert not agent.dispatcher.dispatch("add", arguments)["ok"]
    handler.assert_not_called()


def test_unknown_denied_and_failed_tools_are_safe(setup_runtime):
    agent, _, handler, registry = setup_runtime
    assert agent.dispatcher.dispatch("missing", {}) == {"ok": False, "error": "Unknown tool"}
    denied = ToolDispatcher(registry, lambda name, args: False)
    assert not denied.dispatch("add", {"left": 1, "right": 2})["ok"]
    handler.assert_not_called()
    handler.side_effect = RuntimeError("secret internal detail")
    result = agent.dispatcher.dispatch("add", {"left": 1, "right": 2})
    assert result == {"ok": False, "error": "Tool execution failed"}
    handler.side_effect = None
    handler.return_value = object()
    assert not agent.dispatcher.dispatch("add", {"left": 1, "right": 2})["ok"]


def test_multiple_calls_errors_and_history_reach_model(setup_runtime):
    agent, client, handler, _ = setup_runtime
    first = {"role": "assistant", "tool_calls": [
        call("one", "add", '{"left": 2, "right": 3}'),
        call("two", "add", "invalid json"),
        call("three", "missing", "{}"),
    ]}
    captured = []

    def complete(messages, tools):
        captured.append([dict(message) for message in messages])
        return first if len(captured) == 1 else {"role": "assistant", "content": "5"}

    client.complete.side_effect = complete
    assert agent.ask("calculate") == "5"
    assert [message["role"] for message in captured[1]] == ["system", "user", "assistant", "tool", "tool", "tool"]
    assert [message["tool_call_id"] for message in captured[1][-3:]] == ["one", "two", "three"]
    assert json.loads(captured[1][-3]["content"]) == {"ok": True, "result": 5}
    assert all(not json.loads(message["content"])["ok"] for message in captured[1][-2:])
    handler.assert_called_once_with(left=2, right=3)
    client.complete.side_effect = None
    client.complete.return_value = {"role": "assistant", "content": "again"}
    assert agent.ask("next") == "again"
    assert agent.messages[-2]["content"] == "next"


def test_limit_and_client_failure_remove_incomplete_turn(setup_runtime):
    agent, client, _, _ = setup_runtime
    client.complete.return_value = {"role": "assistant", "tool_calls": [call("one", "missing", "{}") ]}
    with pytest.raises(RuntimeError, match="limit"):
        agent.ask("loop")
    assert client.complete.call_count == 3
    assert agent.messages == [{"role": "system", "content": "system"}]
    client.complete.side_effect = RuntimeError("offline")
    with pytest.raises(RuntimeError, match="offline"):
        agent.ask("retry")
    assert len(agent.messages) == 1


@pytest.mark.parametrize("value", [0, -1, True, 1.5])
def test_invalid_step_limit(setup_runtime, value):
    _, client, _, registry = setup_runtime
    with pytest.raises(ValueError):
        AgentRuntime(client, ToolDispatcher(registry), "system", value)


def test_rejects_empty_user_input(setup_runtime):
    agent, client, _, _ = setup_runtime
    with pytest.raises(ValueError):
        agent.ask("  ")
    client.complete.assert_not_called()
