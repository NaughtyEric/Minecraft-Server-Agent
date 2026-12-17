"""Typed capabilities shared by the local operator, model and loopback API."""

import logging
from collections.abc import Callable
from enum import Enum
from typing import Any, Literal

from pydantic import Field, field_validator

from app.tools.dispatcher import OperationError, ToolDispatcher
from app.tools.registry import ToolRegistry
from app.tools.schema import ToolArguments, ToolDefinition
from .controller import MinecraftController
from .logs import summarize_logs
from ..infrastructure.modrinth import Modrinth, SLUG
from ..infrastructure.storage import ID_PATTERN

Confirm = Callable[[str, dict], bool]
logger = logging.getLogger(__name__)


class Actor(Enum):
    """Assigned by the interface, never derived from tool input."""

    OPERATOR = "operator"
    MODEL = "model"
    BOT = "bot"
    OBSERVER = "observer"


class EmptyArguments(ToolArguments):
    """No arguments are accepted."""


class LogArguments(ToolArguments):
    """Limit the source window before local summarization."""

    lines: int = Field(default=1000, ge=1, le=1000)


class CommandArguments(ToolArguments):
    """Constrain the command grammar independently of confirmation."""

    command: str = Field(min_length=1, max_length=256)

    @field_validator("command")
    @classmethod
    def allow_console(cls, command: str) -> str:
        """Do not accept command chains, selectors or generic console commands."""
        if command in {"list", "save-all", "save-all flush", "difficulty",
                       "time query daytime", "time query gametime", "time query day"}:
            return command
        if (command.startswith("say ") and command[4:].strip() and command.isprintable()
                and "@" not in command and "$" not in command):
            return command
        raise ValueError("Unsupported command")


class SearchArguments(ToolArguments):
    """A short search term, never a URL."""

    query: str = Field(min_length=1, max_length=64, pattern=r"^[\p{L}\p{N}][\p{L}\p{N} +_.-]*$")


class InstallArguments(ToolArguments):
    """Only a Modrinth slug or ID can be supplied."""

    project: str = Field(pattern="^" + SLUG + "$")


class RestoreArguments(ToolArguments):
    """Explicit local snapshot ID, without any path components."""

    snapshot: str = Field(pattern="^" + ID_PATTERN + "$")


class GameArguments(ToolArguments):
    """Only the four beginner-facing server properties may be edited."""

    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    difficulty: Literal["peaceful", "easy", "normal", "hard"]
    gamemode: Literal["survival", "creative", "adventure", "spectator"]
    players: int = Field(ge=1, le=10000)
    port: int = Field(ge=1, le=65535)


def _public_status(status: dict) -> dict:
    return {key: status[key] for key in ("state", "pid") if key in status}


def _server_action(action: Callable, *args: object) -> Any:
    try:
        return action(*args)
    except (TimeoutError, RuntimeError) as exc:
        if str(exc).startswith(("Server exited during startup (exit code ", "Server did not become ready",
                                "Server is already running", "Server is not running")):
            raise OperationError(str(exc)) from exc
        raise OperationError("服务器操作失败，请查看本机日志。") from exc


