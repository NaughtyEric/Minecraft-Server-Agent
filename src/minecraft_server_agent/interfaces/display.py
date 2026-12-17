"""Render Tk controls at the monitor's native resolution, including source launches."""

import ctypes
import sys
import tkinter as tk
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass
from tkinter import font as tkfont, ttk


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("bounds", wintypes.RECT),
                ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


def enable_dpi_awareness() -> None:
    """Opt into per-monitor rendering before creating Tk. Frozen builds use the manifest."""
    if sys.platform != "win32" or getattr(sys, "frozen", False):
        return
    user = ctypes.windll.user32
    if hasattr(user, "SetProcessDpiAwarenessContext"):
        if user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PerMonitorV2
            return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except AttributeError:
        user.SetProcessDPIAware()


@dataclass(frozen=True)
class Screen:
    """The current monitor's work area and effective DPI."""

    width: int
    height: int
    dpi: int

    @classmethod
    def read(cls, root: tk.Misc) -> "Screen":
        """Exclude the taskbar from available space when sizing a window."""
        width, height = root.winfo_screenwidth(), root.winfo_screenheight()
        dpi = round(root.winfo_fpixels("1i"))
        if sys.platform == "win32":
            user = ctypes.windll.user32
            hwnd = wintypes.HWND(root.winfo_id())
            if hasattr(user, "GetDpiForWindow"):
                dpi = user.GetDpiForWindow(hwnd) or dpi

            user.MonitorFromWindow.restype = wintypes.HANDLE
            monitor = user.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
            info = _MonitorInfo(ctypes.sizeof(_MonitorInfo))
            if user.GetMonitorInfoW(wintypes.HANDLE(monitor), ctypes.byref(info)):
                width, height = info.work.right - info.work.left, info.work.bottom - info.work.top
        return cls(width, height, dpi)

    @property
    def available(self) -> tuple[int, int]:
        """Allow for the non-client frame and a small margin on all four sides."""
        return self.width - round(32 * self.dpi / 96), self.height - round(54 * self.dpi / 96)

    @property
    def factor(self) -> float:
        """Fit the minimum layout even on a small screen with large text scaling."""
        width, height = self.available
        return min(self.dpi / 96, width / 980, height / 704)

    def px(self, logical: int) -> int:
        """Convert Windows logical pixels into physical pixels."""
        return round(logical * self.factor)

    @property
    def minimum(self) -> tuple[int, int]:
        return self.px(980), self.px(704)

    @property
    def initial(self) -> tuple[int, int]:
        width, height = self.available
        return min(width, self.px(1200)), min(height, self.px(796))


class WindowLayout:
    """Keep the original logical measurements, so repeated DPI changes never compound."""

    def __init__(self, root: tk.Tk | tk.Toplevel, style: Callable[[tk.Misc, Screen], None]):
        self.root = root
        self.style = style
        self.screen = Screen.read(root)
        self.rules: list[tuple[tk.Widget, str, dict]] = []
        self.fonts: dict[tuple[str, int, bool], tkfont.Font] = {}
        self.root.display_layout = self
        self._pending = None

    def font(self, family: str, size: int, bold: bool) -> tkfont.Font:
        """Use one native font per role, shared by controls and text tags."""
        key = family, size, bold
        if key not in self.fonts:
            self.fonts[key] = tkfont.Font(root=self.root, family=family, size=-self.screen.px(size),
                                          weight="bold" if bold else "normal")
        return self.fonts[key]

    def _record(self, view: tk.Widget) -> None:
        # Only record pixel options. Text and entry widths are character counts.
        keys = ()
        if isinstance(view, (tk.Frame, tk.Canvas)):
            keys = ("width", "height")
            if isinstance(view, tk.Frame):
                keys += ("padx", "pady")
        elif isinstance(view, (tk.Label, tk.Button, tk.Checkbutton)):
            keys = ("padx", "pady", "wraplength")
        elif isinstance(view, tk.Text):
            keys = ("padx", "pady", "spacing3")
        elif isinstance(view, tk.Entry) and not isinstance(view, ttk.Widget):
            keys = ("borderwidth",)
        options = {key: view.winfo_pixels(view[key]) for key in keys if str(view[key]) not in ("", "0")}
        if options:
            self.rules.append((view, "", options))
        manager = view.winfo_manager()
        if manager in ("pack", "grid"):
            layout = getattr(view, manager + "_info")()
            padding = {}
            for key in ("padx", "pady", "ipadx", "ipady"):
                value = layout[key]
                values = (value,) if isinstance(value, int) else tuple(map(int, view.tk.splitlist(value)))
                if any(values):
                    padding[key] = values if len(values) > 1 else values[0]
            if padding:
                self.rules.append((view, manager, padding))
        for child in view.winfo_children():
            self._record(child)

    def install(self) -> None:
        """Measure once at design size and reapply on a change of monitor."""
        for child in self.root.winfo_children():
            self._record(child)
        self._resize(self.screen)
        if sys.platform == "win32":
            self.root.bind("<Configure>", self._on_move, add="+")

    def _on_move(self, event: tk.Event) -> None:
        if event.widget is self.root and self._pending is None:
            self._pending = self.root.after_idle(self._check_monitor)

    def _check_monitor(self) -> None:
        self._pending = None
        screen = Screen.read(self.root)
        if screen != self.screen:
            self._resize(screen)

    def _resize(self, screen: Screen) -> None:
        self.screen = screen
        self.root.tk.call("tk", "scaling", screen.factor * 96 / 72)
        for (_, size, _), font in self.fonts.items():
            font.configure(size=-screen.px(size))
        self.root.minsize(*screen.minimum)
        if self.root.state() != "zoomed":
            width, height = screen.initial
            self.root.geometry(f"{width}x{height}")
        self.style(self.root, screen)
        for view, manager, options in self.rules:
            if manager and view.winfo_manager() != manager:
                continue  # Never remap a button hidden by the current server state.
            configure = getattr(view, manager + "_configure") if manager else view.configure
            configure(**{k: tuple(map(screen.px, v)) if isinstance(v, tuple) else screen.px(v)
                         for k, v in options.items()})

    def close(self) -> None:
        if self._pending is not None:
            self.root.after_cancel(self._pending)
        self.rules.clear()
