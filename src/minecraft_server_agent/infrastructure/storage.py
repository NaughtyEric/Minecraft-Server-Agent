"""Server-specific capabilities for logs, audit records and offline snapshots."""

import hashlib
import json
import logging
import re
import secrets
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path

from app.filesystem.adapter import Workspace
from app.security.policy import AccessDenied, FilePolicy
from app.tools.dispatcher import OperationError
from .mod_inventory import ModGroup, group_mods

LOG = Path("logs/latest.log")
STATE = Path(".mcagent")
BACKUPS = STATE / "backups"
PENDING = STATE / "restore.pending"
AUDIT = STATE / "audit.jsonl"
MODS = Path("mods")
PROPERTIES = Path("server.properties")
EULA = Path("eula.txt")
ROOTS = (Path("world"), MODS, Path("config"), PROPERTIES, Path("ops.json"),
         Path("whitelist.json"), Path("banned-players.json"), Path("banned-ips.json"))
ID_PATTERN = r"[0-9]{8}-[0-9]{6}-[a-f0-9]{8}"


def read_tail(root: Path, lines: int) -> str:
    """Read at most 128 KiB, including for very large or malformed logs."""
    workspace = Workspace(root, FilePolicy((LOG,), ()))
    with workspace.open(LOG) as stream:
        size = stream.seek(0, 2)
        stream.seek(max(0, size - 131072))
        data = stream.read(131072)
    return "\n".join(data.decode("utf-8", "replace").splitlines()[-lines:]).rstrip()


def _identifier() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(4)


