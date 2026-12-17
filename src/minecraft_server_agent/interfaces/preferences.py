"""Form controls for a first-time host. No credentials are sent from this view."""

import os
import secrets
import shutil
import tkinter as tk
import webbrowser
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, ttk

from app.config.settings import load_api_config
from ..infrastructure.modrinth import LOADERS
from .profile import Profile
from .widgets import INK, MUTED, button, entry, font, label, row

ENGINES = {"自动（优先 LangGraph）": "auto", "LangGraph": "langgraph", "基础循环": "simple"}
MODES = {"生存": "survival", "创造": "creative", "冒险": "adventure", "旁观": "spectator"}
LEVELS = {"和平": "peaceful", "简单": "easy", "普通": "normal", "困难": "hard"}


def _title(options: dict[str, str], value: str) -> str:
    return next((name for name, key in options.items() if key == value), "")


def _link(url: str) -> Callable:
    return lambda: webbrowser.open(url)


def _field(parent, caption: str, variable, choices=(), editable=False, password=False):
    line = row(parent, gap=12)
    label(line, caption, bold=True, width=14).pack(side="left")
    if choices:
        widget = ttk.Combobox(line, textvariable=variable, values=tuple(choices),
                              state="normal" if editable else "readonly", font=font(line))
        widget.pack(side="left", fill="x", expand=True, ipady=2, padx=(0, 8))
    else:
        widget = entry(line, variable, show="●" if password else "", width=10)
        widget.pack(side="left", fill="x", expand=True, padx=(0, 8))
    return line


def _toggle(parent, caption: str, variable: tk.BooleanVar) -> tk.Checkbutton:
    checkbox = tk.Checkbutton(parent, text=caption, variable=variable, bg="white", fg=INK,
                              activebackground="white", font=font(parent), anchor="w",
                              cursor="hand2", highlightthickness=0)
    checkbox.pack(fill="x", pady=(10, 0))
    return checkbox


