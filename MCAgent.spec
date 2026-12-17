# Reproducible windowed, one-file build. Includes no user settings, keys, or game files.
from PyInstaller.utils.hooks import collect_submodules, copy_metadata

icon = "src/minecraft_server_agent/interfaces/mcagent.ico"
a = Analysis(
    ["desktop_launcher.pyw"],
    pathex=["src"],
    datas=copy_metadata("langgraph") + copy_metadata("langchain-core") + copy_metadata("langsmith")
          + [(icon, "minecraft_server_agent/interfaces")],
    hiddenimports=collect_submodules("langgraph.graph") + collect_submodules("langchain_core.messages"),
    excludes=["pytest", "_pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="MCAgent", console=False, upx=False, icon=icon, manifest="MCAgent.manifest",
)
