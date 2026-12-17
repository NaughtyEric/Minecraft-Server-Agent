"""Offline backup, recovery and workspace boundaries."""

import os
from pathlib import Path

import pytest

from app.filesystem.adapter import Workspace
from app.security.policy import AccessDenied, FilePolicy
from app.tools.dispatcher import OperationError
from minecraft_server_agent.infrastructure.storage import BACKUPS, PENDING, ServerStorage, read_tail


@pytest.fixture
def storage(tmp_path):
    (tmp_path / "world").mkdir()
    (tmp_path / "world/level.dat").write_bytes(b"first")
    (tmp_path / "server.properties").write_text("level-name=world\n")
    return ServerStorage(tmp_path)


def test_read_and_write_are_separate_and_exclusive(tmp_path):
    (tmp_path / "mods").mkdir()
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs/latest.log").write_text("hello")
    fs = Workspace(tmp_path, FilePolicy((Path("logs"),), (Path("mods"),)))
    with fs.open(Path("logs/latest.log")) as stream:
        assert stream.read() == b"hello"
    with fs.open(Path("mods/test.jar"), create=True) as stream:
        stream.write(b"a")
    with pytest.raises(FileExistsError), fs.open(Path("mods/test.jar"), create=True):
        pass
    with pytest.raises(AccessDenied), fs.open(Path("mods/test.jar")):
        pass
    for path in ("logs/new", "mods/../server.properties", "mods/file:stream", "mods/aux.txt",
                 "mods/name.", "mods/..", "mods/other\n", str(tmp_path / "absolute")):
        with pytest.raises(AccessDenied), fs.open(Path(path), create=True):
            pass


def test_backup_install_restore_and_undo(tmp_path, storage):
    (tmp_path / "config").mkdir()
    (tmp_path / "config/中文.json").write_bytes(b"original")
    result = storage.install("a-1.0+test.jar", b"verified bytes")
    assert storage.mods() == ["a-1.0+test.jar"]
    with pytest.raises(OperationError):
        storage.install("a-1.0+test.jar", b"new")
    (tmp_path / "world/level.dat").write_bytes(b"second")
    (tmp_path / "config/中文.json").write_bytes(b"new")
    (tmp_path / "whitelist.json").write_bytes(b"[]")
    other = (tmp_path / "server.jar")
    other.write_bytes(b"jar")
    restored = storage.restore(result["undo"])
    assert storage.mods() == []
    assert (tmp_path / "world/level.dat").read_bytes() == b"first"
    assert (tmp_path / "config/中文.json").read_bytes() == b"original"
    assert not (tmp_path / "whitelist.json").exists()
    assert other.read_bytes() == b"jar"
    storage.restore(restored["undo"])
    assert (tmp_path / "world/level.dat").read_bytes() == b"second"
    assert (tmp_path / "mods/a-1.0+test.jar").read_bytes() == b"verified bytes"
    assert (tmp_path / "whitelist.json").read_bytes() == b"[]"


def test_restore_corrupt_snapshot_and_path_do_not_touch_live_files(tmp_path, storage):
    snapshot = storage.snapshot()
    (tmp_path / BACKUPS / snapshot / "data/world/level.dat").write_bytes(b"changed")
    for invalid in [snapshot, "../world", "nonexistent", "C:/Windows"]:
        with pytest.raises(OperationError):
            storage.restore(invalid)
    assert (tmp_path / "world/level.dat").read_bytes() == b"first"


def test_restore_reverses_a_partial_swap(tmp_path, storage, monkeypatch):
    snapshot = storage.snapshot()
    live = tmp_path / "world/level.dat"
    live.write_bytes(b"second")
    move = storage.fs.move

    def fail_once(source, target):
        if source == Path("server.properties"):
            raise OSError("simulated disk issue")
        move(source, target)

    monkeypatch.setattr(storage.fs, "move", fail_once)
    with pytest.raises(OSError):
        storage.restore(snapshot)
    assert live.read_bytes() == b"second"
    assert not (tmp_path / PENDING).exists()
    assert storage.snapshots() == [snapshot]


def test_interrupted_restore_blocks_writes(tmp_path, storage):
    storage.snapshot()
    (tmp_path / PENDING).touch()
    with pytest.raises(OperationError):
        storage.check_ready()
    with pytest.raises(OperationError):
        storage.install("ok.jar", b"")
    assert storage.mods() == []


def test_non_default_level_is_rejected_before_install(tmp_path, storage):
    (tmp_path / "server.properties").write_text("level-name=custom\n")
    with pytest.raises(OperationError):
        storage.install("ok.jar", b"")
    assert storage.snapshots() == []


def test_busy_world_lock_blocks_snapshots(tmp_path, storage, monkeypatch):
    (tmp_path / "world/session.lock").touch()

    def locked(path):
        raise PermissionError("held by another server")

    monkeypatch.setattr(storage.fs, "check_unlocked", locked)
    with pytest.raises(OperationError, match="锁定"):
        storage.snapshot()
    assert storage.snapshots() == []


def test_hardlink_in_world_is_not_copied(tmp_path, storage):
    os.link(tmp_path / "server.properties", tmp_path / "world/shared")
    with pytest.raises(AccessDenied):
        storage.snapshot()
    assert storage.snapshots() == []


def test_linked_mod_directory_is_not_followed(tmp_path, storage):
    target = tmp_path / "other"
    target.mkdir()
    link = tmp_path / "mods"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    with pytest.raises(OSError):
        storage.install("example.jar", b"data")
    assert not list(target.iterdir())


def test_log_tail_is_bounded_and_utf8(tmp_path):
    (tmp_path / "logs").mkdir()
    latest = tmp_path / "logs/latest.log"
    latest.write_bytes(b"old" + b"x" * 300000 + "\n你好\nDone\n".encode())
    assert read_tail(tmp_path, 2) == "你好\nDone"
    assert "old" not in read_tail(tmp_path, 100)
    os.link(latest, tmp_path / "copy")
    with pytest.raises(AccessDenied):
        read_tail(tmp_path, 5)
