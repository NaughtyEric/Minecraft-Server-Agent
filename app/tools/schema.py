"""A tool's input model is the single source for schema and validation."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict


class ToolArguments(BaseModel):
    """Base class for strict tool arguments; undeclared inputs are forbidden."""

    model_config = ConfigDict(extra="forbid", strict=True)


@dataclass(frozen=True)
class ToolDefinition:
    """A named, explicitly registered operation and its input contract."""

    name: str
    description: str
    arguments: type[ToolArguments]
    handler: Callable[..., Any]

    def schema(self) -> dict[str, Any]:
        """Generate a function schema compatible with OpenAI Chat Completions."""
        return {"name": self.name, "description": self.description,
                "parameters": self.arguments.model_json_schema()}
