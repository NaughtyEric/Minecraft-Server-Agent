"""Select diagnostic evidence locally before forwarding any log to a model."""

import re
from collections import Counter

PREFIX = re.compile(
    r"^(?:\[(?P<time>\d{2}:\d{2}:\d{2})(?:\.\d+)?\] )?"
    r"\[[^]]*?/(?P<level>INFO|WARN|ERROR|FATAL|DEBUG|TRACE)\](?: \[[^]]*\])?:\s*"
)
IMPORTANT = re.compile(
    r"loading minecraft|starting minecraft|done \(|stopping server|all dimensions are saved|"
    r"joined the game|left the game|lost connection|players online|saved the game|"
    r"loading \d+ mods|server version|whitelist|preparing level|listening on", re.I
)
FAILURE = re.compile(
    r"caused by:|exception\b|error\b|failed to|incompatible|requires (?:version|.*mod)|"
    r"missing (?:dependency|mod)|out of memory|crash report|eula|address already in use|"
    r"could not|can't keep up|possible solution|replace mod|install .*version", re.I
)
SECRETS = re.compile(
    r"(?i)\b(?:bearer\s+|(?:api[_-]?key|access[_-]?token|token|authorization|"
    r"password|secret|rcon\.password)\s*[:=]\s*).+"
)
PRIVATE = re.compile(
    r"(?i)(?:https?://|file:/|[a-z]:[\\/]|/(?:home|Users|root|var|opt|srv|tmp)/)\S+|"
    r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b|"
    r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b|\bsk-[a-z0-9_-]{10,}"
)


def summarize_logs(raw: str, budget: int = 1800) -> str:
    """Group repeated events, rank causes above noise, then restore time order."""
    events: dict[str, tuple[int, int, str]] = {}
    counts: Counter[str] = Counter()
    lines = raw.splitlines()
    for index, line in enumerate(lines):
        match = PREFIX.match(line)
        level = match["level"] if match else ""
        body = line[match.end():] if match else line
        body = " ".join(body[:1500].split())
        if not body or body.startswith(("at ", "... ", "<", "[CHAT]", "[Not Secure] <")):
            continue
        body = PRIVATE.sub("[hidden]", SECRETS.sub("[redacted]", body))[:260]
        if body.lower().startswith("caused by:"):
            priority = 5
        elif level in {"ERROR", "FATAL"} or FAILURE.search(body):
            priority = 4
        elif level == "WARN":
            priority = 3
        elif IMPORTANT.search(body):
            priority = 2
        else:
            priority = 1
        label = level + " " if level and level != "INFO" else ""
        key = label + re.sub(r"\b\d+(?:\.\d+)?(?=ms\b| ticks\b)", "#", body)
        stamp = match["time"] + " " if match and match["time"] else ""
        counts[key] += 1
        events[key] = (priority, index, stamp + label + body)

    chosen = []
    remaining = budget
    for key, (priority, index, message) in sorted(events.items(), key=lambda e: e[1], reverse=True):
        if priority == 1 and len(chosen) >= 3:
            continue
        if counts[key] > 1:
            message += f" ×{counts[key]}"
        if len(message) < remaining:
            chosen.append((index, message))
            remaining -= len(message) + 1
    return "\n".join(line for _, line in sorted(chosen)) or "无可用日志摘要"[:budget]
