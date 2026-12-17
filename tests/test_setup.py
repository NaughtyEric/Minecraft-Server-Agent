"""Offline regression tests for preferences, setup, game properties and secrets."""

import hashlib
import json
import os
import queue
import socket
import sys
from unittest.mock import Mock

import pytest

from app.tools.dispatcher import OperationError
from minecraft_server_agent.application.controller import MinecraftController
from minecraft_server_agent.application.operations import Actor, ServerDispatcher
from minecraft_server_agent.application.provision import create_vanilla
from minecraft_server_agent.infrastructure import vanilla
from minecraft_server_agent.interfaces.profile import Profile, startup_profile
from minecraft_server_agent.interfaces.desktop_session import DesktopSession


@pytest.fixture
def jar(tmp_path):
    jar = tmp_path / "server.jar"
    jar.touch()
    return jar


def test_profile_retains_preferences_but_not_secrets(tmp_path, jar):
    profile = Profile(jar=str(jar), use_bot=True, token="z" * 35, use_model=True, model="example",
                      api_key="private key", url="https://example.test/v1", memory="3G", control=True)
    path = tmp_path / "settings/config.json"
    profile.save(path)
    assert "private key" not in path.read_text() and profile.token not in path.read_text()
    assert "private key" not in repr(profile)
    saved, error = startup_profile(None, path)
    assert not error and not saved.use_model and not saved.use_bot and not saved.control
    assert saved.jar == str(jar) and saved.memory == "3G"
    path.write_text("{broken")
    assert startup_profile(None, path)[1]


@pytest.mark.skipif(os.name != "nt", reason="DPAPI is a Windows facility")
def test_dpapi_round_trip_and_changed_endpoint(tmp_path):
    config = Profile(remember=True, use_model=True, api_key="dummy-secret", use_bot=True,
                     token="k" * 48, model="mock", url="https://example.test/v1")
    path = tmp_path / "config.json"
    config.save(path)
    assert config.api_key not in path.read_text() and config.token not in path.read_text()
    assert Profile.load(path) == config
    data = json.loads(path.read_text())
    data["url"] = "https://changed.example"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        Profile.load(path)


@pytest.mark.parametrize("kwargs", [
    {"memory": "-jar"}, {"java": "not-a-java-anywhere.test"}, {"loader": "fabric"},
    {"use_bot": True, "token": "short"}, {"use_bot": True, "token": "z" * 32, "port": "65536"},
    {"use_model": True}, {"engine": "unknown"},
    {"use_model": True, "api_key": "secret", "url": "http://remote.test", "model": "chat"},
])
def test_invalid_settings_are_not_applied(jar, tmp_path, kwargs):
    session = DesktopSession(queue.Queue(), tmp_path / "config.json")
    original = Profile(jar=str(jar), java=sys.executable)
    session.apply(original, save=True)
    before = session.controller
    with pytest.raises(ValueError):
        session.apply(original.model_copy(update=kwargs), save=True)
    assert session.controller is before and Profile.load(session.path) == original


def test_changing_server_cannot_abandon_running_game(jar, tmp_path):
    session = DesktopSession(queue.Queue(), tmp_path / "config.json")
    current = Profile(jar=str(jar), java=sys.executable)
    session.apply(current, save=True)
    controller = session.controller
    controller.server = Mock(is_running=True)
    with pytest.raises(ValueError, match="先关闭"):
        session.apply(current.model_copy(update={"memory": "8G"}), save=True)
    session.apply(current.model_copy(update={"engine": "simple"}), save=True)
    assert session.controller is controller
    controller.server.stop.assert_not_called()


def test_bot_reconfiguration_recovers_on_conflict(jar, tmp_path):
    session = DesktopSession(queue.Queue(), tmp_path / "config.json")
    current = Profile(jar=str(jar), java=sys.executable, use_bot=True, token="x" * 40)
    with pytest.raises(ValueError, match="端口不能相同"):
        session.apply(current.model_copy(update={"port": "25565"}), save=True)
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        current.port = str(free.getsockname()[1])
    session.apply(current, save=True)
    try:
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            with pytest.raises(ValueError, match="不可用"):
                session.apply(current.model_copy(update={"port": str(occupied.getsockname()[1])}), save=True)
        assert session.api.port == int(current.port)
        assert session.profile == current
    finally:
        session.api.close()


