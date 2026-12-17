"""Own the single controller shared by the GUI, assistant and loopback API."""

import queue
import shutil
import threading
from pathlib import Path

from app.tools.dispatcher import OperationError
from app.agent.runtime import LLMClient
from ..application.commands import CommandSession, approval_text
from ..application.controller import MinecraftController
from ..application.provision import create_vanilla
from ..infrastructure.modrinth import Modrinth
from .api import LocalAPI
from .profile import Profile


class DesktopSession:
    """Bind trusted desktop settings without losing a live Java process."""

    def __init__(self, events: queue.Queue, path: Path):
        self.events = events
        self.path = path
        self.profile = Profile()
        self.controller: MinecraftController | None = None
        self.commands: CommandSession | None = None
        self.source: Modrinth | None = None
        self.api: LocalAPI | None = None

    def _log(self, line: str) -> None:
        if self.events.qsize() < 2000:
            self.events.put(("log", line[:4096]))

    def _progress(self, label: str) -> None:
        self.events.put(("progress", label))

    def _confirm(self, name: str, values: dict) -> bool:
        decision = threading.Event()
        answer: list[bool] = []
        self.events.put(("confirm", (approval_text(name, values), decision, answer)))
        decision.wait()
        return bool(answer and answer[0])

    def running(self) -> bool:
        """Check only the process owned by the active controller."""
        return self.controller is not None and self.controller.status()["state"] == "running"

    def provision(self, folder: Path, version: str, java: str) -> Path:
        """Only the desktop may provision an unconfigured installation."""
        return create_vanilla(folder, version, shutil.which(java) or "", self._confirm)

    def _bind(self, controller: MinecraftController, profile: Profile) -> LocalAPI | None:
        port = profile.api_port()
        if port is None:
            return None
        try:
            return LocalAPI(controller, port, profile.token, profile.control)
        except OSError:
            raise ValueError("本机接口端口不可用，请更换端口或关闭 Bot 接口。") from None

    def apply(self, profile: Profile, *, save: bool, client: LLMClient | None = None,
              source: Modrinth | None = None) -> None:
        """Stage and validate configuration, restoring the previous listener on failure."""
        jar, detected = profile.server()
        java = shutil.which(profile.java)
        if not java:
            raise ValueError("未找到 Java，请重新选择。")
        java = str(Path(java).absolute())
        profile = profile.model_copy(update={"jar": str(jar)})
        profile.api_port()
        source = source or detected
        client = client or profile.client()
        old = self.controller
        lock = old.actions if old else threading.Lock()
        if not lock.acquire(blocking=False):
            raise ValueError("服务器正在处理其他操作，请稍后保存。")
        try:
            if old and (old.jar, old.java, old.memory) == (jar, java, profile.memory):
                controller = old
            else:
                if self.running():
                    raise ValueError("请先关闭当前服务器，再切换服务端、Java 或内存。")
                controller = MinecraftController(jar, java, profile.memory, self._log)
            commands = CommandSession(controller, self._confirm, source, client, engine=profile.engine,
                                      progress=self._progress)
            if profile.use_bot:
                try:
                    game_port = controller.storage.game_settings()["server-port"]
                    if int(game_port) == profile.api_port():
                        raise ValueError("游戏端口和 Bot 接口端口不能相同，请为 Bot 选择其他端口。")
                except (OSError, OperationError):
                    raise ValueError("无法核对游戏端口，请检查服务器配置文件。") from None
            had_api = self.api is not None
            if self.api:
                self.api.close()
                self.api = None
            replacement = None
            try:
                replacement = self._bind(controller, profile)
                if save:
                    profile.save(self.path)
            except Exception:
                if replacement:
                    replacement.close()
                if had_api and old:
                    self.api = self._bind(old, self.profile)
                    self.api.start()
                raise
            self.profile, self.controller = profile, controller
            self.commands, self.source, self.api = commands, source, replacement
            if self.api:
                self.api.start()
        finally:
            lock.release()
