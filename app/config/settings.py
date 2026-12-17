"""Load the existing API configuration without printing credentials."""

import re
from pathlib import Path
from urllib.parse import urlsplit


def load_api_config(path: Path) -> tuple[str, str]:
    """Read api_key and base_url from a UTF-8 key-value configuration file."""
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\s*(api_key|base_url)\s*=\s*(.*?)\s*$", line)
        if not match:
            continue
        value = match.group(2).strip().rstrip(",").strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[match.group(1)] = value

    api_key = values.get("api_key", "")
    base_url = values.get("base_url", "").rstrip("/")
    parsed = urlsplit(base_url)
    if not api_key or parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("API config must define api_key and an absolute http(s) base_url")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("API base_url must not contain credentials, query, or fragment")
    return api_key, base_url
