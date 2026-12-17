"""Exercise the complete install flow without credentials or network access."""

import hashlib
import io
import json
import zipfile
from dataclasses import replace
from unittest.mock import Mock

import pytest

from app.tools.dispatcher import OperationError
from minecraft_server_agent.application.commands import CommandSession
from minecraft_server_agent.application.controller import MinecraftController
from minecraft_server_agent.infrastructure import modrinth


@pytest.fixture
def catalog(monkeypatch):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as jar:
        jar.writestr("fabric.mod.json", "{}")
    data = stream.getvalue()
    file = {"filename": "demo+sample.jar", "primary": True, "size": len(data),
            "hashes": {"sha512": hashlib.sha512(data).hexdigest()},
            "url": "https://cdn.modrinth.com/data/PROJ/versions/VER/demo%2Bsample.jar"}
    item = {"project_type": "mod", "slug": "demo", "title": "Test", "downloads": 22,
            "server_side": "optional", "id": "PROJ"}
    version = {"loaders": ["fabric"], "game_versions": ["1.21.11"], "project_id": "PROJ",
               "status": "listed", "version_type": "release", "files": [file], "id": "VER",
               "date_published": "2026-05-02", "dependencies": []}
    versions = [dict(version, loaders=["forge"], date_published="2026-06-02", id="wrong"),
                dict(version, version_type="beta", date_published="2026-07-02", id="beta"), version]
    calls = []

    def fetch(url, maximum):
        calls.append(url)
        if url == file["url"]:
            return data
        if url == modrinth.API + "project/demo":
            return json.dumps(item).encode()
        if url.startswith(modrinth.API + "project/demo/version?"):
            assert "1.21.11" in url and "fabric" in url
            return json.dumps(versions).encode()
        assert url.startswith(modrinth.API + "search?")
        assert "server_side" in url
        return json.dumps({"hits": [item, dict(item, server_side="unsupported")]}).encode()

    monkeypatch.setattr(modrinth, "_fetch", fetch)
    source = modrinth.mod_source("fabric-server-mc.1.21.11-loader.0.18.4-launcher.1.1.1.jar")
    return source, item, version, data, calls


def test_direct_search_download_and_restore(catalog, tmp_path):
    source, _, _, data, calls = catalog
    jar = tmp_path / "server.jar"
    jar.touch()
    controller = MinecraftController(jar)
    confirm = Mock(return_value=True)
    session = CommandSession(controller, confirm, source)
    assert session.execute("搜索模组 demo").count("demo") == 1
    receipt = session.execute("下载Mod demo")
    assert "demo+sample.jar" in receipt
    assert (tmp_path / "mods/demo+sample.jar").read_bytes() == data
    assert "cdn.modrinth.com" in calls[-1]
    assert confirm.call_args.args[1]["SHA-512"] == hashlib.sha512(data).hexdigest()
    session.execute("/restore " + receipt.split("/restore ")[1])
    assert not controller.storage.mods()


def test_search_uses_unique_projects_and_keeps_different_projects_with_same_title(catalog, monkeypatch):
    source, item, *_ = catalog
    hits = [item, dict(item, slug="other-alias"), dict(item, slug="DEMO", id="other"),
            dict(item, id="second", slug="demo-plus")]
    monkeypatch.setattr(modrinth, "_metadata", lambda *a, **kw: {"hits": hits})
    assert [result["project"] for result in source.search("Demo")] == ["demo", "demo-plus"]


def test_model_needs_local_approval_of_specific_file(catalog, tmp_path):
    source, _, _, _, calls = catalog
    jar = tmp_path / "server.jar"
    jar.touch()
    client = Mock()
    client.complete.side_effect = [
        {"role": "assistant", "tool_calls": [{"id": "a", "function": {
            "name": "install_mod", "arguments": '{"project":"demo"}'}}]},
        {"role": "assistant", "content": "取消"},
    ]
    confirm = Mock(side_effect=[True, False])
    session = CommandSession(MinecraftController(jar), confirm, source, client)
    assert session.execute("请帮我装这个模组") == "取消"
    assert [call.args[0] for call in confirm.call_args_list] == ["resolve_mod", "install_mod"]
    assert not any("cdn.modrinth.com" in url for url in calls)
    assert not (tmp_path / "mods").exists()


def test_user_still_gets_rollback_command_when_model_disconnects(catalog, tmp_path):
    source, _, _, _, _ = catalog
    jar = tmp_path / "server.jar"
    jar.touch()
    controller = MinecraftController(jar)
    client = Mock()
    client.complete.side_effect = [
        {"role": "assistant", "tool_calls": [{"id": "a", "function": {
            "name": "install_mod", "arguments": '{"project":"demo"}'}}]},
        RuntimeError("offline"),
    ]
    session = CommandSession(controller, lambda *_: True, source, client)
    result = session.execute("帮我安装 demo")
    assert "已安装 demo+sample.jar" in result
    assert "/restore " + controller.storage.snapshots()[0] in result
    assert len(session.agent.messages) == 1


@pytest.mark.parametrize("patch", [
    {"filename": "../outside.jar"}, {"filename": "x.jar.exe"},
    {"url": "http://cdn.modrinth.com/data/PROJ/versions/VER/demo%2Bsample.jar"},
    {"url": "https://other.example/data/PROJ/versions/VER/demo%2Bsample.jar"},
    {"url": "https://cdn.modrinth.com/data/OTHER/versions/VER/demo%2Bsample.jar"},
    {"size": 65 * 1024**2}, {"size": 0}, {"sha512": "no"},
])
def test_metadata_cannot_choose_destination_or_network_target(catalog, patch):
    source, _, _, _, calls = catalog
    release = source.resolve("demo")
    with pytest.raises(OperationError):
        replace(release, **patch).download()
    assert len(calls) == 2


def test_hash_and_length_must_match_before_install(catalog):
    source, _, _, _, _ = catalog
    release = source.resolve("demo")
    with pytest.raises(OperationError, match="校验"):
        replace(release, sha512="a" * 128).download()
    with pytest.raises(OperationError, match="校验"):
        replace(release, size=release.size + 1).download()


def test_client_only_and_unmatched_versions_rejected(catalog):
    source, item, version, _, calls = catalog
    with pytest.raises(OperationError):
        source.resolve("../demo")
    assert not calls
    version["game_versions"] = ["1.20"]
    with pytest.raises(OperationError, match="正式版"):
        source.resolve("demo")
    item["server_side"] = "unsupported"
    with pytest.raises(OperationError, match="服务端"):
        source.resolve("demo")
    assert modrinth.mod_source("server.jar") is None
    with pytest.raises(ValueError):
        modrinth.mod_source("server.jar", "1.21.11")
