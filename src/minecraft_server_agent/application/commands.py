"""Parse explicit local instructions without spending model tokens."""

import json
import re
from dataclasses import dataclass

from app.agent.runtime import LLMClient, Progress
from ..infrastructure.modrinth import Modrinth
from .agent import MinecraftAgent
from .controller import MinecraftController
from .operations import Actor, Confirm, ServerDispatcher

HELP = """服务器   /status  /start  /stop  /list  /save  /logs  /say 消息
模组      /mods  /search 关键词  /install 项目标识
快照      /backup  /backups  /restore 快照编号
例如输入「下载模组 lithium」。其他自然语言请求需要配置模型。"""

SHORTCUTS = {
    "status": "server_status", "start": "start_server", "stop": "stop_server",
    "list": "players", "logs": "read_recent_logs", "mods": "list_mods",
    "backup": "create_snapshot", "backups": "list_snapshots",
}
PARAMETERS = {"search": ("search_mods", "query"), "install": ("install_mod", "project"),
              "restore": ("restore_snapshot", "snapshot")}


def normalize_input(text: str) -> str:
    """Map direct shortcuts to local commands before choosing a conversation route."""
    text = text.strip()
    if not text or not text.isprintable() or len(text) > 4000:
        raise ValueError("请输入一行有效指令，最多 4000 个字符。")
    direct = re.fullmatch(r"(下载|安装|搜索)\s*(?:模组|mod)(?:\s+|(?=[a-z0-9]))(.+)", text, re.I)
    if direct:
        return ("/search " if direct[1] == "搜索" else "/install ") + direct[2]
    return text


@dataclass(frozen=True)
class ChatReply:
    """Keep local receipts out of the model's answer, including after disconnection."""

    answer: str
    receipts: tuple[str, ...]


def approval_text(name: str, args: dict) -> str:
    """Describe actual operations independently of text supplied by the model."""
    labels = {"accept_eula": "你已阅读并同意 Minecraft 最终用户许可协议吗？选择「是」将在当前服务器目录中写入 eula=true。",
              "create_vanilla": "从 Minecraft 官网下载原版服务端？下载后请保存设置，再阅读并决定是否同意许可协议。",
              "save_game": "将先完整备份默认世界和配置，再保存页面上的游戏规则。下次启动生效。确认继续吗？",
              "start_server": "启动服务器并加载现有 Mod", "stop_server": "保存并关闭服务器",
              "send_server_command": "向服务器发送指令", "search_mods": "向 Modrinth 发送搜索词",
              "resolve_mod": "向 Modrinth 查询项目和版本",
              "install_mod": "备份并安装第三方 JAR。下次启动会以 Java 进程权限运行，请确认信任该项目。",
              "restore_snapshot": "替换当前世界、模组和设置。恢复前的状态将另存为快照。"}
    details = "\n".join(f"{key}  {value}" for key, value in args.items())
    return labels[name] + ("\n\n" + details if details else "")


def display(value: object) -> str:
    """Format a trusted result for the local operator."""
    if isinstance(value, str):
        if value == "Command sent to the server console.":
            return "指令已发送，执行结果请查看服务器日志。"
        return value
    if isinstance(value, list):
        if not value:
            return "没有匹配的记录。"
        if isinstance(value[0], dict):
            return "\n".join(f"{item['project']}   {item['title']}   ↓ {item['downloads']:,}" for item in value)
        return "\n".join(value)
    if isinstance(value, dict):
        if "installed" in value:
            return f"已安装 {value['installed']}，下次启动生效。\n回退指令  /restore {value['undo']}"
        if "restored" in value:
            return f"已恢复 {value['restored']}。\n撤销恢复  /restore {value['undo']}"
        if "backup" in value:
            return "已备份。恢复指令  /restore " + value["backup"]
        if "online" in value:
            return f"在线 {value['online']} / {value['max']}  " + "、".join(value["players"])
        if "state" in value:
            return f"运行中 · PID {value['pid']}" if value["state"] == "running" else "已停止"
        if "outcome" in value:
            if value["outcome"] == "still_running":
                return f"已发送关闭命令，但服务器在 {value['waited_seconds']:g} 秒后仍未退出。"
            return "服务器已停止。"
    return json.dumps(value, ensure_ascii=False)


class CommandSession:
    """Route exact local commands to the dispatcher, other text to the optional model."""

    def __init__(self, controller: MinecraftController, confirm: Confirm,
                 source: Modrinth | None = None, client: LLMClient | None = None,
                 *, engine: str = "auto", progress: Progress | None = None):
        self.dispatcher = ServerDispatcher(controller, Actor.OPERATOR, confirm, source)
        self.agent = (MinecraftAgent(client, controller, confirm, source=source, engine=engine,
                                     progress=progress) if client else None)

    def operate(self, tool: str, **arguments: object) -> dict:
        """Keep button results structured so a widget never parses model text."""
        result = self.dispatcher.dispatch(tool, arguments)
        if not result["ok"]:
            raise RuntimeError(result["error"])
        return result

    def ask(self, text: str) -> ChatReply:
        """Send a user-authored natural language message to the configured assistant."""
        text = normalize_input(text)
        if text.startswith("/"):
            raise ValueError("本地指令不能作为聊天请求发送。")
        if not self.agent:
            raise ValueError("请先在设置中启用 AI 助手，或使用本地指令。")
        receipts = self.agent.dispatcher.receipts
        receipts.clear()
        try:
            answer = self.agent.ask(text)
        except Exception:
            if not receipts:
                raise
            answer = ""
        return ChatReply(answer, tuple(display(item) for item in receipts))

    def execute(self, text: str) -> str:
        """Interpret a single operator request."""
        text = normalize_input(text)
        if text == "/help":
            return HELP
        if not text.startswith("/"):
            reply = self.ask(text)
            return "\n\n".join([reply.answer or "模型未能完成回复，请以本机安装记录为准。", *reply.receipts])
        name, _, argument = text[1:].partition(" ")
        args = {}
        if name in SHORTCUTS and not argument:
            tool = SHORTCUTS[name]
        elif name in PARAMETERS and argument.strip():
            tool, parameter = PARAMETERS[name]
            args = {parameter: argument.strip()}
            if self.dispatcher.registry.get(tool) is None:
                raise ValueError("请通过 --mc-version 和 --loader 配置 Modrinth。")
        elif name in {"say", "save-all", "time", "difficulty"} or text == "/save":
            tool = "send_server_command"
            args = {"command": "save-all flush" if text == "/save" else text[1:]}
        else:
            raise ValueError("未知指令或参数不完整，请输入 /help。")
        result = self.operate(tool, **args)
        return display(result["result"]) + ("\n" + result["warning"] if "warning" in result else "")