def test_game_properties_have_limited_fields_and_undo(jar):
    props = jar.parent / "server.properties"
    original = b"# keep this\r\nrcon.password=private\r\nonline-mode=true\r\nmax-players=20\r\n"
    props.write_bytes(original)
    controller = MinecraftController(jar)
    ops = ServerDispatcher(controller, Actor.OPERATOR, lambda *_: True)
    settings = ops.dispatch("game_settings", {})["result"]
    assert "private" not in repr(settings)
    args = dict(difficulty="hard", gamemode="creative", players=8, port=25570, revision=settings["revision"])
    for invalid in ({"difficulty": "hard\nonline-mode=false"}, {"players": 0}, {"port": 70000},
                    {"online-mode": False}, {"revision": "a"*64}):
        assert not ops.dispatch("save_game", {**args, **invalid})["ok"]
    assert props.read_bytes() == original
    result = ops.dispatch("save_game", args)
    assert result["ok"]
    assert b"rcon.password=private\r\nonline-mode=true\r\n" in props.read_bytes()
    assert b"max-players=8\n" in props.read_bytes() and b"gamemode=creative\n" in props.read_bytes()
    assert not ops.dispatch("save_game", args)["ok"]
    ops.dispatch("restore_snapshot", {"snapshot": result["result"]["undo"]})
    assert props.read_bytes() == original


@pytest.mark.parametrize("actor", [Actor.MODEL, Actor.OBSERVER, Actor.BOT])
def test_new_settings_are_operator_only(jar, actor):
    ops = ServerDispatcher(MinecraftController(jar), actor, lambda *_: True)
    for name in ("game_settings", "save_game", "accept_eula", "create_vanilla"):
        assert ops.registry.get(name) is None


def test_permission_for_eula_is_explicit_and_offline(jar):
    controller = MinecraftController(jar)
    confirm = Mock(return_value=False)
    ops = ServerDispatcher(controller, Actor.OPERATOR, confirm)
    eula = jar.parent / "eula.txt"
    assert not ops.dispatch("accept_eula", {})["ok"]
    assert not eula.exists()
    confirm.return_value = True
    controller.server = Mock(is_running=True)
    assert not ops.dispatch("accept_eula", {})["ok"]
    assert not eula.exists()
    controller.server = None
    assert ops.dispatch("accept_eula", {})["ok"]
    assert eula.read_bytes() == b"eula=true\n"


@pytest.fixture
def releases(monkeypatch):
    data = b"PK\x03\x04" + b"server"
    sha = hashlib.sha1(data).hexdigest()
    download = vanilla.CDN + sha + "/server.jar"
    meta = json.dumps({"type": "release", "id": "1.21.11", "javaVersion": {"majorVersion": 21},
                       "downloads": {"server": {"size": len(data), "sha1": sha, "url": download}}}).encode()
    digest = hashlib.sha1(meta).hexdigest()
    address = vanilla.META + digest + "/1.21.11.json"
    manifest = json.dumps({"latest": {"release": "1.21.11"}, "versions": [
        {"id": "1.21.11", "sha1": digest, "type": "release", "url": address}]}).encode()
    files = {vanilla.MANIFEST: manifest, address: meta, download: data}
    monkeypatch.setattr(vanilla, "_get", lambda url, maximum: files[url])
    monkeypatch.setattr("minecraft_server_agent.application.provision.java_major", lambda _: 21)
    return files, download


def test_new_server_uses_only_an_empty_folder_after_confirmation(tmp_path, releases):
    files, download = releases
    with pytest.raises(OperationError, match="取消"):
        create_vanilla(tmp_path, "", "java", lambda *_: False)
    assert not list(tmp_path.iterdir())
    jar = create_vanilla(tmp_path, "1.21.11", "java", lambda *_: True)
    assert jar.read_bytes() == files[download]
    assert not (tmp_path / "eula.txt").exists()
    with pytest.raises(OperationError, match="空文件夹"):
        create_vanilla(tmp_path, "", "java", lambda *_: True)


def test_wrong_java_tampering_and_invalid_version(tmp_path, releases, monkeypatch):
    files, download = releases
    with pytest.raises(OperationError):
        vanilla.resolve_vanilla("../x")
    files[download] = b"no"
    with pytest.raises(OperationError, match="校验"):
        create_vanilla(tmp_path, "", "java", lambda *_: True)
    monkeypatch.setattr("minecraft_server_agent.application.provision.java_major", lambda _: 17)
    with pytest.raises(OperationError, match="Java 21"):
        create_vanilla(tmp_path, "", "java", lambda *_: True)
    files[vanilla.MANIFEST] = files[vanilla.MANIFEST].replace(b"piston-meta.mojang.com", b"example.test")
    with pytest.raises(OperationError, match="版本信息"):
        vanilla.resolve_vanilla()
    assert not list(tmp_path.iterdir())