class Preferences:
    """Edit a draft, applying it to the active controller only on Save."""

    def __init__(self, parent, apply: Callable, run: Callable, notify: Callable, create: Callable):
        self.run, self.notify = run, notify
        self.create = create
        self.fields = {key: (tk.BooleanVar(parent) if field.annotation is bool else tk.StringVar(parent))
                       for key, field in Profile.model_fields.items()}
        self.game = {key: tk.StringVar(parent) for key in ("difficulty", "gamemode", "players", "port")}
        self.revision = ""
        self.game_name = tk.StringVar(parent)
        self.tabs = ttk.Notebook(parent)
        self.tabs.pack(fill="both", expand=True)
        self.server, self.rules, self.model, self.bot = [
            tk.Frame(self.tabs, bg="white", padx=24, pady=16) for _ in range(4)]
        for view, title in [(self.server, "服务器"), (self.rules, "游戏规则"),
                            (self.model, "AI 助手"), (self.bot, "Bot 接口")]:
            self.tabs.add(view, text=title, padding=0)
        self._server()
        self._rules()
        self._model()
        self._bot()
        bottom = row(parent, gap=12)
        self.save = button(bottom, "保存并应用", apply, "solid")
        self.save.pack(side="right")
        self.help = label(bottom, "切换服务端、Java 或内存前请先关闭服务器。", color=MUTED)
        self.help.pack(side="left", padx=6)
        self.tabs.bind("<<NotebookTabChanged>>", self._tab_changed)

    def _tab_changed(self, *_):
        rules = self.tabs.select() == str(self.rules)
        self.save.configure(text="保存游戏规则" if rules else "保存并应用")
        self.help.configure(text="仅修改当前已连接的服务端，先备份再保存。" if rules
                            else "同时应用服务器、助手和 Bot 设置。切换服务端、Java 或内存前请先停服。")

    def _server(self):
        fields = self.fields
        label(self.server, "选择可信的服务端文件", size=19, bold=True).pack(anchor="w")
        label(self.server, "没有 JAR？点击「新建原版服」选择空文件夹。版本留空使用最新版，或填写如 1.21.11。", color=MUTED).pack(anchor="w")
        line = _field(self.server, "服务端 JAR", fields["jar"])
        button(line, "选择文件", self.choose_jar).pack(side="left")
        self.new_server = button(line, "新建原版服", self.create, "solid")
        self.new_server.pack(side="left", padx=(6, 0))
        line = _field(self.server, "Java 程序", fields["java"])
        button(line, "浏览", self._java).pack(side="left")
        button(line, "自动查找", self._detect_java).pack(side="left", padx=(6, 0))
        _field(self.server, "内存上限", fields["memory"], ("1G", "2G", "4G", "6G", "8G", "12G"), True)
        _field(self.server, "游戏版本", fields["version"], ("", "1.21.11", "1.21.1", "1.20.1"), True)
        _field(self.server, "模组加载器", fields["loader"], ("自动识别", *LOADERS))
        label(self.server, "新建时可选择或填写版本。管理已有原版服时，版本留空并选自动识别即可。", color=MUTED).pack(anchor="w", pady=(10, 0))
        links = row(self.server, gap=10)
        label(links, "首次开服", bold=True, width=14).pack(side="left")
        for title, url in (("原版服务端官网", "https://www.minecraft.net/zh-hans/download/server"),
                           ("Fabric 官网", "https://fabricmc.net/use/server/"),
                           ("下载 Java", "https://adoptium.net/temurin/releases/")):
            button(links, title, _link(url)).pack(side="left", padx=(0, 8))

    def _rules(self):
        label(self.rules, "世界与联机", size=19, bold=True).pack(anchor="w")
        label(self.rules, textvariable=self.game_name, color=MUTED).pack(anchor="w")
        _field(self.rules, "默认模式", self.game["gamemode"], MODES)
        _field(self.rules, "游戏难度", self.game["difficulty"], LEVELS)
        _field(self.rules, "人数上限", self.game["players"])
        _field(self.rules, "游戏端口", self.game["port"])
        label(self.rules, "通常保留 25565 即可。人数越多，所需内存和带宽也越大。游戏规则在下次启动时生效。", color=MUTED).pack(anchor="w", pady=(18, 12))
        self.reload = button(self.rules, "重新读取当前配置", lambda: self.run("game_settings"))
        self.reload.pack(anchor="w")

    def _model(self):
        fields = self.fields
        label(self.model, "用自然语言管理服务器", size=19, bold=True).pack(anchor="w")
        label(self.model, "可选功能。提问和按需读取的日志摘要会发往你配置的模型服务。", color=MUTED).pack(anchor="w")
        _toggle(self.model, "启用 AI 助手（兼容 OpenAI Chat Completions）", fields["use_model"])
        _field(self.model, "接口地址", fields["url"])
        _field(self.model, "模型名称", fields["model"])
        line = _field(self.model, "API 密钥", fields["api_key"], password=True)
        button(line, "导入配置文件", self._import).pack(side="left")
        _field(self.model, "运行方式", fields["engine"], ENGINES)
        label(self.model, "示例地址  https://api.example.com/v1    ·    本机模型也支持 HTTP", color=MUTED).pack(anchor="w", pady=(12, 0))
        self._remember(self.model)

    def _bot(self):
        fields = self.fields
        label(self.bot, "让同一台电脑上的 Bot 访问服务器", size=19, bold=True).pack(anchor="w")
        label(self.bot, "仅监听 127.0.0.1。普通开服无需开启。请不要将令牌发到群聊或转发公网端口。", color=MUTED).pack(anchor="w")
        _toggle(self.bot, "启用本机 HTTP 接口", fields["use_bot"])
        _field(self.bot, "接口端口", fields["port"])
        line = _field(self.bot, "访问令牌", fields["token"], password=True)
        button(line, "生成令牌", lambda: fields["token"].set(secrets.token_urlsafe(32))).pack(side="left")
        button(line, "复制", self._copy_token).pack(side="left", padx=(6, 0))
        _toggle(self.bot, "允许 Bot 启动、停服、保存与广播（默认只读）", fields["control"])
        self._remember(self.bot)
        label(self.bot, "只读模式可以查询状态、玩家、日志摘要和模组列表。保存后生效。", color=MUTED).pack(anchor="w", pady=14)

    def _remember(self, parent):
        if os.name == "nt":
            _toggle(parent, "使用当前 Windows 账户加密记住模型密钥和 Bot 令牌", self.fields["remember"])
        label(parent, "未加密保存时，密钥仅本次使用，重开程序需重新启用助手和 Bot。", color=MUTED).pack(anchor="w")

    def populate(self, profile: Profile):
        """Display the active local preferences."""
        for name, variable in self.fields.items():
            variable.set(getattr(profile, name))
        self.fields["engine"].set(_title(ENGINES, profile.engine) or _title(ENGINES, "auto"))
        self.fields["loader"].set(profile.loader or "自动识别")

    def draft(self) -> Profile:
        """Build a new profile without mutating the running configuration."""
        values = {key: var.get() for key, var in self.fields.items()}
        values["engine"] = ENGINES[values["engine"]]
        if values["loader"] == "自动识别":
            values["loader"] = ""
        values["memory"] = values["memory"].upper()
        return Profile(**{k: v.strip() if isinstance(v, str) else v for k, v in values.items()})

    def set_game(self, name: str, data: dict):
        """Show the loaded game properties and retain the revision for conflict checks."""
        self.revision = data.get("revision", "")
        self.game_name.set(name)
        self.game["gamemode"].set(_title(MODES, data.get("gamemode", "")))
        self.game["difficulty"].set(_title(LEVELS, data.get("difficulty", "")))
        self.game["port"].set(data.get("server-port", ""))
        self.game["players"].set(data.get("max-players", ""))

    def game_values(self) -> dict:
        """Validate the form before sending the four fields to the operator tool."""
        try:
            port, players = int(self.game["port"].get()), int(self.game["players"].get())
            if not self.revision or not 1 <= port <= 65535 or not 1 <= players <= 10000:
                raise ValueError
            return {"revision": self.revision, "port": port, "players": players,
                    "gamemode": MODES[self.game["gamemode"].get()],
                    "difficulty": LEVELS[self.game["difficulty"].get()]}
        except (ValueError, KeyError):
            raise ValueError("请先读取配置，选择模式和难度。人数范围 1–10000，端口范围 1–65535。") from None

    def choose_jar(self):
        """Choose a server JAR, resetting any previous manually selected loader."""
        jar = filedialog.askopenfilename(parent=self.server, title="选择 Minecraft 服务端",
                                          filetypes=[("服务端 JAR", "*.jar")])
        if jar:
            self.fields["jar"].set(jar)
            self.fields["version"].set("")
            self.fields["loader"].set("自动识别")
            self.notify("已选择文件，请点击「保存并应用」。")

    def _java(self):
        path = filedialog.askopenfilename(parent=self.server, title="选择 Java 程序")
        if path:
            self.fields["java"].set(path)

    def _detect_java(self):
        java = shutil.which("java")
        if java:
            self.fields["java"].set(java)
        self.notify("已找到 Java，请保存配置。" if java else "未找到 Java，请安装或手动选择。")

    def _import(self):
        path = filedialog.askopenfilename(parent=self.model, title="选择包含 api_key 和 base_url 的配置")
        if path:
            try:
                key, url = load_api_config(Path(path))
                self.fields["url"].set(url)
                self.fields["api_key"].set(key)
                self.fields["use_model"].set(True)
                self.notify("已导入，请核对模型名称后保存。")
            except (ValueError, OSError):
                self.notify("配置文件需要包含 api_key 和 base_url 两行。")

    def _copy_token(self):
        token = self.fields["token"].get()
        if token:
            self.bot.clipboard_clear()
            self.bot.clipboard_append(token)
            self.notify("令牌已复制，使用后请清空剪贴板。")
        else:
            self.notify("请先生成令牌。")
