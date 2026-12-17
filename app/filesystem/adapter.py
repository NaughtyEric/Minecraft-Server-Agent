"""Constrained filesystem operations for a trusted, application-selected root."""

import os
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import BinaryIO

from app.security.policy import AccessDenied, FilePolicy, check_entry


@contextmanager
def _pin_windows(path: Path, directory: bool) -> Iterator[None]:
    """Keep a non-delete-sharing handle open while using the verified path."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    # FILE_READ_ATTRIBUTES, share read/write, OPEN_EXISTING,
    # FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS.
    handle = create(str(path), 0x80, 3, None, 3, 0x02200000, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if check_entry(path.lstat()) != directory:
            raise AccessDenied("Unexpected file type")
        yield
    finally:
        kernel.CloseHandle(handle)


class Workspace:
    """Walk from the trusted root using pinned directories and exclusive writes."""

    def __init__(self, root: Path, policy: FilePolicy):
        self.root = root.resolve(strict=True)
        self.policy = policy

    @contextmanager
    def _directory(self, parent: Path) -> Iterator[int | None]:
        with ExitStack() as stack:
            if os.name == "nt":
                current = self.root
                stack.enter_context(_pin_windows(current, True))
                for part in parent.parts:
                    current /= part
                    stack.enter_context(_pin_windows(current, True))
                yield None
            else:
                flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
                fd = os.open(self.root, flags)
                stack.callback(os.close, fd)
                for part in parent.parts:
                    fd = os.open(part, flags, dir_fd=fd)
                    stack.callback(os.close, fd)
                yield fd

    def _name(self, path: Path) -> Path:
        return self.root / path if os.name == "nt" else Path(path.name)

    def is_directory(self, path: Path) -> bool | None:
        """Return None on absence. Refuse links or unsupported file types."""
        self.policy.authorize(path)
        try:
            with self._directory(path.parent) as fd:
                return check_entry(os.stat(self._name(path), dir_fd=fd, follow_symlinks=False))
        except FileNotFoundError:
            return None

    def entries(self, path: Path) -> list[str]:
        """List a verified directory without following entries."""
        self.policy.authorize(path)
        with self._directory(path) as fd:
            return sorted(os.listdir(self.root / path if fd is None else fd))

    def mkdir(self, path: Path) -> None:
        """Create one authorized directory with an existing parent."""
        self.policy.authorize(path, write=True)
        with self._directory(path.parent) as fd:
            os.mkdir(self._name(path), 0o700, dir_fd=fd)

    def check_unlocked(self, path: Path) -> None:
        """Probe a game's file lock without changing file contents."""
        with self.open(path) as file:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(file.fileno(), msvcrt.LK_NBRLCK, 1)
            else:
                import fcntl

                fcntl.lockf(file.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB, 1)
            # Closing the descriptor also releases the probe lock.

    @contextmanager
    def open(self, path: Path, *, create: bool = False, append: bool = False) -> Iterator[BinaryIO]:
        """Read, append to an existing audit file or exclusively create a file."""
        if create and append:
            raise ValueError("Choose one write mode")
        self.policy.authorize(path, write=create or append)
        with ExitStack() as stack:
            parent = stack.enter_context(self._directory(path.parent))
            if not create and os.name == "nt":
                stack.enter_context(_pin_windows(self.root / path, False))
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL if create else os.O_RDONLY
            if append:
                flags = os.O_WRONLY | os.O_APPEND
            flags |= getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
            flags |= getattr(os, "O_NONBLOCK", 0)
            fd = os.open(self._name(path), flags, 0o600, dir_fd=parent)
            with os.fdopen(fd, "ab" if append else "wb" if create else "rb") as stream:
                if check_entry(os.fstat(fd)):
                    raise AccessDenied("Expected a regular file")
                yield stream
                if create:
                    stream.flush()
                    os.fsync(fd)

    def replace_file(self, source: Path, target: Path) -> None:
        """Publish a complete temporary file, rejecting linked or non-file entries."""
        for entry in (source, target):
            self.policy.authorize(entry, write=True)
        with self._directory(source.parent) as src, self._directory(target.parent) as dst:
            if self.is_directory(source) is not False or self.is_directory(target) is True:
                raise AccessDenied("Expected regular files")
            os.replace(self._name(source), self._name(target), src_dir_fd=src, dst_dir_fd=dst)

    def move(self, source: Path, target: Path) -> None:
        """Move a managed entry under a new name in the same workspace."""
        self.policy.authorize(source, write=True)
        self.policy.authorize(target, write=True)
        with self._directory(source.parent) as src, self._directory(target.parent) as dst:
            check_entry(os.stat(self._name(source), dir_fd=src, follow_symlinks=False))
            if self.is_directory(target) is not None:
                raise FileExistsError("Destination already exists")
            os.rename(self._name(source), self._name(target), src_dir_fd=src, dst_dir_fd=dst)

    def remove_file(self, path: Path) -> None:
        """Remove a temporary regular file only."""
        self.policy.authorize(path, write=True)
        with self._directory(path.parent) as parent:
            if check_entry(os.stat(self._name(path), dir_fd=parent, follow_symlinks=False)):
                raise AccessDenied("Expected a regular file")
            os.unlink(self._name(path), dir_fd=parent)

    def remove_empty_directory(self, path: Path) -> None:
        """Remove an empty working directory without recursing into its contents."""
        self.policy.authorize(path, write=True)
        with self._directory(path.parent) as parent:
            if not check_entry(os.stat(self._name(path), dir_fd=parent, follow_symlinks=False)):
                raise AccessDenied("Expected a directory")
            os.rmdir(self._name(path), dir_fd=parent)
