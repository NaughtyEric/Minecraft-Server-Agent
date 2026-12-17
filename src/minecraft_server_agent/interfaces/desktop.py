"""Button-first Minecraft desktop manager. Tk is owned by the event-loop thread."""

import os
import queue
import sys
import threading
import tkinter as tk
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from app.agent.runtime import LLMClient
from app.tools.dispatcher import OperationError
from ..application.commands import ChatReply, display, normalize_input
from ..infrastructure.mod_inventory import ModGroup
from ..infrastructure.modrinth import Modrinth
from . import pages
from .desktop_session import DesktopSession
from .display import WindowLayout, enable_dpi_awareness
from .options import options
from .preferences import Preferences
from .profile import Profile, profile_path, startup_profile
from .widgets import BLUE, BORDER, INK, MUTED, PAPER, RED, TINT, button, configure_style, font, label, logo

TITLES = {"home": "开服首页", "mods": "模组中心 · 暂缓", "backups": "存档备份",
          "assistant": "日志与助手", "settings": "设置"}
OPERATIONS = {"search_mods": "搜索模组", "install_mod": "安装模组", "mod_inventory": "查看已安装模组",
              "list_snapshots": "读取备份列表", "create_snapshot": "创建备份",
              "restore_snapshot": "恢复备份", "game_settings": "读取游戏规则",
              "save_game": "保存游戏规则", "accept_eula": "确认许可协议",
              "players": "查询在线玩家", "send_server_command": "发送广播",
              "/start": "启动服务器", "/stop": "保存并关闭服务器", "/save": "保存世界",
              "/logs": "提取日志摘要", "apply": "应用设置", "provision": "获取官方原版服务端"}


def _worker(events: queue.Queue, name: str, function) -> None:
    """Run blocking requests off the UI thread and return only plain data."""
    try:
        value = function()
    except (ValueError, RuntimeError, TimeoutError, OperationError) as exc:
        events.put(("error", (name, str(exc))))
    except OSError:
        events.put(("error", (name, "无法读写文件，请检查保存位置和访问权限。")))
    except Exception:
        events.put(("error", (name, "操作异常，请检查设置和服务器日志。")))
    else:
        events.put(("result", (name, value)))


