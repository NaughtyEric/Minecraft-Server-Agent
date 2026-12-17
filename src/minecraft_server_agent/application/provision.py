"""Local setup wizard actions. Deliberately separate from agent and Bot tools."""

import os
import re
import subprocess
from pathlib import Path

from app.tools.dispatcher import OperationError
from ..infrastructure.vanilla import resolve_vanilla
from .operations import Confirm


def java_major(java: str) -> int | None:
    """Probe the Java runtime that was explicitly selected by the operator."""
    try:
        result = subprocess.run([java, "-version"], timeout=8, capture_output=True,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(rb'version "(?:1\.)?(\d+)', result.stderr + result.stdout)
    return int(match[1]) if match and result.returncode == 0 else None


def create_vanilla(folder: Path, version: str, java: str, confirm: Confirm) -> Path:
    """Obtain operator approval for one specific server release in an empty folder."""
    if any(folder.iterdir()):
        raise OperationError("请为新服务器选择一个空文件夹。")
    release = resolve_vanilla(version)
    current = java_major(java)
    if current is None or current < release.java:
        found = f"当前 Java 为 {current}" if current else "尚未找到 Java"
        raise OperationError(f"{found}。游戏 {release.version} 需要 Java {release.java} 或更高版本，请先安装或选择。")
    if not confirm("create_vanilla", {"游戏版本": release.version, "Java": current,
                                      "文件大小": f"{release.size / 1024**2:.1f} MiB",
                                      "保存位置": str(folder), "来源": "piston-data.mojang.com"}):
        raise OperationError("已取消下载。")
    return release.install(folder)
