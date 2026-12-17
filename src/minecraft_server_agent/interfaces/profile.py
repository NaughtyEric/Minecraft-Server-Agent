"""Desktop preferences kept outside the server. Secrets are opt-in and user-bound."""

import argparse
import base64
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

from app.agent.llm import ChatCompletionsClient
from app.agent.runtime import resolve_engine
from app.config.settings import load_api_config
from ..infrastructure.modrinth import Modrinth, mod_source


def profile_path() -> Path:
    """Keep UI settings outside Minecraft's world, backup and mod directories."""
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".config")
    return base / "MCAgent" / "desktop.json"


def discover_jar() -> str:
    """Only preselect an unambiguous server. Never start it automatically."""
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()
    matches = list((base / "minecraft").glob("*.jar"))
    return str(matches[0].resolve()) if len(matches) == 1 and matches[0].is_file() else ""


def _protect(data: bytes, *, decrypt: bool = False) -> bytes:
    """Use Windows DPAPI in the current user's context with no interactive prompts."""
    import ctypes
    from ctypes import wintypes

    if os.name != "nt":
        raise ValueError("当前系统不支持加密记住密钥。")

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]

    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.addressof(buffer))
    result = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise OSError("Windows 无法处理保存的凭据。")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(result.data))


class Profile(BaseModel):
    """Local operator settings. Sensitive fields never appear in JSON or repr."""

    model_config = ConfigDict(extra="forbid", strict=True)
    jar: str = ""
    java: str = "java"
    memory: str = "2G"
    version: str = ""
    loader: str = ""
    engine: str = "auto"
    model: str = ""
    url: str = ""
    use_model: bool = False
    api_key: str = Field("", exclude=True, repr=False)
    use_bot: bool = False
    port: str = "8765"
    control: bool = False
    token: str = Field("", exclude=True, repr=False)
    remember: bool = False

    def server(self) -> tuple[Path, Modrinth | None]:
        """Check local paths and launch options before replacing a working session."""
        jar = Path(self.jar).expanduser()
        if not self.jar or jar.suffix.lower() != ".jar" or not jar.is_file():
            raise ValueError("请在「服务器」中选择一个服务端 JAR 文件。")
        if not re.fullmatch(r"[1-9]\d{0,4}[MG]", self.memory):
            raise ValueError("请填写内存上限，例如 2G 或 1024M。")
        if not self.java or not shutil.which(self.java):
            raise ValueError("找不到 Java，请安装 Java 或选择 java.exe。")
        if self.version and not self.loader:
            if jar.name == f"minecraft-server-{self.version}.jar":
                return jar.resolve(), None
            if mod_source(jar.name):
                return jar.resolve(), mod_source(jar.name, self.version)
        if bool(self.version) != bool(self.loader):
            raise ValueError("游戏版本和加载器需同时填写，或都留空自动识别。")
        return jar.resolve(), mod_source(jar.name, self.version or None, self.loader or None)

    def client(self) -> ChatCompletionsClient | None:
        """Only initialize a configured model. Do not make a request here."""
        resolve_engine(self.engine)
        if self.use_model and (not self.model or not self.api_key or not self.url):
            raise ValueError("请在「AI 助手」中填写模型名称、接口地址和密钥，或关闭助手。")
        if not self.url:
            return None
        try:
            parsed = urlsplit(self.url)
            if parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
                raise ValueError
            if (not parsed.hostname or parsed.port == 0 or not self.api_key.isprintable()
                    or parsed.username is not None or parsed.password is not None
                    or parsed.query or parsed.fragment or not self.url.isprintable()):
                raise ValueError
            if not self.use_model:
                return None
            return ChatCompletionsClient(self.api_key, self.url, self.model)
        except ValueError:
            raise ValueError("请检查模型地址和密钥。远程模型需使用 HTTPS，本机可用 HTTP。") from None

    def api_port(self) -> int | None:
        """Validate the loopback listener without opening sockets."""
        if not self.use_bot:
            return None
        if not re.fullmatch(r"[0-9]{1,5}", self.port) or not 1 <= int(self.port) <= 65535:
            raise ValueError("本机接口端口应在 1 到 65535 之间。")
        if (len(self.token) < 32 or not self.token.isascii() or not self.token.isprintable()
                or " " in self.token):
            raise ValueError("请在「Bot 接口」中生成一个令牌，或输入至少 32 位无空格的英文令牌。")
        return int(self.port)

    def save(self, path: Path) -> None:
        """Publish validated preferences atomically, never write plaintext credentials."""
        self.client()
        self.api_port()
        data = self.model_dump()
        if self.remember:
            secrets = json.dumps([self.url, self.api_key, self.token]).encode()
            data["protected"] = base64.b64encode(_protect(secrets)).decode("ascii")
        else:
            data.update(use_model=False, use_bot=False, control=False)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            temp = Path(tmp.name)
            tmp.write(json.dumps(data, ensure_ascii=False, indent=2).encode())
        try:
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)

    @classmethod
    def load(cls, path: Path) -> "Profile":
        """Reject unprotected secrets and restore only user-bound credentials."""
        if not path.is_file():
            return cls(jar=discover_jar())
        with path.open("rb") as file:
            data = json.loads(file.read(65537))
        if not isinstance(data, dict) or "api_key" in data or "token" in data:
            raise ValueError("无效的桌面设置。")
        protected = data.pop("protected", None)
        if protected and data.get("remember"):
            decoded = _protect(base64.b64decode(protected, validate=True), decrypt=True)
            url, key, token = json.loads(decoded)
            if url != data.get("url"):
                raise ValueError("模型地址已变更，请重新输入密钥。")
            data.update(api_key=key, token=token)
        else:
            data.update(use_model=False, use_bot=False, control=False)
        return cls.model_validate(data)


def startup_profile(args: argparse.Namespace | None, path: Path) -> tuple[Profile, str]:
    """Interactive launch restores preferences. CLI overrides use a clean session."""
    if args is not None:
        values = vars(args)
        profile = Profile(jar=str(values.get("jar") or discover_jar()), java=args.java,
                          memory=args.memory.upper(), version=args.mc_version or "",
                          loader=args.loader or "", engine=args.engine, model=args.model,
                          use_bot=args.port is not None, port=str(args.port if args.port is not None else 8765),
                          control=args.allow_control, token=os.environ.get("MCAGENT_TOKEN", "") if args.port else "")
        if args.api_config:
            try:
                profile.api_key, profile.url = load_api_config(args.api_config)
                profile.use_model = True
            except (OSError, ValueError):
                return profile, "无法读取模型配置，请在设置中填写。"
        return profile, ""
    try:
        return Profile.load(path), ""
    except (OSError, ValueError, TypeError):
        return Profile(jar=discover_jar()), "已跳过损坏或无法解密的设置，请核对并重新保存。"
