"""OpenAI-compatible Chat Completions HTTP client."""

import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit


class ChatCompletionsClient:
    """Minimal synchronous OpenAI-compatible Chat Completions adapter."""

    def __init__(self, api_key: str, base_url: str, model: str, timeout: float = 90):
        parsed = urlsplit(base_url)
        if (not api_key or not model or parsed.scheme not in {"http", "https"}
                or not parsed.netloc or parsed.username or parsed.password
                or parsed.query or parsed.fragment or timeout <= 0):
            raise ValueError("Invalid chat API configuration")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        """Send one conversation and return the assistant message."""
        request_data = {
            "model": self.model,
            "messages": messages,
            "max_tokens": 600,
        }
        if tools:
            request_data.update(tools=tools, tool_choice="auto")
        body = json.dumps(request_data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "MinecraftServerAgent/0.1",
            },
            method="POST",
        )
        # urllib forwards ordinary headers when following a redirect.
        request.add_unredirected_header("Authorization", f"Bearer {self.api_key}")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = response.read(1024 * 1024 + 1)
                if len(data) > 1024 * 1024:
                    raise RuntimeError("Chat API response too large")
                payload = json.loads(data.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            details = []
            try:
                error = json.loads(exc.read(65536).decode("utf-8")).get("error", {})
                if isinstance(error, dict):
                    for field in ("type", "code"):
                        value = error.get(field)
                        if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", value):
                            details.append(f"{field}={value}")
            except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                pass
            suffix = f" ({', '.join(details)})" if details else ""
            raise RuntimeError(f"Chat API returned HTTP {exc.code}{suffix}") from None
        except (urllib.error.URLError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Chat API request failed: {type(exc).__name__}") from None

        try:
            message = payload["choices"][0]["message"]
            if not isinstance(message, dict):
                raise TypeError("Message must be an object")
            return message
        except (KeyError, IndexError, TypeError):
            raise RuntimeError("Chat API returned an unexpected response") from None
