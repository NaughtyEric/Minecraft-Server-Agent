"""Bounded model and tool steps shared by the loop and LangGraph runners."""

import json
import math
import time
from collections.abc import Callable
from importlib.util import find_spec
from typing import Protocol, TypedDict
from uuid import uuid4

from .chat_format import ChatFormat, OpenAIChatFormat, ToolCall
from ..tools.dispatcher import ToolDispatcher


class LLMClient(Protocol):
    """The model interface used by the execution loop."""

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        """Return one assistant message for the current conversation."""


class TurnState(TypedDict):
    """Per-request graph data. No controller, credentials or authority in state."""

    task_id: str
    messages: list[dict]
    pending: list[ToolCall]
    answer: str
    phase: str
    rounds: int
    tool_count: int
    deadline: float


Progress = Callable[[str], None]


def resolve_engine(engine: str) -> str:
    """Choose the installed graph runner by default and honor explicit choices."""
    if engine not in ("auto", "simple", "langgraph"):
        raise ValueError("未知的助手运行方式。")
    if engine == "simple":
        return engine
    if find_spec("langgraph") and find_spec("langgraph.graph"):
        return "langgraph"
    if engine == "langgraph":
        raise ValueError("未安装 LangGraph，请选择基础循环或使用已打包的桌面版。")
    return "simple"


def _size(messages: list[dict]) -> int:
    return len(json.dumps(messages, ensure_ascii=False))


class AgentRuntime:
    """Run an isolated turn and commit its complete message sequence on success."""

    def __init__(self, client: LLMClient, dispatcher: ToolDispatcher,
                 system_prompt: str, max_steps: int = 6,
                 chat_format: ChatFormat | None = None, *, engine: str = "simple",
                 progress: Progress | None = None, max_tools: int = 12,
                 timeout: float = 300, graph_limit: int | None = None) -> None:
        for value in (max_steps, max_tools):
            if type(value) is not int or value < 1:
                raise ValueError("Execution limits must be positive integers")
        if graph_limit is not None and (type(graph_limit) is not int or graph_limit < 1):
            raise ValueError("Invalid graph limit")
        if timeout <= 0 or not math.isfinite(timeout):
            raise ValueError("Invalid time limit")
        self.client = client
        self.dispatcher = dispatcher
        self.max_steps, self.max_tools = max_steps, max_tools
        self.timeout = timeout
        self.graph_limit = graph_limit or (2 * max_steps + 4)
        self.chat_format = chat_format or OpenAIChatFormat()
        self.messages = [self.chat_format.message("system", system_prompt)]
        self._turns: list[tuple[int, int]] = []
        self.compact_tools = False
        self.progress = progress or (lambda _: None)
        self.engine = resolve_engine(engine)
        self._runner = self._loop
        if self.engine == "langgraph":
            from .graph import build_runner

            self._runner = build_runner(self)

    @property
    def tools(self) -> list[dict]:
        """Expose current registered tool definitions in the chosen wire format."""
        return self.chat_format.tool_definitions(self.dispatcher.registry.schemas())

    def _history(self) -> tuple[list[dict], list[tuple[int, int]]]:
        messages, turns = self.messages.copy(), self._turns.copy()
        if self.compact_tools and turns and turns[-1][0] > 2:
            count, _ = turns[-1]
            del messages[-count + 1:-1]
            turns[-1] = (2, _size(messages[-2:]))
        while len(turns) > 4 or sum(size for _, size in turns) > 12000:
            count, _ = turns.pop(0)
            del messages[1:1 + count]
        return messages, turns

    @staticmethod
    def _check_time(state: TurnState) -> None:
        if time.monotonic() >= state["deadline"]:
            raise TimeoutError("本次任务已超时，后续步骤已停止。")

    def prepare(self, state: TurnState) -> TurnState:
        """Begin a bounded turn with the compacted conversation."""
        self._check_time(state)
        self.progress("正在整理上下文")
        return {**state, "phase": "prepare"}

    def model(self, state: TurnState) -> TurnState:
        """Request one reply and reserve the whole tool batch before execution."""
        self._check_time(state)
        if state["rounds"] >= self.max_steps:
            raise RuntimeError("Agent exceeded the tool-call limit for one request")
        if _size(state["messages"]) > 32000:
            raise RuntimeError("本轮上下文过长，请缩小查询范围。")
        self.progress(f"正在等待模型 · 第 {state['rounds'] + 1} 轮")
        reply = self.client.complete(state["messages"], self.tools)
        self._check_time(state)
        text, calls = self.chat_format.parse_reply(reply)
        count = state["tool_count"] + len(calls)
        if count > self.max_tools:
            raise RuntimeError("Agent exceeded the tool-call limit for one request")
        return {**state, "phase": "model", "messages": [*state["messages"], reply],
                "rounds": state["rounds"] + 1, "pending": calls, "tool_count": count,
                "answer": "" if calls else text or "已完成。"}

    def execute_tools(self, state: TurnState) -> TurnState:
        """Preserve order, authorization and one result per call. Never retry writes."""
        results = []
        for index, call in enumerate(state["pending"], 1):
            self._check_time(state)
            self.progress(f"正在执行工具 · {index}/{len(state['pending'])}")
            result = ({"ok": False, "error": "Invalid tool arguments"} if call.error
                      else self.dispatcher.dispatch(call.name, call.arguments))
            results.append((call, result))
        messages = self.chat_format.tool_result_messages(results)
        return {**state, "phase": "tools", "messages": [*state["messages"], *messages], "pending": []}

    def _loop(self, state: TurnState) -> TurnState:
        state = self.prepare(state)
        while True:
            state = self.model(state)
            if not state["pending"]:
                return state
            state = self.execute_tools(state)

    def ask(self, user_text: str) -> str:
        """Keep failed turns out of history. Previously dispatched effects remain."""
        if not isinstance(user_text, str) or not user_text.strip():
            raise ValueError("user_text must be a non-empty string")
        if len(user_text) > 4000:
            raise ValueError("指令过长，最多 4000 个字符。")
        history, turns = self._history()
        count = len(history)
        history.append(self.chat_format.message("user", user_text))
        state: TurnState = {
            "task_id": uuid4().hex, "messages": history, "pending": [], "answer": "",
            "rounds": 0, "tool_count": 0, "phase": "start", "deadline": time.monotonic() + self.timeout,
        }
        try:
            completed = self._runner(state)
        except Exception:
            self.progress("任务中止")
            raise
        self.messages = completed["messages"]
        turns.append((len(self.messages) - count, _size(self.messages[count:])))
        self._turns = turns
        self.progress("任务完成")
        return completed["answer"]
