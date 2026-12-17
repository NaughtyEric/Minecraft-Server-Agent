"""Explicit registry of tools available to the model."""

import re
from typing import Any

from .schema import ToolDefinition


class ToolRegistry:
    """Store registered tools and expose their input schemas."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        """Register a uniquely named tool."""
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", tool.name):
            raise ValueError("Invalid tool name")
        if tool.name in self._tools:
            raise ValueError(f"Tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> ToolDefinition | None:
        """Return a registered tool, or None if it is unknown."""
        return self._tools.get(name)

    def schemas(self) -> list[dict[str, Any]]:
        """Return fresh model-facing definitions in registration order."""
        return [tool.schema() for tool in self._tools.values()]
