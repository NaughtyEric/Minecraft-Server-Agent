"""Read public Modrinth metadata and fetch one explicitly approved server JAR."""

import hashlib
import io
import json
import re
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from http.client import HTTPException
from urllib.parse import unquote, urlencode, urlsplit

from app.tools.dispatcher import OperationError

API = "https://api.modrinth.com/v2/"
SLUG = r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}"
VERSION = r"[0-9]+(?:\.[0-9]+){1,3}"
LOADERS = ("fabric", "forge", "neoforge", "quilt")
MAX_JAR = 64 * 1024**2


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


def _fetch(url: str, maximum: int) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "MinecraftServerAgent/0.2 (local manager)"})
    try:
        with urllib.request.build_opener(_NoRedirect()).open(request, timeout=20) as response:
            data = response.read(maximum + 1)
    except (OSError, HTTPException, ValueError) as exc:
        raise OperationError("Modrinth 请求失败，请检查网络、项目标识和请求频率。") from exc
    if len(data) > maximum:
        raise OperationError("Modrinth 响应超过大小限制。")
    return data


def _metadata(route: str, **parameters: object) -> dict | list:
    params = {k: json.dumps(v, separators=(",", ":")) if isinstance(v, list) else v
              for k, v in parameters.items()}
    url = API + route + ("?" + urlencode(params) if params else "")
    try:
        return json.loads(_fetch(url, 4 * 1024**2))
    except (ValueError, UnicodeError) as exc:
        raise OperationError("Modrinth 返回的元数据无效。") from exc


@dataclass(frozen=True)
class Release:
    """Immutable download details shown to the operator before the download."""

    project: str
    project_id: str
    version_id: str
    filename: str
    size: int
    sha512: str
    url: str
    dependencies: tuple[str, ...]

    def validate(self) -> None:
        """Accept only a matching primary JAR at the official CDN."""
        parsed = urlsplit(self.url)
        if (not re.fullmatch(SLUG, self.project)
                or not re.fullmatch(r"[A-Za-z0-9]{1,32}", self.project_id)
                or not re.fullmatch(r"[A-Za-z0-9]{1,32}", self.version_id)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_+.~-]{0,155}\.jar", self.filename)
                or not re.fullmatch("[0-9a-f]{128}", self.sha512)
                or type(self.size) is not int or not 0 < self.size <= MAX_JAR
                or parsed.scheme != "https" or parsed.netloc != "cdn.modrinth.com"
                or parsed.query or parsed.fragment or not self.url.isascii() or not self.url.isprintable()
                or unquote(parsed.path) != f"/data/{self.project_id}/versions/{self.version_id}/{self.filename}"):
            raise OperationError("不接受该下载地址、文件名、大小或散列值。")

    def download(self) -> bytes:
        """Verify the exact approved bytes without opening or executing the mod."""
        self.validate()
        data = _fetch(self.url, self.size)
        if (len(data) != self.size or hashlib.sha512(data).hexdigest() != self.sha512
                or not data.startswith(b"PK\x03\x04") or not zipfile.is_zipfile(io.BytesIO(data))):
            raise OperationError("Mod 长度、SHA-512 或 JAR 格式校验失败。")
        return data


@dataclass(frozen=True)
class Modrinth:
    """Pin project resolution to the locally configured loader and game version."""

    version: str
    loader: str

    def __post_init__(self) -> None:
        if self.loader not in LOADERS or not re.fullmatch(VERSION, self.version):
            raise ValueError("请指定有效的加载器和 Minecraft 版本。")

    def search(self, query: str) -> list[dict]:
        """Return only compact server-compatible project metadata."""
        data = _metadata("search", query=query, limit=5, facets=[
            ["project_type:mod"], [f"categories:{self.loader}"], [f"versions:{self.version}"],
            ["server_side:required", "server_side:optional"],
        ])
        projects, slugs, results = set(), set(), []
        for item in data["hits"]:
            slug = item["slug"]
            project = item.get("project_id") or item.get("id")
            if (not re.fullmatch(SLUG, slug) or item["server_side"] not in ("required", "optional")
                    or item["project_type"] != "mod" or slug.casefold() in slugs
                    or (project and project in projects)):
                continue
            projects.add(project)
            slugs.add(slug.casefold())
            results.append({"project": slug, "title": item["title"][:80], "downloads": item["downloads"]})
            if len(results) == 5:
                break
        return results

    def resolve(self, project: str) -> Release:
        """Choose the newest listed stable release matching both local constraints."""
        if not re.fullmatch(SLUG, project):
            raise OperationError("请使用 Modrinth 项目标识。")
        try:
            info = _metadata("project/" + project)
            if (info["project_type"] != "mod" or info["server_side"] not in ("required", "optional")
                    or (project != info["id"] and project.casefold() != info["slug"].casefold())):
                raise OperationError("该项目不支持服务端，或项目标识不匹配。")
            versions = _metadata("project/" + project + "/version",
                                 loaders=[self.loader], game_versions=[self.version])
            for version in sorted(versions, key=lambda item: item["date_published"], reverse=True):
                if (version["project_id"] != info["id"] or version["version_type"] != "release"
                        or version["status"] != "listed" or self.loader not in version["loaders"]
                        or self.version not in version["game_versions"]):
                    continue
                primary = [file for file in version["files"] if file["primary"] is True]
                if len(primary) != 1:
                    continue
                file = primary[0]
                required = tuple(dep.get("project_id") or "unknown" for dep in version["dependencies"]
                                 if dep["dependency_type"] == "required")
                release = Release(info["slug"], info["id"], version["id"], file["filename"],
                                  file["size"], file["hashes"]["sha512"], file["url"], required)
                release.validate()
                return release
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise OperationError("Modrinth 项目或版本数据异常。") from exc
        raise OperationError("没有匹配此加载器和游戏版本的正式版。")


def mod_source(jar: str, version: str | None = None, loader: str | None = None) -> Modrinth | None:
    """Auto-detect the official Fabric launcher, requiring explicit settings otherwise."""
    match = re.match(rf"fabric-server-mc\.({VERSION})-loader\.", jar, re.I)
    if match:
        version = version or match[1]
        loader = loader or "fabric"
    if not version and not loader:
        return None
    if not version or not loader:
        raise ValueError("请同时指定 --mc-version 和 --loader。")
    return Modrinth(version, loader)