def create_minecraft_registry(controller: MinecraftController, actor: Actor, confirm: Confirm,
                              source: Modrinth | None = None) -> ToolRegistry:
    """Register only the capabilities granted to a trusted caller."""
    if not isinstance(actor, Actor):
        raise ValueError("Unknown actor")
    registry = ToolRegistry()
    storage = controller.storage

    def status() -> dict:
        return _public_status(controller.status())

    def read_logs(lines: int = 1000) -> str:
        raw = controller.recent_logs(lines) if lines <= 100 else controller.diagnostic_logs(lines)
        return summarize_logs(raw)

    def list_mods() -> list[str]:
        if actor in {Actor.BOT, Actor.OBSERVER}:
            return storage.mods()[:100]  # Preserve /v1/mods file inventory.
        return [item["files"][0] if len(item["files"]) == 1
                else f"{item['id']}（{len(item['files'])} 个文件，请检查版本冲突）"
                for item in storage.mod_inventory()[:100]]

    def start() -> dict:
        return _public_status(_server_action(controller.start))

    def stop() -> dict:
        return _server_action(controller.stop)

    def command(command: str) -> str | dict:
        if command == "list":
            return _server_action(controller.players)
        return _server_action(controller.send_command, command)

    def offline() -> None:
        if controller.status()["state"] != "stopped":
            raise OperationError("请先正常停服，等待保存完成后再操作。")
        storage.check_ready()

    def install(project: str) -> dict:
        offline()
        assert source is not None
        release = source.resolve(project)
        if not confirm("install_mod", {
            "Modrinth": release.project, "项目 ID": release.project_id,
            "Minecraft": source.version, "加载器": source.loader, "文件": release.filename,
            "字节": release.size, "SHA-512": release.sha512,
            "必需依赖（需自行核对安装）": ", ".join(release.dependencies) or "无声明",
        }):
            raise OperationError("已取消安装。")
        content = release.download()
        offline()
        return storage.install(release.filename, content)

    def backup() -> dict:
        offline()
        return {"backup": storage.snapshot()}

    def restore(snapshot: str) -> dict:
        offline()
        if not confirm("restore_snapshot", {"快照": snapshot}):
            raise OperationError("已取消恢复。")
        return storage.restore(snapshot)

    def accept_eula() -> str:
        offline()
        if not confirm("accept_eula", {"服务端": controller.jar.name}):
            raise OperationError("已取消，未更改协议选择。")
        return storage.accept_eula()

    def save_game(**values: Any) -> dict:
        offline()
        if not confirm("save_game", {"服务端": controller.jar.name}):
            raise OperationError("已取消修改。")
        return storage.save_game(**values)

    def add(name: str, description: str, args: type[ToolArguments], handler: Callable) -> None:
        registry.register(ToolDefinition(name, description, args, handler))

    add("server_status", "查看进程状态", EmptyArguments, status)
    add("read_recent_logs", "按需读取最近日志的脱敏摘要", LogArguments, read_logs)
    add("list_mods", "列出已安装的模组，标出同 ID 的多份文件", EmptyArguments, list_mods)
    add("players", "查询在线玩家", EmptyArguments, lambda: _server_action(controller.players))
    if actor in {Actor.BOT, Actor.OPERATOR, Actor.MODEL}:
        add("start_server", "启动并等待就绪", EmptyArguments, start)
        add("stop_server", "正常保存并停服", EmptyArguments, stop)
        add("send_server_command", "仅支持 list、save-all [flush]、say 消息、difficulty、time query day/daytime/gametime",
            CommandArguments, command)
    if actor in {Actor.MODEL, Actor.OPERATOR} and source is not None:
        add("search_mods", f"在 Modrinth 搜索 {source.version} {source.loader} 服务端 Mod", SearchArguments, source.search)
        add("install_mod", "停服后按项目 slug 安装正式版，需本机确认，自动备份", InstallArguments, install)
    if actor == Actor.OPERATOR:
        add("mod_inventory", "按模组 ID 查看本机文件和版本", EmptyArguments, storage.mod_inventory)
        add("game_settings", "查看游戏配置", EmptyArguments, storage.game_settings)
        add("save_game", "备份并更新游戏配置", GameArguments, save_game)
        add("accept_eula", "记录操作员同意 EULA", EmptyArguments, accept_eula)
        add("create_snapshot", "停服备份", EmptyArguments, backup)
        add("list_snapshots", "列出最近快照", EmptyArguments, lambda: storage.snapshots()[:50])
        add("restore_snapshot", "恢复指定快照", RestoreArguments, restore)
    return registry


class ServerDispatcher(ToolDispatcher):
    """Serialize operations across interfaces and audit each registered request."""

    def __init__(self, controller: MinecraftController, actor: Actor, confirm: Confirm,
                 source: Modrinth | None = None):
        self.controller = controller
        self.actor = actor
        self.receipts: list[dict] = []

        def authorize(name: str, values: dict) -> bool:
            if actor != Actor.MODEL or name in {"server_status", "read_recent_logs", "list_mods", "players"}:
                return True
            if name == "install_mod":
                return confirm("resolve_mod", values)
            return confirm(name, values)

        super().__init__(create_minecraft_registry(controller, actor, confirm, source), authorize)

    def dispatch(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Fail closed on missing audit access, concurrent actions or invalid arguments."""
        if not isinstance(name, str) or self.registry.get(name) is None:
            return {"ok": False, "error": "Unknown tool"}
        if not self.controller.actions.acquire(blocking=False):
            return {"ok": False, "error": "服务器管理操作进行中，请稍后再试。"}
        try:
            try:
                self.controller.storage.record(self.actor.value, name, "request")
            except OSError:
                return {"ok": False, "error": "审计记录不可写，已拒绝操作。"}
            result = super().dispatch(name, arguments)
            if self.actor is Actor.MODEL and name == "install_mod" and result["ok"]:
                self.receipts.append(result["result"])
            try:
                self.controller.storage.record(self.actor.value, name, "ok" if result["ok"] else "failed")
            except OSError:
                logger.exception("Could not record action outcome")
                result["warning"] = "操作结果未能写入审计文件。"
            return result
        finally:
            self.controller.actions.release()
