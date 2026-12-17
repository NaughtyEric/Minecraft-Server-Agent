"""Shared Windows-style controls and native-resolution dashboard graphics."""

import sys
import tkinter as tk
from collections.abc import Callable
from tkinter import font as tkfont, ttk

from .display import Screen

INK = "#102d52"
DARK = "#122744"
TEXT = "#182c45"
MUTED = "#516780"
BLUE = "#005fb8"
TINT = "#e8f2ff"
SKY = "#e2f2ff"
PAPER = "#f3f7fc"
BORDER = "#d6e2f0"
RED = "#a52b32"
FONT = "Microsoft YaHei UI"


def font(parent, size=14, bold=False, family=FONT) -> tkfont.Font:
    """Select a named font, with sizes expressed in Windows logical pixels."""
    return parent.winfo_toplevel().display_layout.font(family, size, bold)


def configure_style(root, screen: Screen) -> None:
    """Size ttk theme elements that Tk otherwise leaves in unscaled pixels."""
    style = ttk.Style(root)
    px = screen.px
    normal, strong = font(root), font(root, bold=True)
    root.option_add("*Font", normal)
    root.option_add("*TCombobox*Listbox.font", normal)
    root.option_add("*selectBackground", BLUE)
    root.option_add("*selectForeground", "white")
    style.configure(".", font=normal, background="white", foreground=TEXT,
                    bordercolor=BORDER, lightcolor="white", darkcolor=BORDER, focuscolor=BLUE)
    style.configure("TNotebook", background=PAPER, borderwidth=0, tabmargins=0)
    style.configure("TNotebook.Tab", font=strong, background=PAPER, borderwidth=0, focuscolor=TINT)
    style.map("TNotebook.Tab", padding=[("selected", (px(23), px(12))), ("!selected", (px(23), px(12)))],
              background=[("selected", "white"), ("active", TINT), ("!selected", PAPER)],
              foreground=[("selected", BLUE), ("!selected", MUTED)],
              lightcolor=[("selected", "white")], bordercolor=[("selected", "white")])
    style.configure("TCombobox", arrowsize=px(16), arrowcolor=BLUE, padding=px(5), bordercolor="#b8cadd",
                    fieldbackground="white", background="white", lightcolor="white", darkcolor="white")
    style.map("TCombobox", fieldbackground=[("readonly", "white")], foreground=[("readonly", TEXT)],
              background=[("active", TINT), ("readonly", "white")], bordercolor=[("focus", BLUE)])
    style.configure("Vertical.TScrollbar", arrowsize=px(13), background="#cfdded", troughcolor=PAPER,
                    arrowcolor=MUTED, bordercolor=PAPER, lightcolor=PAPER, darkcolor=PAPER)
    style.configure("Horizontal.TProgressbar", background=BLUE, troughcolor=TINT, thickness=px(4),
                    borderwidth=0, lightcolor=BLUE, darkcolor=BLUE)
    style.configure("MC.Treeview", rowheight=px(40), font=normal, fieldbackground="white",
                    foreground=TEXT, background="white", borderwidth=0, indent=px(8))
    style.configure("MC.Treeview.Heading", font=strong, padding=(px(8), px(8)),
                    background=PAPER, foreground=INK, relief="flat")
    style.map("MC.Treeview", background=[("selected", "#d4e9ff")], foreground=[("selected", INK)])


def label(parent, text="", *, size=14, bold=False, color=TEXT, **kw) -> tk.Label:
    return tk.Label(parent, text=text, fg=color, bg=parent["bg"], anchor="w", justify="left",
                    font=font(parent, size, bold), bd=0, **kw)


def heading(parent, title: str, glyph: str, size=19) -> None:
    """Use the built-in Windows icon font when present, leaving text intact elsewhere."""
    line = row(parent)
    if sys.platform == "win32":
        icon = tk.Label(line, text=glyph, font=font(line, size, family="Segoe MDL2 Assets"),
                        bg=line["bg"], fg=BLUE, bd=0)
        icon.pack(side="left", padx=(0, 9))
    label(line, title, size=size, bold=True, color=INK).pack(side="left")


