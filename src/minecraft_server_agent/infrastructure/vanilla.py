"""Acquire a vanilla Java server from Mojang's release manifest, never execute it."""

import hashlib
import json
import re
import urllib.request
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path

from app.filesystem.adapter import Workspace
from app.security.policy import FilePolicy
from app.tools.dispatcher import OperationError
from .modrinth import VERSION

MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
META = "https://piston-meta.mojang.com/v1/packages/"
CDN = "https://piston-data.mojang.com/v1/objects/"


class _DirectOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _get(url: str, maximum: int) -> bytes:
    try:
        with urllib.request.build_opener(_DirectOnly()).open(url, timeout=45) as response:
            data = response.read(maximum + 1)
    except (OSError, HTTPException) as exc:
        raise OperationError("无法连接 Minecraft 官方下载站，请检查网络并重试。") from exc
    if len(data) > maximum:
        raise OperationError("官方文件超过预期大小，已取消。")
    return data


def _verify(data: bytes, checksum: str) -> None:
    # The official version manifest publishes SHA-1 for both metadata and JARs.
    if hashlib.sha1(data).hexdigest() != checksum:
        raise OperationError("官方文件校验失败，未安装。")


@dataclass(frozen=True)
class VanillaRelease:
    """A pinned public release, shown to the operator before downloading."""

    version: str
    java: int
    size: int
    checksum: str

    def install(self, folder: Path) -> Path:
        """Use a user-selected empty directory and publish a verified file exclusively."""
        if (not re.fullmatch(VERSION, self.version) or not re.fullmatch("[0-9a-f]{40}", self.checksum)
                or type(self.size) is not int or not 0 < self.size <= 128 * 1024**2):
            raise OperationError("版本或下载大小异常。")
        root = folder.resolve(strict=True)
        if any(root.iterdir()):
            raise OperationError("请为新服务器选择一个空文件夹，已有的文件不会被覆盖。")
        data = _get(f"{CDN}{self.checksum}/server.jar", self.size)
        _verify(data, self.checksum)
        if len(data) != self.size or not data.startswith(b"PK\x03\x04"):
            raise OperationError("服务端文件大小或格式不符。")
        target = Path(f"minecraft-server-{self.version}.jar")
        temp = Path("server.jar.part")
        allowed = (target, temp)
        workspace = Workspace(root, FilePolicy(allowed, allowed))
        if any(root.iterdir()):
            raise OperationError("下载期间文件夹发生变化，请重新选择空目录。")
        with workspace.open(temp, create=True) as file:
            file.write(data)
        workspace.move(temp, target)
        return root / target


def resolve_vanilla(version: str = "") -> VanillaRelease:
    """Choose the latest stable release or an exact stable version, never a snapshot."""
    if version and not re.fullmatch(VERSION, version):
        raise OperationError("请填写正式游戏版本，如 1.21.11，留空使用最新版。")
    try:
        manifest = json.loads(_get(MANIFEST, 2 * 1024**2))
        requested = version or manifest["latest"]["release"]
        if not re.fullmatch(VERSION, requested):
            raise ValueError
        item = next((item for item in manifest["versions"] if item["type"] == "release"
                     and item["id"] == requested), None)
        if not item:
            raise OperationError("找不到该正式版，请检查版本号或留空使用最新版。")
        digest = item["sha1"]
        url = f"{META}{digest}/{requested}.json"
        if not re.fullmatch("[0-9a-f]{40}", digest) or item["url"] != url:
            raise ValueError
        raw = _get(url, 2 * 1024**2)
        _verify(raw, digest)
        metadata = json.loads(raw)
        server = metadata["downloads"]["server"]
        checksum, size = server["sha1"], server["size"]
        java = metadata["javaVersion"]["majorVersion"]
        if (metadata["id"] != requested or metadata["type"] != "release"
                or not re.fullmatch("[0-9a-f]{40}", checksum)
                or server["url"] != f"{CDN}{checksum}/server.jar"
                or type(size) is not int or not 0 < size <= 128 * 1024**2
                or type(java) is not int or not 1 <= java <= 99):
            raise ValueError
        return VanillaRelease(requested, java, size, checksum)
    except (KeyError, TypeError, ValueError) as exc:
        raise OperationError("官方版本信息不完整，无法自动下载该版本。") from exc
