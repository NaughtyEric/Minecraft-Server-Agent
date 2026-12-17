"""Button-led surfaces for common hosting tasks."""

import tkinter as tk
import webbrowser
from tkinter import ttk
from typing import TYPE_CHECKING

from .widgets import (BLUE, BORDER, DARK, INK, MUTED, PAPER, SKY, TINT, button, entry,
                      font, heading, label, landscape, panel, row, table, text_view)

if TYPE_CHECKING:
    from .desktop import ServerWindow


def _columns(page, weights=(1, 1)):
    body = tk.Frame(page, bg=PAPER)
    body.pack(fill="both", expand=True)
    body.rowconfigure(0, weight=1)
    for index, weight in enumerate(weights):
        body.columnconfigure(index, weight=weight, uniform="column")
    return body


def home(w: "ServerWindow", page):
    """Guide the host through selecting, starting and joining a local server."""
    hero = tk.Frame(page, bg=SKY, height=200)
    hero.pack(fill="x", pady=(0, 18))
    hero.pack_propagate(False)
    landscape(hero).place(relx=1, rely=1, anchor="se", relheight=1, relwidth=.58)
    info = tk.Frame(hero, bg=SKY)
    info.pack(side="left", padx=28)
    w.server_type = label(info, "MINECRAFT   /   JAVA", size=13, color=BLUE, bold=True)
    w.server_type.pack(anchor="w")
    w.hero_title = label(info, "准备你的第一个世界", size=30, bold=True, color=INK)
    w.hero_title.pack(anchor="w", pady=(4, 3))
    w.hero_hint = label(info, "先在设置中选择服务端。", color="#355376")
    w.hero_hint.pack(anchor="w")
    actions = row(info, gap=18)
    w.start_button = button(actions, "启动服务器", w._start, "solid", width=12)
    w.stop_button = button(actions, "保存并关闭", w._stop, "solid", width=12)
    w.start_button.pack(side="left", padx=(0, 10))
    w.stop_button.pack(side="left")
    w.actions["/start"], w.actions["/stop"] = w.start_button, w.stop_button
    w.setup_button = button(actions, "选择服务端", lambda: w.show("settings"), "solid")
    body = _columns(page, (11, 10))
    controls = panel(body, 20)
    controls.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    heading(controls, "日常管理", "\ue9e9")
    w.player_info = label(controls, "开服后可查询在线人数。", color=MUTED, width=1)
    w.player_info.pack(fill="x", pady=(4, 0))
    quick = row(controls, gap=10)
    for i, (title, cmd) in enumerate([("在线玩家", "/list"), ("保存世界", "/save"),
                                      ("查看摘要", "/logs"), ("创建备份", "/backup")]):
        view = button(quick, title, lambda c=cmd: w.quick_action(c))
        view.grid(row=i//2, column=i%2, padx=(0, 10) if i%2 == 0 else 0, pady=(0, 8), sticky="ew")
        quick.columnconfigure(i%2, weight=1, uniform="quick")
        w.actions[cmd] = view
    label(controls, "发送广播", bold=True).pack(anchor="w", pady=(4, 6))
    announce = row(controls)
    w.broadcast = entry(announce, width=12)
    w.broadcast.pack(side="left", fill="x", expand=True, ipady=3)
    w.broadcast.bind("<Return>", lambda _: w.announce())
    w.announce_button = button(announce, "发送", w.announce, "solid")
    w.announce_button.pack(side="right", padx=(8, 0))
    invite = tk.Frame(controls, bg=TINT, padx=14, pady=10)
    invite.pack(fill="x", side="bottom", pady=(14, 0))
    w.ai_button = button(invite, "连接 AI", w.home_ai, "solid")
    w.ai_button.pack(side="right", padx=(8, 0))
    w.ai_title = label(invite, "AI 开服助手  ·  可选", color=INK, bold=True)
    w.ai_title.pack(anchor="w")
    w.ai_hint = label(invite, "让 AI 帮你读懂日志、排查开服问题。", color=MUTED, size=13)
    w.ai_hint.pack(anchor="w", pady=(2, 0))
    guide = panel(body, 20)
    guide.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
    heading(guide, "第一次开服", "\ue82d")
    for n, title, action, fn in [
        (1, "选择服务端与 Java", "去设置", lambda: w.show("settings")),
        (2, "阅读 Minecraft 许可协议", "阅读协议", lambda: webbrowser.open("https://www.minecraft.net/zh-hans/eula")),
        (3, "启动成功后，在本机加入", "复制地址", w.copy_address),
    ]:
        if n > 1:
            tk.Frame(guide, bg=BORDER, height=1).pack(fill="x", pady=(9, 0))
        line = row(guide, gap=10)
        number = label(line, str(n), color=BLUE, bold=True, padx=8, pady=2)
        number.configure(bg=TINT)
        number.pack(side="left", padx=(0, 10))
        label(line, title, bold=True).pack(side="left")
        view = button(line, action, fn, "soft")
        view.pack(side="right")
        if n == 1:
            w.jar_info = label(guide, color=MUTED, width=1)
            w.jar_info.pack(fill="x", padx=(36, 0), pady=(3, 0))
        elif n == 2:
            choice = row(guide, gap=3)
            w.eula_info = label(choice, color=MUTED)
            w.eula_info.pack(side="left", padx=(36, 0))
            w.eula_button = button(choice, "我已阅读并同意", lambda: w.tool("accept_eula"), "plain")
            w.eula_button.pack(side="right")
        else:
            w.copy_button = view
            w.address = label(guide, color=MUTED)
            w.address.pack(anchor="w", padx=(36, 0), pady=(4, 0))

    def fit_banner(event):
        # Give the controls their requested height even on compact laptop displays.
        px = w.layout.screen.px
        available = event.height - max(controls.winfo_reqheight(), guide.winfo_reqheight()) - px(22)
        height = max(info.winfo_reqheight() + px(10), min(px(220), available))
        hero.configure(height=height)

    page.bind("<Configure>", fit_banner)


def mods(w: "ServerWindow", page):
    """Browse compatible releases and install the selected project."""
    header = row(page)
    label(header, "模组中心", size=24, color=INK, bold=True).pack(side="left")
    w.mod_hint = label(header, color=MUTED)
    w.mod_hint.pack(side="left", padx=16)
    button(header, "版本设置", lambda: w.show("settings")).pack(side="right")
    notice = tk.Frame(page, bg="#fff4da", padx=16, pady=10)
    notice.pack(fill="x", pady=(12, 0))
    w.mod_notice = label(notice, "实验功能 · 暂停开发", bold=True, color="#825000")
    w.mod_notice.pack(side="left", padx=(0, 16))
    label(notice, "现有搜索和安装仍可使用。安装前请核对版本、依赖和备份。", color="#734d18").pack(side="left")
    search = row(page, gap=15)
    w.query = entry(search)
    w.query.pack(side="left", expand=True, fill="x", ipady=3)
    w.query.bind("<Return>", lambda _: w.search())
    w.search_button = button(search, "搜索 Modrinth", w.search, "solid")
    w.search_button.pack(side="left", padx=(10, 0))
    for keyword in ("Lithium", "Fabric API"):
        button(search, keyword, lambda k=keyword: w.search(k)).pack(side="left", padx=(8, 0))
    tk.Frame(page, height=14, bg=PAPER).pack()
    body = _columns(page, (3, 2))
    catalog = panel(body, 16)
    catalog.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    label(catalog, "兼容的模组", size=18, bold=True).pack(anchor="w")
    w.catalog_tip = label(catalog, "输入模组名称，或点击上方的示例搜索。", color=MUTED)
    w.catalog_tip.pack(anchor="w")
    foot = row(catalog)
    foot.pack_configure(side="bottom")
    w.install_button = button(foot, "安装选中模组", w.install, "solid")
    w.install_button.pack(side="right")
    label(foot, "请先停服，安装前会自动备份。", color=MUTED).pack(side="left")
    w.hits = table(catalog, [("模组名称", 150), ("项目标识", 120), ("下载量", 84)])
    w.hits.bind("<<TreeviewSelect>>", lambda _: w._sync_controls())
    current = panel(body, 16)
    current.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
    bar = row(current)
    label(bar, "已安装", size=18, bold=True).pack(side="left")
    w.actions["/mods"] = button(bar, "刷新列表", w.refresh_mods)
    w.actions["/mods"].pack(side="right")
    w.mods_tip = label(current, "点击刷新查看服务端的模组文件。", color=MUTED)
    w.mods_tip.pack(anchor="w")
    files = row(current)
    files.pack_configure(side="bottom")
    w.mod_files = button(files, "查看文件", w.show_mod_files)
    w.mod_files.pack(side="right")
    label(files, "同 ID 合并显示", color=MUTED, size=13).pack(side="left")
    w.installed = table(current, [("模组", 145), ("版本 / 文件", 100)])
    w.installed.tag_configure("multiple", foreground="#825000", background="#fff4da")
    w.installed.bind("<<TreeviewSelect>>", lambda _: w._sync_controls())
    w.installed.bind("<Double-1>", lambda _: w.show_mod_files())


def backups(w: "ServerWindow", page):
    """Restore an explicit snapshot without typing a timestamp."""
    top = row(page)
    label(top, "存档备份", size=24, color=INK, bold=True).pack(side="left")
    w.make_backup = button(top, "创建备份", lambda: w.tool("create_snapshot"), "solid")
    w.make_backup.pack(side="right")
    w.actions["/backups"] = button(top, "刷新列表", lambda: w.tool("list_snapshots"))
    w.actions["/backups"].pack(side="right", padx=10)
    box = panel(page)
    box.pack(fill="both", expand=True, pady=(16, 0))
    label(box, "备份包含默认世界、模组和主要配置。创建或恢复备份前，请先保存并关闭服务器。", color=MUTED).pack(anchor="w")
    bottom = row(box)
    bottom.pack_configure(side="bottom")
    w.restore_button = button(bottom, "恢复选中备份", w.restore, "danger")
    w.restore_button.pack(side="right")
    w.backups_tip = label(bottom, "恢复会替换当前游戏进度，并为现在的状态另存一份备份。", color=MUTED)
    w.backups_tip.pack(side="left")
    w.snapshots = table(box, [("创建时间（本地）", 220), ("备份编号", 320)])
    w.snapshots.bind("<<TreeviewSelect>>", lambda _: w._sync_controls())


def assistant(w: "ServerWindow", page):
    """Keep operational events on the left and human/AI conversation on the right."""
    body = _columns(page, (10, 11))
    side = tk.Frame(body, bg=PAPER)
    side.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    tools = row(side)
    tools.pack_configure(side="bottom", pady=(10, 0))
    w.summary = button(tools, "提取摘要", lambda: w._run_action("/logs"))
    w.summary.pack(side="left")
    w.help_button = button(tools, "查看指令", lambda: w._run_action("/help"))
    w.help_button.pack(side="left", padx=8)
    w.tabs = ttk.Notebook(side)
    w.tabs.pack(fill="both", expand=True)
    console = tk.Frame(w.tabs, bg=DARK, padx=6, pady=6)
    w.activity_page = tk.Frame(w.tabs, bg="white", padx=6, pady=6)
    w.tabs.add(console, text="服务器日志")
    w.tabs.add(w.activity_page, text="操作记录")
    w.log = text_view(console, dark=True)
    w.activity = text_view(w.activity_page)
    chat = panel(body, 14)
    chat.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
    bar = row(chat)
    w.assistant_label = label(bar, "AI 助手", size=18, bold=True)
    w.assistant_label.pack(side="left", padx=4)
    button(bar, "助手设置", w.open_model).pack(side="right")
    bottom = row(chat)
    bottom.pack_configure(side="bottom", pady=(10, 0))
    w.send = button(bottom, "发送", w._submit, "solid")
    w.send.pack(side="right")
    w.input = entry(bottom, width=16)
    w.input.pack(side="left", fill="x", expand=True, ipady=3, padx=(0, 10))
    w.input.bind("<Return>", lambda _: w._submit())
    w.input.bind("<Up>", lambda _: w._recall(-1))
    w.input.bind("<Down>", lambda _: w._recall(1))
    tools = row(chat)
    tools.pack_configure(side="bottom", pady=(10, 0))
    w.analyze = button(tools, "填入日志分析问题", lambda: w._prefill("请检查近期日志，解释问题并给出建议。只读，不执行修改。"))
    w.analyze.pack(side="left")
    label(tools, "按 Enter 发送", size=13, color=MUTED).pack(side="right", padx=5)
    holder = tk.Frame(chat, bg=PAPER)
    holder.pack(fill="both", expand=True, pady=(12, 0))
    w.chat = text_view(holder)
    w.chat.configure(bg=PAPER, spacing3=0)
    w.chat_hint = label(holder, "连接 AI 后，在下方输入你的问题。\n本地指令的结果显示在左侧操作记录。", color=MUTED)
    w.chat_hint.configure(justify="center")
    w.chat_hint.place(relx=.5, rely=.45, anchor="center")

    def style_chat(_):
        px = w.layout.screen.px
        for role, bg, side in [("user", "#d6ebff", "right"), ("assistant", "white", "left")]:
            w.chat.tag_configure(role, background=bg, justify=side,
                                 lmargin1=px(12), lmargin2=px(12), rmargin=px(12),
                                 lmargincolor=bg, rmargincolor=bg, spacing2=px(3), spacing3=px(9))
        w.chat.tag_configure("author", font=font(chat, 13, True), foreground=BLUE,
                             spacing1=px(8), spacing3=px(3))
        w.chat.tag_configure("gap", font=font(chat, 7))

    w.chat.bind("<Configure>", style_chat)
    style_chat(None)