class ActionButton(tk.Button):
    """Retain native keyboard behavior and make unavailable actions visibly neutral."""

    def __init__(self, parent, text, command, kind, **kw):
        colors = {"soft": (TINT, BLUE, "#d6eaff"), "solid": (BLUE, "white", "#004f9e"),
                  "plain": ("white", BLUE, TINT), "danger": ("#fff0ef", RED, "#ffdfdd"),
                  "dim": ("#233d5f", "white", "#305785")}
        self._base, fg, self._hover = colors[kind]
        super().__init__(parent, text=text, command=command, relief="flat", bd=0, padx=16, pady=7,
                         cursor="hand2", font=font(parent, 14, kind == "solid"), highlightthickness=0,
                         disabledforeground="#718096", bg=self._base, fg=fg,
                         activebackground=self._hover, activeforeground=fg, **kw)
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)

    def _enter(self, _):
        if self["state"] != "disabled":
            self.configure(bg=self._hover)

    def _leave(self, _):
        if self["state"] != "disabled":
            self.configure(bg=self._base)

    def configure(self, cnf=None, **kw):
        if "state" in kw:
            disabled = kw["state"] == "disabled"
            kw.update(bg="#eef2f7" if disabled else self._base, cursor="arrow" if disabled else "hand2")
        return super().configure(cnf, **kw)


def button(parent, text: str, command: Callable, kind: str = "soft", **kw) -> tk.Button:
    return ActionButton(parent, text, command, kind, **kw)


def panel(parent, padding=22) -> tk.Frame:
    return tk.Frame(parent, bg="white", padx=padding, pady=padding,
                    highlightthickness=1, highlightbackground=BORDER)


def row(parent, *, gap=0) -> tk.Frame:
    frame = tk.Frame(parent, bg=parent["bg"])
    frame.pack(fill="x", pady=(gap, 0))
    return frame


def entry(parent, variable=None, **kw) -> tk.Entry:
    return tk.Entry(parent, textvariable=variable, relief="flat", bd=5, highlightthickness=1,
                    highlightbackground="#b8cadd", highlightcolor=BLUE, bg="white",
                    fg=TEXT, font=font(parent), insertbackground=BLUE, **kw)


def table(parent, columns: list[tuple[str, int]]) -> ttk.Treeview:
    holder = tk.Frame(parent, bg="white")
    holder.pack(fill="both", expand=True, pady=(14, 12))
    names = [name for name, _ in columns]
    view = ttk.Treeview(holder, columns=names, show="headings", selectmode="browse",
                        height=4, style="MC.Treeview")
    px = parent.winfo_toplevel().display_layout.screen.px
    for name, width in columns:
        view.heading(name, text=name, anchor="w")
        view.column(name, width=px(width), minwidth=px(50), stretch=True)
    scrollbar = ttk.Scrollbar(holder, command=view.yview)
    scrollbar.pack(side="right", fill="y")
    view.configure(yscrollcommand=scrollbar.set)
    view.pack(side="left", fill="both", expand=True)
    return view


def text_view(parent, dark=False) -> tk.Text:
    holder = tk.Frame(parent, bg=parent["bg"])
    holder.pack(fill="both", expand=True)
    view = tk.Text(holder, width=1, height=1, wrap="char", state="disabled", relief="flat",
                   bd=0, padx=12, pady=10, spacing3=3, undo=False,
                   font=font(parent, family="Consolas") if dark else font(parent),
                   bg=DARK if dark else "white", fg="#dae9ff" if dark else TEXT)
    vertical = ttk.Scrollbar(holder, orient="vertical", command=view.yview)
    vertical.pack(side="right", fill="y")
    view.configure(yscrollcommand=vertical.set)
    view.pack(fill="both", expand=True)
    view.tag_configure("label", foreground=BLUE, font=font(parent, bold=True))
    view.tag_configure("error", foreground="#ff9c88" if dark else RED)
    view.tag_configure("warning", foreground="#f7cf7b")
    return view


def logo(parent) -> tk.Canvas:
    mark = tk.Canvas(parent, width=36, height=40, bg=parent["bg"], highlightthickness=0)

    def draw(event):
        mark.delete("all")
        for shade, points in [
            ("#70c4ff", (1, 10, 18, 1, 35, 10, 18, 19)),
            ("#1478dc", (1, 10, 18, 19, 18, 38, 1, 29)),
            ("#064fbe", (18, 19, 35, 10, 35, 29, 18, 38)),
        ]:
            mark.create_polygon(*(round(x * event.width / 36) for x in points), fill=shade)
    mark.bind("<Configure>", draw)
    return mark


def landscape(parent) -> tk.Canvas:
    """Draw the blue alpine scene directly at native resolution, with integer pixel edges."""
    canvas = tk.Canvas(parent, bg=SKY, width=1, height=1, highlightthickness=0)
    canvas.bind("<Configure>", lambda event: _paint_scene(canvas, event.width, event.height))
    return canvas


