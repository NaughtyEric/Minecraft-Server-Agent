"""Validate and execute registered tools without exposing internal errors."""

import json
import logging
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from .registry import ToolRegistry

logger = logging.getLogger(__name__)


class OperationError(Exception):
    """A controlled failure whose message is safe to return to an operator."""


class ToolDispatcher:
    """Validate model input, apply an optional trusted policy, and invoke tools."""

    def __init__(self, registry: ToolRegistry,
                 authorize: Callable[[str, dict[str, Any]], bool] | None = None) -> None:
        self.registry = registry
        self.authorize = authorize

    def dispatch(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Return a JSON-serializable success or failure for one tool call."""
        tool = self.registry.get(name)
        if tool is None:
            return {"ok": False, "error": "Unknown tool"}
        try:
            validated = tool.arguments.model_validate(arguments)
        except ValidationError:
            return {"ok": False, "error": "Invalid tool arguments"}
        values = validated.model_dump(exclude_unset=True)
        try:
            if self.authorize is not None and not self.authorize(name, values):
                return {"ok": False, "error": "操作员拒绝了这次操作。"}
            result = tool.handler(**values)
            # Check now so a bad handler return does not break the entire loop.
            json.dumps(result, ensure_ascii=False, allow_nan=False)
            return {"ok": True, "result": result}
        except OperationError as exc:
            return {"ok": False, "error": str(exc)}
        except PermissionError:
            logger.warning("Access denied for %s", name)
            return {"ok": False, "error": "访问被拒绝，请检查文件类型和权限。"}
        except Exception:
            logger.exception("Tool execution failed: %s", name)
            return {"ok": False, "error": "Tool execution failed"}