class ServerStorage:
    """Expose only fixed data groups. Snapshot operations require an idle server."""

    def __init__(self, root: Path):
        allowed = (*ROOTS, STATE, EULA)
        self.fs = Workspace(root, FilePolicy(allowed, allowed))

    def _ensure(self, path: Path) -> None:
        directory = self.fs.is_directory(path)
        if directory is None:
            try:
                self.fs.mkdir(path)
            except FileExistsError:
                if not self.fs.is_directory(path):
                    raise
        elif not directory:
            raise AccessDenied("Expected a directory")

    def record(self, actor: str, action: str, outcome: str) -> None:
        """Record the trusted caller and action without chat, arguments or tokens."""
        self._ensure(STATE)
        entry = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "actor": actor, "tool": action, "outcome": outcome}
        exists = self.fs.is_directory(AUDIT) is not None
        with self.fs.open(AUDIT, create=not exists, append=exists) as file:
            file.write((json.dumps(entry) + "\n").encode())

    def check_ready(self) -> None:
        """Block startup and writes until an interrupted restore is inspected."""
        if self.fs.is_directory(PENDING) is not None:
            raise OperationError("发现未完成的恢复，请先核对 .mcagent/restore.pending 和备份。")

    def _check_world(self) -> None:
        self.check_ready()
        lock = Path("world/session.lock")
        if self.fs.is_directory(lock) is not None:
            try:
                self.fs.check_unlocked(lock)
            except OSError as exc:
                raise OperationError("世界被其他进程锁定或无法访问，请核对停服状态。") from exc
        if self.fs.is_directory(PROPERTIES) is not None:
            with self.fs.open(PROPERTIES) as file:
                data = file.read(65537)
            if len(data) > 65536 or any(
                line.strip() != b"level-name=world" for line in data.splitlines()
                if re.match(rb"^\s*level-name\b", line)
            ):
                raise OperationError("快照和安装仅支持默认世界 level-name=world。")

    def _read_config(self, path: Path) -> bytes:
        if self.fs.is_directory(path) is None:
            return b""
        with self.fs.open(path) as file:
            data = file.read(65537)
        if len(data) > 65536:
            raise OperationError("配置文件超过 64 KiB，无法安全编辑。")
        return data

    def game_settings(self) -> dict:
        """Read only the fields shown to a local operator, never RCON credentials."""
        data = self._read_config(PROPERTIES)
        values = {"difficulty": "easy", "gamemode": "survival", "max-players": "20",
                  "server-port": "25565"}
        for line in data.splitlines():
            key, _, value = line.partition(b"=")
            name = key.strip().decode("ascii", "replace")
            if name in values:
                values[name] = value.strip().decode("ascii", "replace")[:32]
        values["revision"] = hashlib.sha256(data).hexdigest()
        values["eula"] = any(line.strip().lower() == b"eula=true"
                             for line in self._read_config(EULA).splitlines())
        return values

    def _publish_config(self, path: Path, data: bytes) -> None:
        self._ensure(STATE)
        temp = STATE / (_identifier() + ".part")
        with self.fs.open(temp, create=True) as file:
            file.write(data)
        self.fs.replace_file(temp, path)

    def accept_eula(self) -> str:
        """Record a local operator's explicit agreement for this server only."""
        self._check_world()
        old = self._read_config(EULA)
        comments = [line for line in old.splitlines() if line.lstrip().startswith(b"#")]
        self._publish_config(EULA, b"\n".join([*comments, b"eula=true", b""]))
        return "已为当前服务器记录协议选择，可以启动了。"

    def save_game(self, revision: str, difficulty: str, gamemode: str, players: int, port: int) -> dict:
        """Checkpoint world settings and preserve unrelated Java property lines."""
        self._check_world()
        old = self._read_config(PROPERTIES)
        if hashlib.sha256(old).hexdigest() != revision:
            raise OperationError("配置已在别处更改，请重新读取后再保存。")
        changes = {b"difficulty": difficulty, b"gamemode": gamemode,
                   b"max-players": str(players), b"server-port": str(port)}
        lines = old.splitlines(keepends=True)
        if any(line.rstrip(b"\r\n").endswith(b"\\") for line in lines):
            raise OperationError("此配置含跨行属性，无法在界面安全修改。")
        kept = [line for line in lines if line.partition(b"=")[0].strip() not in changes]
        data = b"".join(kept)
        if data and not data.endswith(b"\n"):
            data += b"\n"
        data += b"".join(key + b"=" + value.encode("ascii") + b"\n" for key, value in changes.items())
        if len(data) > 65536:
            raise OperationError("新配置文件过大。")
        backup = self.snapshot()
        self._publish_config(PROPERTIES, data)
        return {"undo": backup}

    def mods(self) -> list[str]:
        """List regular JARs in the server's mods folder."""
        if self.fs.is_directory(MODS) is None:
            return []
        return [name for name in self.fs.entries(MODS)
                if name.lower().endswith(".jar") and self.fs.is_directory(MODS / name) is False]

    def mod_inventory(self) -> list[ModGroup]:
        """Build a fresh inventory without changing any files in the mods directory."""
        return group_mods(self.fs, self.mods())

    def snapshots(self) -> list[str]:
        """Return completed checkpoints in reverse name order."""
        if self.fs.is_directory(BACKUPS) is None:
            return []
        return [name for name in reversed(self.fs.entries(BACKUPS))
                if re.fullmatch(ID_PATTERN, name)
                and self.fs.is_directory(BACKUPS / name / "sha256") is False]

    def _complete(self, slot: Path, digest: bytes) -> None:
        """An unfinished write must never appear in the snapshot list."""
        with self.fs.open(slot / "digest.part", create=True) as marker:
            marker.write(digest)
        self.fs.move(slot / "digest.part", slot / "sha256")

    def _transfer(self, source: Path, destination: Path | None) -> bytes:
        """Hash a deterministic tree, optionally copying it in bounded chunks."""
        digest = hashlib.sha256()
        remaining = 64 * 1024**3

        def visit(relative: Path) -> None:
            nonlocal remaining
            if len(relative.parts) > 48:
                raise OperationError("目录层级超限，已中止快照操作。")
            origin = source / relative
            directory = self.fs.is_directory(origin)
            if directory is None:
                raise OperationError("操作期间文件发生变化。")
            digest.update((b"D" if directory else b"F") + relative.as_posix().encode() + b"\0")
            if directory:
                if destination is not None:
                    self.fs.mkdir(destination / relative)
                for name in self.fs.entries(origin):
                    visit(relative / name)
                return
            file_hash = hashlib.sha256()
            with self.fs.open(origin) as file:
                output = (self.fs.open(destination / relative, create=True)
                          if destination is not None else nullcontext())
                with output as target:
                    while chunk := file.read(1024**2):
                        remaining -= len(chunk)
                        if remaining < 0:
                            raise OperationError("单份快照超过 64 GiB。")
                        file_hash.update(chunk)
                        if target is not None:
                            target.write(chunk)
            digest.update(file_hash.digest())

        for relative in ROOTS:
            if self.fs.is_directory(source / relative) is not None:
                visit(relative)
        return digest.hexdigest().encode()

    def _allocate(self) -> Path:
        self._ensure(STATE)
        self._ensure(BACKUPS)
        slot = BACKUPS / _identifier()
        self.fs.mkdir(slot)
        self.fs.mkdir(slot / "data")
        return slot

    def snapshot(self) -> str:
        """Only publish the completion marker after every file has been copied."""
        self._check_world()
        slot = self._allocate()
        digest = self._transfer(Path(), slot / "data")
        self._complete(slot, digest)
        return slot.name

    def restore(self, snapshot: str) -> dict[str, str]:
        """Verify a staged copy first, preserve the old tree, compensate failed moves."""
        self._check_world()
        if not re.fullmatch(ID_PATTERN, snapshot) or snapshot not in self.snapshots():
            raise OperationError("找不到指定的完整快照。")
        selected = BACKUPS / snapshot
        with self.fs.open(selected / "sha256") as marker:
            expected = marker.read(65)
        stage = STATE / ("stage-" + _identifier())
        self.fs.mkdir(stage)
        if self._transfer(selected / "data", stage) != expected:
            raise OperationError("快照校验失败，现有服务器文件未改动。")
        previous = self._allocate()
        digest = self._transfer(Path(), None)
        journal = {"snapshot": snapshot, "stage": stage.name, "previous": previous.name}
        with self.fs.open(PENDING, create=True) as file:
            file.write(json.dumps(journal).encode())
        moved: list[tuple[Path, Path]] = []
        try:
            for name in ROOTS:
                for source, target in ((name, previous / "data" / name), (stage / name, name)):
                    if self.fs.is_directory(source) is not None:
                        self.fs.move(source, target)
                        moved.append((source, target))
            self._complete(previous, digest)
        except Exception:
            for source, target in reversed(moved):
                self.fs.move(target, source)
            self.fs.remove_file(PENDING)
            raise
        self.fs.remove_file(PENDING)
        try:
            self.fs.remove_empty_directory(stage)
        except OSError:
            logging.getLogger(__name__).warning("Could not remove restore staging directory", exc_info=True)
        return {"restored": snapshot, "undo": previous.name}

    def install(self, filename: str, content: bytes) -> dict[str, str]:
        """Checkpoint and publish a verified JAR, never overwrite a mod."""
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_+.~-]{0,155}\.jar", filename):
            raise OperationError("不安全的 Mod 文件名。")
        if filename.casefold() in {name.casefold() for name in self.mods()}:
            raise OperationError("同名 Mod 已存在。")
        backup = self.snapshot()
        self._ensure(MODS)
        temp = STATE / (_identifier() + ".part")
        with self.fs.open(temp, create=True) as file:
            file.write(content)
        self.fs.move(temp, MODS / filename)
        return {"installed": filename, "undo": backup, "effective": "下次启动"}
