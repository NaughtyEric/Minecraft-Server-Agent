"""Scope filesystem capabilities to application-selected relative paths."""

import os
import stat
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath


class AccessDenied(PermissionError):
    """A file operation violated the configured workspace boundary."""


@dataclass(frozen=True)
class FilePolicy:
    """Only trusted application code supplies read and write roots."""

    read: tuple[Path, ...]
    write: tuple[Path, ...]

    def authorize(self, path: Path, *, write: bool = False) -> None:
        """Reject traversal, alternate streams, device names and ambiguous names."""
        roots = self.write if write else self.read
        if not path.parts or path.anchor or not any(path.is_relative_to(root) for root in roots):
            raise AccessDenied("Path is outside the allowed scope")
        for part in path.parts:
            if (part in {".", ".."} or part.endswith((" ", ".")) or not part.isprintable()
                    or any(c in part for c in '<>:"/\\|?*') or PureWindowsPath(part).is_reserved()):
                raise AccessDenied("Unsafe path component")


def check_entry(info: os.stat_result) -> bool:
    """Return True for a directory and False for a regular single-link file."""
    if (stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise AccessDenied("Linked entries are forbidden")
    if stat.S_ISDIR(info.st_mode):
        return True
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise AccessDenied("Special and shared files are forbidden")
    return False
