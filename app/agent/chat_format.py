"""Wire format of the conversation with the chat model.

MinecraftAgent builds and reads every model-facing message through a ChatFormat
and otherwise treats messages as opaque. OpenAI Chat Completions is the default.
To target an API with different message shapes, write a class with the same four
methods and pass it to MinecraftAgent together with a client whose ``complete``
accepts and returns messages in that format.
"""

import json
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ToolCall:
    """One tool invocation requested by the model."""

    id: str
    name: str
    arguments: dict
    error: str = ""  # Set when the model's arguments could not be decoded.


class ChatFormat(Protocol):
    def message(self, role: str, text: str) -> dict:
        """Build a plain-text message; ``role`` is "system" or "user"."""

    def tool_definitions(self, tools: list[dict]) -> list[dict]:
        """Convert ``{"name", "description", "parameters"}`` entries to the API's tool schema."""

    def parse_reply(self, reply: dict) -> tuple[str | None, list[ToolCall]]:
        """Split the model's reply into its text and the tool calls it requests."""

    def tool_result_messages(self, results: list[tuple[ToolCall, dict]]) -> list[dict]:
        """Build the messages that report one round of tool results back to the model."""


class OpenAIChatFormat:
    """OpenAI Chat Completions message and tool shapes."""

    def message(self, role: str, text: str) -> dict:
        return {"role": role, "content": text}

    def tool_definitions(self, tools: list[dict]) -> list[dict]:
        return [{"type": "function", "function": tool} for tool in tools]

    def parse_reply(self, reply: dict) -> tuple[str | None, list[ToolCall]]:
        if (not isinstance(reply, dict) or reply.get("role", "assistant") != "assistant"
                or not isinstance(reply.get("content"), (str, type(None)))
                or not isinstance(reply.get("tool_calls") or [], list)):
            raise RuntimeError("Unexpected assistant message")
        calls = []
        for call in reply.get("tool_calls") or []:
            if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
                raise RuntimeError("Unexpected tool call")
            function = call.get("function", {})
            if not isinstance(function.get("name"), str) or not isinstance(call.get("id"), str):
                raise RuntimeError("Invalid tool call identifier")
            arguments, error = {}, ""
            try:
                decoded = json.loads(function.get("arguments"))
                if not isinstance(decoded, dict):
                    raise ValueError("Tool arguments must be an object")
                arguments = decoded
            except (ValueError, TypeError) as exc:
                error = str(exc)
            calls.append(ToolCall(call.get("id", ""), function.get("name", ""), arguments, error))
        return reply.get("content"), calls

    def tool_result_messages(self, results: list[tuple[ToolCall, dict]]) -> list[dict]:
        return [
            {
                "role": "tool",
                "tool_call_id": call.id,
                "content": json.dumps(result, ensure_ascii=False, separators=(",", ":")),
            }
            for call, result in results
        ]