class ServerWindow:
    """Render a single server, keeping settings and sensitive actions local."""

    def __init__(self, root: tk.Tk, jar: Path | None = None, java: str = "java", memory: str = "2G",
                 source: Modrinth | None = None, client: LLMClient | None = None,
                 port: int | None = None, control: bool = False, *, profile: Profile | None = None,
                 path: Path | None = None, warning: str = ""):
        self.root = root
        self.events: queue.Queue = queue.Queue()
        self.backend = DesktopSession(self.events, path or profile_path())
        self.busy = False
        self.close_after_stop = False
        self._notice = ""
        self._history: list[str] = []
        self._mods: dict[str, ModGroup] = {}
        self._position = 0
        self._game: dict = {}
        self._last_running = None
        self._current = ""
        self._action = ""
        self._last_state = None
        self.actions: dict[str, tk.Button] = {}
        self.status = tk.StringVar(root, value="已停止")
        self._layout()
        draft = profile or Profile(jar=str(jar or ""), java=java, memory=memory, port=str(port or 8765),
                                   use_bot=port is not None, control=control,
                                   token=os.environ.get("MCAGENT_TOKEN", "") if port else "")
        self.prefs.populate(draft)
        if draft.jar:
            try:
                self.backend.apply(draft, save=False, client=client, source=source)
                self._connected()
            except (OSError, ValueError, ImportError) as exc:
                warning = str(exc) if isinstance(exc, ValueError) else "配置无法启用，请核对文件和依赖。"
        self.show("home" if self.controller and not warning else "settings")
        self.notify(warning or ("需要排查问题时，请打开「日志与助手」。" if self.controller
                                else "先选择服务端文件，点击「保存并应用」后即可开服。"), bool(warning))
        self._poll_events()

    @property
    def controller(self):
        return self.backend.controller

    @property
    def session(self):
        return self.backend.commands

    @property
    def api(self):
        return self.backend.api

    def _layout(self):
        root = self.root
        root.title("MCAgent · 我的 Minecraft 服务器")
        icon = Path(__file__).with_name("mcagent.ico")
        if sys.platform == "win32" and icon.is_file():
            root.iconbitmap(str(icon))
        self.layout = WindowLayout(root, configure_style)
        root.configure(bg=PAPER)
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        style = ttk.Style(root)
        style.theme_use("clam")
        top = tk.Frame(root, bg="white", padx=26, height=68)
        top.pack(fill="x")
        top.pack_propagate(False)
        logo(top).pack(side="left")
        tk.Label(top, text="MCAgent", font=font(root, 22, True, "Segoe UI"), fg=INK, bg="white",
                 bd=0).pack(side="left", padx=(10, 32))
        self.indicator = label(top, textvariable=self.status, bold=True, color=BLUE, padx=14, pady=6)
        self.indicator.pack(side="right")
        self.navigation = {}
        self.nav_marks = {}
        for name, title in TITLES.items():
            slot = tk.Frame(top, bg="white")
            slot.pack(side="left", fill="y", padx=2)
            mark = tk.Frame(slot, height=3, bg="white")
            mark.pack(side="bottom", fill="x", padx=16)
            self.nav_marks[name] = mark
            nav = tk.Button(slot, text=title, command=partial(self.show, name), bd=0, relief="flat",
                            highlightthickness=0, font=font(root, 15, True), padx=16, pady=0, cursor="hand2",
                            activebackground=TINT, activeforeground=BLUE)
            nav.pack(fill="both", expand=True)
            self.navigation[name] = nav
        tk.Frame(root, bg=BORDER, height=1).pack(fill="x")
        foot = tk.Frame(root, bg="white", padx=26, pady=6)
        foot.pack(side="bottom", fill="x")
        self.details = button(foot, "查看记录", self.show_activity, "plain")
        self.details.pack(side="right")
        self.footer = label(foot, color=MUTED, width=1)
        self.footer.pack(side="left", fill="x", expand=True)
        self.progress = ttk.Progressbar(root, mode="indeterminate", length=100)
        self.body = tk.Frame(root, bg=PAPER, padx=26, pady=20)
        self.body.pack(fill="both", expand=True)
        self.frames = {name: tk.Frame(self.body, bg=PAPER) for name in TITLES}
        pages.home(self, self.frames["home"])
        pages.mods(self, self.frames["mods"])
        pages.backups(self, self.frames["backups"])
        pages.assistant(self, self.frames["assistant"])
        self.prefs = Preferences(self.frames["settings"], self.save_settings, self.tool, self.notify, self.create_server)
        self.layout.install()

    def show(self, name: str) -> None:
        """Switch tabs. List loading runs through the same dispatcher as local commands."""
        if self._current:
            self.frames[self._current].pack_forget()
        self._current = name
        self.frames[name].pack(fill="both", expand=True)
        for key, nav in self.navigation.items():
            nav.configure(bg="white", fg=BLUE if key == name else MUTED)
            self.nav_marks[key].configure(bg=BLUE if key == name else "white")
        if name == "settings":
            self.prefs.tabs.select(self.prefs.server)
        elif name == "assistant":
            self.input.focus_set()
        elif name in ("mods", "backups") and self.controller and not self.busy:
            self.tool("mod_inventory" if name == "mods" else "list_snapshots")
        self._sync_controls()

    def open_model(self):
        self.show("settings")
        self.prefs.tabs.select(self.prefs.model)
        self.notify("勾选「启用 AI 助手」，填写接口地址、模型名称和密钥，再保存并应用。")

    def home_ai(self):
        """Guide an unconfigured host to setup or start a conversation."""
        if self.session and self.session.agent:
            self.show("assistant")
        else:
            self.open_model()

    def show_activity(self):
        """Jump directly to local results without putting them in the AI conversation."""
        self.show("assistant")
        self.tabs.select(self.activity_page)

    def create_server(self):
        """Download to a chosen empty directory. Saving and starting are separate actions."""
        if self.busy or self.backend.running():
            self.notify("请先等待操作结束并关闭当前服务器。", True)
            return
        folder = filedialog.askdirectory(parent=self.root, title="新建原版服 · 请选择一个空文件夹")
        if folder:
            draft = self.prefs.draft()
            self._job("provision", partial(self.backend.provision, Path(folder), draft.version, draft.java))

    def notify(self, message: str, error=False):
        self.footer.configure(text="  ".join(message.splitlines())[:230], fg=RED if error else MUTED)

    def _connected(self):
        profile = self.backend.profile
        self.prefs.populate(profile)
        self._history.clear()
        self._position = 0
        self._mods.clear()
        self.input.delete(0, "end")
        self._last_state = None
        self._last_running = None
        self._notice = ""
        self._game = {}
        for table in (self.hits, self.installed, self.snapshots):
            table.delete(*table.get_children())
        self.catalog_tip.configure(text="输入模组名称，或点击上方的示例搜索。")
        self.mods_tip.configure(text="点击刷新查看服务端的模组文件。")
        source = self.backend.source
        self.server_type.configure(text=(f"MINECRAFT    /    {source.loader.upper()}    {source.version}"
                                         if source else "MINECRAFT    /    JAVA"))
        self.mod_hint.configure(text=(f"{source.loader.title()}  {source.version}  ·  仅显示支持服务端的项目"
                                      if source else "需要设置游戏版本和模组加载器"))
        name = self.controller.jar.name
        self.jar_info.configure(text=name if len(name) <= 42 else name[:30] + "…" + name[-10:])
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")
        self.chat_hint.place(relx=.5, rely=.45, anchor="center")
        if self.session.agent:
            self.assistant_label.configure(text="AI 助手")
            self.ai_title.configure(text="AI 开服助手  ·  已配置")
            self.ai_hint.configure(text="向助手提问，或让它帮你分析日志。")
            self.ai_button.configure(text="开始对话")
            self.chat_hint.configure(text="有什么开服问题想问我？\n试试「怎样邀请朋友加入我的服务器？」")
        else:
            self.assistant_label.configure(text="AI 助手  ·  未配置")
            self.ai_title.configure(text="AI 开服助手  ·  可选")
            self.ai_hint.configure(text="让 AI 帮你读懂日志、排查开服问题。")
            self.ai_button.configure(text="连接 AI")
            self.chat_hint.configure(text="点击「助手设置」连接 AI 后即可提问。\n本地指令的结果显示在左侧操作记录。")
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        try:
            logs = self.controller.recent_logs(100)
            self._append_log("启动服务器后，日志会显示在这里。" if logs in
                             {"No server log is available yet.", "Log file is empty."} else logs)
            self._set_game(self.session.operate("game_settings")["result"])
        except (OSError, RuntimeError) as exc:
            self._set_game({})
            self._append_log("ERROR: 无法读取服务器配置或日志。")
            self._record("读取失败", str(exc), True)

    def _set_game(self, data: dict):
        self._game = data
        self.prefs.set_game(self.controller.jar.name, data)
        self.eula_info.configure(text="已同意" if data.get("eula") else "请先阅读协议")
        self.address.configure(text=f"多人游戏 → 直接连接 → localhost:{data.get('server-port', '25565')}")

    def save_settings(self):
        """Apply local settings or explicitly save game rules, never both implicitly."""
        if self.busy:
            return
        try:
            if self.prefs.tabs.select() == str(self.prefs.rules):
                changes = self.prefs.game_values()
                if self.api and changes["port"] == self.api.port:
                    raise ValueError("游戏端口和 Bot 接口端口不能相同，请修改其中一项。")
                self.tool("save_game", **changes)
                return
            draft = self.prefs.draft()
            current = self.backend.profile
            if (current.api_key and draft.api_key == current.api_key and draft.url != current.url
                    and not messagebox.askyesno("确认模型地址", "接口地址已更改，确认继续使用原来的模型密钥？",
                                               default="no", parent=self.root)):
                return
            if draft.use_bot and draft.control and not (self.api and self.backend.profile.control):
                if not messagebox.askyesno("允许 Bot 管理服务器？", "持有令牌的本机程序将能启动、关闭服务器和发送广播。确认开启？",
                                           default="no", parent=self.root):
                    return
            self._job("apply", partial(self.backend.apply, draft, save=True))
        except ValueError as exc:
            self.notify(str(exc), True)

    def copy_address(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(f"localhost:{self._game.get('server-port', '25565')}")
        self.notify("已复制本机地址。请在同一台电脑的 Minecraft 中打开「多人游戏 → 直接连接」。")

    def announce(self):
        text = self.broadcast.get().strip()
        if not text or not text.isprintable() or len(text) > 252 or "@" in text or "$" in text:
            self.notify("请输入 1–252 个字符的单行消息，请勿包含 @ 或 $。", True)
            return
        self.tool("send_server_command", command="say " + text)

    def quick_action(self, action: str):
        if action == "/list":
            self.tool("players")
        elif action == "/backup":
            self.tool("create_snapshot")
        else:
            if action == "/logs":
                self.show("assistant")
            self._run_action(action)

    def search(self, keyword: str = ""):
        if not self.backend.source:
            self.notify("请先在设置中填写版本和加载器。", True)
            return
        if keyword:
            self.query.delete(0, "end")
            self.query.insert(0, keyword)
        query = self.query.get().strip()
        if not query:
            self.notify("请输入要查找的模组名称。", True)
            return
        if not self.busy:
            self.hits.delete(*self.hits.get_children())
            self.catalog_tip.configure(text="正在查询兼容的服务端模组…")
            self.tool("search_mods", query=query)

    def install(self):
        chosen = self.hits.selection()
        if chosen:
            self.tool("install_mod", project=chosen[0])

    def refresh_mods(self):
        self.tool("mod_inventory")

    def show_mod_files(self):
        selected = self.installed.selection()
        if selected and selected[0] in self._mods:
            group = self._mods[selected[0]]
            lines = [f"{version or '未知版本'}    {name}"
                     for name, version in zip(group["files"], group["versions"])]
            messagebox.showinfo("模组文件", f"{group['name']}    {group['id']}\n\n" + "\n".join(lines),
                                parent=self.root)

    def _render_mods(self, groups: list[ModGroup]) -> None:
        """Replace the entire view, including the selection and file detail mapping."""
        self.installed.delete(*self.installed.get_children())
        self._mods.clear()
        conflicts = 0
        for group in groups:
            count = len(group["files"])
            multiple = count > 1
            conflicts += multiple
            version = f"{count} 个文件" if multiple else group["versions"][0] or "未知版本"
            iid = self.installed.insert("", "end", values=(group["name"], version),
                                        tags=("multiple",) if multiple else ())
            self._mods[iid] = group
        info = f"{len(groups)} 个模组" if groups else "暂时没有安装模组。"
        if conflicts:
            info += f"  ·  {conflicts} 个存在多份文件"
        self.mods_tip.configure(text=info)

    def restore(self):
        chosen = self.snapshots.selection()
        if chosen:
            self.tool("restore_snapshot", snapshot=chosen[0])

    def _prefill(self, value: str):
        self.input.delete(0, "end")
        self.input.insert(0, value)
        self.input.focus_set()

    def _recall(self, step: int) -> str:
        self._position = max(0, min(len(self._history), self._position + step))
        self._prefill(self._history[self._position] if self._position < len(self._history) else "")
        return "break"

    def _submit(self):
        text = self.input.get().strip()
        if text and not self.busy:
            try:
                action = normalize_input(text)
            except ValueError as exc:
                self.notify(str(exc), True)
                return
            if not self.session:
                self.notify("请先在设置中选择并保存服务端。", True)
                return
            is_command = action.startswith("/")
            if not is_command and not self.session.agent:
                self.notify("请先点击「助手设置」启用 AI 助手。", True)
                return
            self._history = (self._history + [text])[-50:]
            self._position = len(self._history)
            self.input.delete(0, "end")
            if is_command:
                self._run_action(action)
            else:
                self._message("user", text)
                self._job("chat", partial(self.session.ask, text))

    def _start(self):
        self._run_action("/start")

    def _stop(self):
        self._run_action("/stop")

    def tool(self, name: str, **kwargs):
        if not self.session:
            self.notify("请先在设置中选择并保存服务端。", True)
            return
        self._job(name, partial(self.session.operate, name, **kwargs))

    def _run_action(self, action: str):
        if not self.session:
            self.notify("请先在设置中选择并保存服务端。", True)
            return
        self._job(action, partial(self.session.execute, action))

    def _job(self, name: str, function):
        if self.busy:
            return
        self.busy = True
        self._action = name
        self._notice = ""
        self.status.set({"/start": "正在启动...", "/stop": "正在关闭并保存..."}.get(name, "处理中..."))
        self.notify(OPERATIONS.get(name, "正在处理请求") + "…")
        self.progress.pack(side="bottom", fill="x", before=self.body)
        self.progress.start(12)
        self._sync_controls()
        threading.Thread(target=_worker, args=(self.events, name, function), daemon=True).start()

    def _render_result(self, name: str, result) -> str:
        if name == "provision":
            self.prefs.fields["jar"].set(str(result))
            self.prefs.fields["version"].set("")
            self.prefs.fields["loader"].set("自动识别")
            self.show("settings")
            return "已下载并校验原版服务端。点击「保存并应用」，再到首页阅读许可协议。"
        if name == "apply":
            self._connected()
            self.show("home")
            return "设置已保存并应用。" + (f"  Bot 接口已启用  127.0.0.1:{self.api.port}" if self.api else "")
        if isinstance(result, str):
            if name.startswith("/restore "):
                self._set_game(self.session.operate("game_settings")["result"])
            return result
        data = result["result"]
        if name == "game_settings":
            self._set_game(data)
            return "已读取当前游戏规则。"
        if name in {"save_game", "restore_snapshot", "accept_eula"}:
            self._set_game(self.session.operate("game_settings")["result"])
        if name == "save_game":
            return "游戏规则已保存，下次启动生效。备份编号  " + data["undo"]
        if name == "players":
            self.player_info.configure(text=display(data)[:95])
        if name == "send_server_command":
            self.broadcast.delete(0, "end")
        if name == "search_mods":
            self.hits.delete(*self.hits.get_children())
            seen = set()
            for item in data:
                slug = item["project"].casefold()
                if slug in seen:
                    continue
                seen.add(slug)
                self.hits.insert("", "end", iid=item["project"],
                                 values=(item["title"], item["project"], f"{item['downloads']:,}"))
            self.catalog_tip.configure(text="选择一行，再点击下方安装。" if data else "没有兼容结果，请更换关键词。")
            return f"找到 {len(seen)} 个兼容项目。"
        if name == "mod_inventory":
            self._render_mods(data)
            return "模组列表已更新。"
        if name in {"list_snapshots", "create_snapshot", "restore_snapshot"}:
            items = data if name == "list_snapshots" else self.session.operate("list_snapshots")["result"]
            self.snapshots.delete(*self.snapshots.get_children())
            for item in items:
                stamp = datetime.strptime(item[:15], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc)
                self.snapshots.insert("", "end", iid=item, values=(stamp.astimezone().strftime("%Y-%m-%d  %H:%M:%S"), item))
            self.backups_tip.configure(text=("选中一份备份进行恢复。恢复前也会保留当前进度。"
                                            if items else "还没有备份，停服后点击「创建备份」。"))
            if name == "list_snapshots":
                return "已读取最近的备份。"
        return display(data)

    def _finish(self, name, value, failed):
        self.progress.stop()
        self.progress.pack_forget()
        self.busy = False
        self._action = ""
        if isinstance(value, ChatReply):
            for receipt in value.receipts:
                self._record("本机安装回执", receipt)
            if value.answer:
                self._message("assistant", value.answer)
                self.notify("已收到回复。" + ("安装回执保存在「操作记录」。" if value.receipts else ""))
            else:
                self.notify("模型未能完成回复，请在「操作记录」查看本机安装回执。", True)
            return
        if not failed:
            try:
                result = self._render_result(name, value)
            except (RuntimeError, OSError, ValueError, tk.TclError):
                result = "操作已完成，列表刷新失败，请重新读取。"
                if isinstance(value, dict):
                    result += "\n" + display(value["result"])
            if isinstance(value, dict) and value.get("warning"):
                result += "\n" + value["warning"]
        else:
            cancelled = value.startswith("已取消")
            self._notice = "" if cancelled else "操作失败"
            if not cancelled:
                self._append_log(f"ERROR: {value}")
            result = {"Invalid tool arguments": "输入格式不正确，请检查名称、长度或字符。",
                      "Tool execution failed": "操作失败，请检查服务器日志、文件权限和磁盘空间。",
                      "Server is not running": "服务器尚未运行，请先启动。"
                      }.get(value, value)
            if name == "search_mods":
                self.catalog_tip.configure(text="查询失败，请检查网络和搜索词后重试。")
            if name == "/start" and value.startswith(("Server exited", "Server did not")):
                result = "未能启动。请检查许可协议和 Java 版本，点击「查看记录」查看详细日志。"
        is_error = failed and bool(self._notice)
        if failed or name not in {"mod_inventory", "list_snapshots"}:
            self._record("操作失败" if is_error else OPERATIONS.get(name, "本地指令"), result, is_error)
        if name.startswith("/") and self._current == "assistant":
            self.tabs.select(self.activity_page)
        self.notify(result, is_error)
        if name == "install_mod" and not failed:
            self.refresh_mods()
        if name == "/stop" and "仍未退出。" in result:
            self._notice = "正在等待服务器退出..."
            self._append_log(result)

    def _poll_events(self):
        for _ in range(150):
            try:
                event, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if event == "log":
                self._append_log(payload)
            elif event == "progress":
                self.notify(payload)
            elif event == "confirm":
                text, decision, answer = payload
                try:
                    answer.append(messagebox.askyesno("确认操作", text, parent=self.root, default="no"))
                finally:
                    decision.set()
            else:
                self._finish(*payload, event == "error")
                if self.close_after_stop:
                    if not self.backend.running():
                        self._destroy()
                        return
                    self.close_after_stop = False
        self._sync_controls()
        self._timer = self.root.after(100, self._poll_events)

    def _sync_controls(self):
        connected = self.controller is not None
        running = self.backend.running()
        state = (self.busy, self._action, connected, running, self._notice, self.hits.selection(),
                 self.installed.selection(), self.snapshots.selection(), self._game.get("eula"), self.prefs.revision,
                 self._current, self.backend.source, bool(self.session and self.session.agent))
        if state == self._last_state:
            return
        self._last_state = state
        active = connected and not self.busy
        offline = active and not running
        online = active and running
        enabled = {self.start_button: offline, self.stop_button: online,
                   self.actions["/list"]: online, self.actions["/save"]: online,
                   self.actions["/logs"]: active, self.actions["/backup"]: offline,
                   self.actions["/mods"]: active, self.actions["/backups"]: active,
                   self.announce_button: online, self.send: active, self.make_backup: offline,
                   self.install_button: offline and self.hits.selection(),
                   self.mod_files: active and self.installed.selection(),
                   self.summary: active, self.help_button: active, self.ai_button: not self.busy,
                   self.restore_button: offline and self.snapshots.selection(),
                   self.search_button: active and self.backend.source,
                   self.eula_button: offline and self._game and not self._game.get("eula"),
                   self.copy_button: connected, self.analyze: active and self.session.agent,
                   self.prefs.save: not self.busy, self.prefs.reload: active,
                   self.prefs.new_server: not running and not self.busy}
        for view, value in enabled.items():
            view.configure(state="normal" if value else "disabled")
        if not self.busy:
            if not running and self._notice.startswith("正在等待"):
                self._notice = ""
            self.status.set(self._notice or ("运行中" if running else "已停止" if connected else "待配置"))
        self.indicator.configure(bg="#fff0ef" if self._notice else TINT if running else PAPER,
                                 fg=RED if self._notice else BLUE if running else MUTED)
        if connected:
            self.setup_button.pack_forget()
            if not self.start_button.winfo_manager():
                self.start_button.pack(side="left", padx=(0, self.layout.screen.px(10)))
                self.stop_button.pack(side="left")
            self.hero_title.configure(text="服务器正在运行" if running else "准备好开服了" if self._game.get("eula") else "第一次启动前")
            hint = "关闭服务器时会自动保存世界进度。" if running else (
                "点击启动，等待服务器完成世界加载。" if self._game.get("eula") else "请先阅读下方的 Minecraft 许可协议。")
            if self._action == "/start":
                self.hero_title.configure(text="正在启动服务器…")
                hint = "首次加载世界可能需要几分钟。"
            elif self._action == "/stop" or self._notice.startswith("正在等待"):
                self.hero_title.configure(text="正在保存并关闭…")
                hint = "等待所有维度保存完成，请勿强制退出。"
            self.hero_hint.configure(text=f"内存上限 {self.controller.memory}   ·   {hint}")
        else:
            self.start_button.pack_forget()
            self.stop_button.pack_forget()
            self.setup_button.pack(side="left")
        if self._last_running != running:
            self.player_info.configure(text="点击「在线玩家」获取当前人数。" if running else "开服后可查询在线人数。")
            self._last_running = running

    @staticmethod
    def _trim(view: tk.Text, maximum: int):
        count = int(view.index("end-1c").split(".")[0])
        if count > maximum:
            view.delete("1.0", f"{count - maximum + 1}.0")
        view.see("end")
        view.configure(state="disabled")

    def _record(self, title: str, content: str, error: bool = False):
        self.activity.configure(state="normal")
        self.activity.insert("end", f"{datetime.now():%H:%M:%S}   {title}\n", "error" if error else "label")
        self.activity.insert("end", content + "\n\n")
        self._trim(self.activity, 1200)

    def _message(self, role: str, content: str):
        """The transcript is reserved for explicitly sent questions and model replies."""
        self.chat_hint.place_forget()
        self.chat.configure(state="normal")
        self.chat.insert("end", "你\n" if role == "user" else "AI 助手\n", (role, "author"))
        self.chat.insert("end", content + "\n", role)
        self.chat.insert("end", "\n", "gap")
        self._trim(self.chat, 1200)

    def _append_log(self, line: str):
        self.log.configure(state="normal")
        tag = "error" if "ERROR" in line else "warning" if "WARN" in line else ""
        self.log.insert("end", line.rstrip("\r\n") + "\n", tag)
        self._trim(self.log, 5000)

    def _destroy(self):
        self.layout.close()
        self.progress.stop()
        self.root.after_cancel(self._timer)
        if self.api:
            self.api.close()
        self.root.destroy()

    def _on_close(self):
        if self.busy or (self.controller and self.controller.actions.locked()):
            messagebox.showinfo("操作进行中", "请等待当前操作完成。", parent=self.root)
            return
        if self.backend.running() and not messagebox.askyesno(
                "服务器仍在运行", "正常关闭并保存服务器后退出？", parent=self.root):
            return
        if self.api:
            self.api.close()
            self.backend.api = None
        if self.backend.running():
            self.close_after_stop = True
            self._stop()
            return
        self._destroy()


def main(argv: list[str] | None = None) -> None:
    """Open settings instead of terminating when a beginner has no server yet."""
    parser = options("Minecraft server desktop controls")
    tokens = sys.argv[1:] if argv is None else argv
    path = profile_path()
    draft, warning = startup_profile(parser.parse_args(tokens) if tokens else None, path)
    enable_dpi_awareness()
    root = tk.Tk()
    ServerWindow(root, profile=draft, warning=warning, path=path)
    root.mainloop()
