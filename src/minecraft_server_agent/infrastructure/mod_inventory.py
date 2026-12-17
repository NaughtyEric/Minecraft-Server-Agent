"""Group installed JARs by declared mod identity without loading or extracting code."""

import json
import re
import tomllib
import zipfile
import zlib
from pathlib import Path
from typing import BinaryIO, TypedDict

from app.filesystem.adapter import Workspace


class ModGroup(TypedDict):
    """One display row, retaining every file for version-conflict inspection."""

    id: str
    name: str
    files: list[str]
    versions: list[str]


def _text(value: object, default: str) -> str:
    if isinstance(value, str) and value.strip() and value.isprintable() and len(value) <= 96:
        return value.strip()
    return default


def _manifest(file: BinaryIO) -> dict:
    # Only inspect top-level metadata. Bundled dependencies are not installed JARs.
    if file.seek(0, 2) > 64 * 1024**2:
        return {}
    with zipfile.ZipFile(file) as archive:
        for name in ("fabric.mod.json", "quilt.mod.json", "META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
            try:
                entry = archive.getinfo(name)
            except KeyError:
                continue
            if (max(entry.file_size, entry.compress_size) > 128 * 1024
                    or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                return {}
            raw = archive.read(entry).decode("utf-8-sig")
            if name.endswith(".toml"):
                mods = tomllib.loads(raw).get("mods", [])
                # Merging archives with multiple mod IDs could hide distinct mods.
                return mods[0] if isinstance(mods, list) and len(mods) == 1 else {}
            meta = json.loads(raw)
            if name == "quilt.mod.json" and isinstance(meta, dict):
                return meta.get("quilt_loader", {})
            return meta
    return {}


def _identify(file: BinaryIO) -> tuple[str, str, str]:
    try:
        meta = _manifest(file)
    except (ValueError, zipfile.BadZipFile, RuntimeError, zlib.error, EOFError):
        meta = {}
    if not isinstance(meta, dict):
        return "", "", ""
    ident = _text(meta.get("id") or meta.get("modId"), "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", ident):
        return "", "", ""
    extra = meta.get("metadata")
    name = meta.get("name") or meta.get("displayName") or (extra.get("name") if isinstance(extra, dict) else "")
    return ident.casefold(), _text(name, ident), _text(meta.get("version"), "")


def group_mods(fs: Workspace, files: list[str]) -> list[ModGroup]:
    """Preserve unmatched files individually instead of guessing identity from a prefix."""
    groups: dict[tuple[str, str], ModGroup] = {}
    for filename in dict.fromkeys(files):
        with fs.open(Path("mods") / filename) as file:
            ident, name, version = _identify(file)
        key = ("id", ident) if ident else ("file", filename)
        group = groups.setdefault(key, ModGroup(id=ident, name=name or filename, files=[], versions=[]))
        group["files"].append(filename)
        group["versions"].append(version)
    return sorted(groups.values(), key=lambda group: (len(group["files"]) == 1, group["name"].casefold()))