def _paint_scene(canvas: tk.Canvas, width: int, height: int) -> None:
    canvas.delete("all")
    unit = min(width / 126, height / 50)

    def rect(x, y, w, h, color):
        canvas.create_rectangle(width + round((x - 150) * unit), round(y * height / 50),
                                width + round((x + w - 150) * unit), round((y + h) * height / 50),
                                fill=color, outline="")

    # Blend the landscape into the plain background under the launch controls.
    for i in range(96):
        color = f"#{226 - round(52*i/95):02x}{242 - round(24*i/95):02x}ff"
        rect(26+i, 0, 125-i, 50, color)
    for x, y in [(28, 12), (60, 5), (127, 6), (97, 16)]:
        rect(x, y, 14, 2, "#f6fcff")
        rect(x+4, y-2, 5, 2, "#f6fcff")
        rect(x+9, y-1, 3, 2, "#f6fcff")
    rect(105, 4, 12, 12, "#fff8d9")
    rect(106, 5, 10, 10, "#fffdf3")

    def peak(x, y, shadow, face):
        for step in range(0, 34-y, 2):
            half = (step * 3) // 2
            rect(x-half, y+step, half+2, 2, "#fbfdff" if step < 7 else face)
            rect(x+2, y+step, half+2, 2, "#d9edff" if step < 6 else shadow)
        rect(x-7, y+8, 3, 2, "white")
        rect(x-4, y+8, 2, 4, "white")
        rect(x+1, y+8, 2, 2, "#d9edff")

    peak(51, 19, "#a1c9f5", "#c6e0fb")
    peak(98, 18, "#7eb3ed", "#b1d6fc")
    peak(77, 10, "#75ace7", "#a7cdf7")
    peak(137, 14, "#569be1", "#8ec1f6")
    for i in range(7):
        rect(40 - i * 3, 28 + i, 52 + i * 4, 1, "#79b5ee")
        rect(104 - i * 3, 28 + i, 50 + i * 3, 1, "#5798de")
    rect(20, 34, 130, 16, "#8dd0ff")
    for i in range(4):
        rect(20, 38+i*3, 130, 2, "#77bff5")
        rect(80+i*3, 38+i*3, 10-i, 1, "#d1f4ff")
    for x, y, w in [(65, 35, 17), (55, 39, 8), (72, 42, 8), (51, 46, 12), (85, 48, 12)]:
        rect(x, y, w, 1, "#ddf5ff")

    def pine(x, base, size, color, lit):
        rect(x, base-size, 1, size, "#135490")
        for i in range(size-2):
            half = int(i * .25) + (i % 4) // 2
            rect(x-half, base-size+i, 2*half+1, 1, color)
            if i % 4 in (0, 1):
                rect(x-half, base-size+i, half+1, 1, lit)
    for x, size in [(40, 10), (46, 16), (53, 12), (61, 8), (97, 10), (128, 12), (138, 19)]:
        pine(x, 35, size, "#286fc3", "#579fe4")
    for i, shade in enumerate(("#e5f7ff", "#538bc6", "#3169ae", "#1f569f", "#174785")):
        rect(93 + i * 5, 36 + i * 3, 70, 3, shade)
    # Warm windows on a snow-covered lakeside cabin.
    rect(102, 26, 24, 10, "#915937")
    rect(114, 26, 12, 10, "#694437")
    rect(120, 18, 3, 7, "#795339")
    for i in range(8):
        rect(108-i, 19+i, 13+i*2, 1, "#275698")
        rect(108-i, 19+i, i*2+1, 1, "#b77842")
        rect(108-i, 18+i, 14, 1, "#a8dafa")
        rect(107-i, 18+i, 3, 1, "#ffffff")
    rect(114, 26, 14, 1, "#ecfaff")
    rect(104, 29, 4, 4, "#ffdc83")
    rect(110, 29, 3, 7, "#4b3e43")
    for x in (116, 121):
        rect(x, 29, 3, 4, "#ffb34e")
        rect(x, 29, 3, 1, "#ffe290")
    for x, y in [(121, 16), (123, 14), (125, 11)]:
        rect(x, y, 3, 1, "#f5fcff")
    for x, base, size in [(130, 39, 20), (141, 42, 27), (149, 45, 18), (35, 39, 13), (40, 41, 8)]:
        pine(x, base, size, "#164a93", "#3485cf")
    for i in range(6):
        rect(15, 37+i*3, 33+i*4, 3, "#f7fcff" if i == 0 else "#4d91db")
        rect(0, 24+i*5, 19+i*2, 5, SKY)
    for i in range(8):
        rect(0, 36+i*2, 19+i*4, 2, SKY)
