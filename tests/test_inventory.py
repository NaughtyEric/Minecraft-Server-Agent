"""Mod identity comes from an individual top-level manifest, never a filename guess."""

import json
import zipfile

import pytest

from minecraft_server_agent.application.commands import CommandSession
from minecraft_server_agent.application.controller import MinecraftController
from minecraft_server_agent.application.operations import Actor, ServerDispatcher
from minecraft_server_agent.infrastructure.storage import ServerStorage


@pytest.mark.parametrize("manifest,content", [
    ("fabric.mod.json", '{"id": "demo", "name": "Demo", "version": "1.0"}'),
    ("quilt.mod.json", '{"quilt_loader":{"id":"demo", "metadata":{"name":"Demo"}, "version":"1.0"}}'),
    ("META-INF/mods.toml", '[[mods]]\nmodId="demo"\ndisplayName="Demo"\nversion="1.0"'),
    ("META-INF/neoforge.mods.toml", '[[mods]]\nmodId="demo"\ndisplayName="Demo"\nversion="1.0"'),
])
def test_inventory_uses_id_and_preserves_all_versions(tmp_path, manifest, content):
    mods = tmp_path / "mods"
    mods.mkdir()
    for name, data in (("a.jar", content), ("renamed.JAR", content), ("z.jar", content.replace("1.0", "2.0"))):
        with zipfile.ZipFile(mods / name, "w", compression=zipfile.ZIP_DEFLATED) as jar:
            jar.writestr(manifest, data)
            jar.writestr("META-INF/jars/nested.jar", b"don't scan nested files")
    storage = ServerStorage(tmp_path)
    assert storage.mod_inventory() == [{"name": "Demo", "id": "demo",
                                         "files": ["a.jar", "renamed.JAR", "z.jar"],
                                         "versions": ["1.0", "1.0", "2.0"]}]
    assert storage.mods() == ["a.jar", "renamed.JAR", "z.jar"]


def test_ambiguous_and_unrecognized_files_are_kept_separately(tmp_path):
    mods = tmp_path / "mods"
    mods.mkdir()
    for name, data in (("sodium.jar", {"id": "sodium", "name": "Same"}),
                       ("sodium-extra.jar", {"id": "sodium-extra", "name": "Same"}),
                       ("broken.jar", []), ("unnamed.jar", {}), ("bad.jar", {"id": "not\nan id"})):
        with zipfile.ZipFile(mods / name, "w") as jar:
            jar.writestr("fabric.mod.json", json.dumps(data))
    with zipfile.ZipFile(mods / "large.jar", "w") as jar:
        jar.writestr("fabric.mod.json", b" " * 140000 + b'{"id":"sodium"}')
    (mods / "plain.jar").write_bytes(b"not a valid archive")
    (mods / "other.zip").write_bytes(b"skipped")
    groups = ServerStorage(tmp_path).mod_inventory()
    assert len(groups) == 7
    assert {group["id"] for group in groups} == {"sodium", "sodium-extra", ""}


def test_local_commands_and_model_group_mods_and_bot_keeps_raw_contract(tmp_path):
    jar = tmp_path / "server.jar"
    jar.touch()
    folder = tmp_path / "mods"
    folder.mkdir()
    for index in range(3):
        with zipfile.ZipFile(folder / f"mod-{index}.jar", "w") as file:
            file.writestr("fabric.mod.json", '{"id": "demo"}')
    controller = MinecraftController(jar)
    session = CommandSession(controller, lambda *_: False)
    result = session.execute("/mods")
    assert result.count("demo") == 1 and "3 个文件" in result
    for role in (Actor.MODEL, Actor.BOT, Actor.OBSERVER):
        dispatch = ServerDispatcher(controller, role, lambda *_: False)
        assert not dispatch.dispatch("mod_inventory", {})["ok"]
        listing = dispatch.dispatch("list_mods", {})["result"]
        assert len(listing) == (1 if role == Actor.MODEL else 3)


def test_manifest_reader_uses_workspace_link_policy(tmp_path):
    folder = tmp_path / "mods"
    folder.mkdir()
    source = tmp_path / "outside.jar"
    source.write_bytes(b"not a game file")
    (folder / "linked.jar").hardlink_to(source)
    with pytest.raises(PermissionError):
        ServerStorage(tmp_path).mod_inventory()
