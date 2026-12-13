"""Bounded live directory listings and reads through a verified collection descriptor."""

from __future__ import annotations

import heapq
import os
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from huron.applications.storage.volume import DIRECTORY, FILE, ancestry, opened
from huron.pkg.errors import HuronError
from huron.schema.naming import check_rel_path

if TYPE_CHECKING:
    from collections.abc import Generator

    from huron.applications.storage.volume import Volume
    from huron.core.lake.storage.models import Directory


@dataclass(frozen=True, slots=True)
class Entry:
    """A direct child or an unreadable item."""

    name: str
    directory: bool
    readable: bool
    size: int


@dataclass(frozen=True, slots=True)
class Listing:
    """One live page in binary name order."""

    items: tuple[Entry, ...]
    next_cursor: str | None


class Files:
    """Read only from the verified collection on this volume."""

    def __init__(self, root: int, volume: Volume, row: Directory) -> None:
        self._root = root
        self._volume = volume
        self._row = row

    def list(self, path: str = "", cursor: str = "") -> Listing:
        """Keep at most one page of entries in memory while scanning a live directory."""
        with self._folder(path) as fd, os.scandir(fd) as entries:
            names = heapq.nsmallest(
                51, (e.name for e in entries if e.name > cursor and _valid(path, e.name))
            )
            items = tuple(self._entry(fd, name) for name in names[:50])
            return Listing(items, names[49] if len(names) > 50 else None)

    def download(self, path: str) -> tuple[int, int]:
        """Return one verified open file and its observed length. The caller closes it."""
        parent, _, name = check_rel_path(path).rpartition("/")
        with self._folder(parent) as fd:
            before = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if not self._readable(before) or not stat.S_ISREG(before.st_mode):
                raise PermissionError("unavailable file")
            with opened(name, FILE, fd) as item:
                info = os.fstat(item)
                if not os.path.samestat(before, info) or not self._readable(info):
                    raise PermissionError("file changed")
                return os.dup(item), info.st_size

    def _entry(self, fd: int, name: str) -> Entry:
        try:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        except OSError:
            return Entry(name, False, False, 0)
        directory = stat.S_ISDIR(info.st_mode)
        allowed = self._readable(info) and info.st_dev == os.fstat(fd).st_dev
        return Entry(name, directory, allowed, info.st_size if allowed and not directory else 0)

    def _readable(self, info: os.stat_result) -> bool:
        if info.st_gid != self._volume.writer_gid or not info.st_mode & stat.S_IRGRP:
            return False
        if stat.S_ISDIR(info.st_mode):
            return bool(info.st_mode & stat.S_IXGRP)
        return stat.S_ISREG(info.st_mode) and info.st_nlink == 1

    @contextmanager
    def _folder(self, path: str) -> Generator[int]:
        row = self._row
        if row.kind != "collection" or row.state != "ready" or not row.inode:
            raise PermissionError("unverified root")
        parts = check_rel_path(path).split("/") if path else []
        with (
            ancestry(self._root, self._volume, row) as (parent, name),
            opened(name, DIRECTORY, parent) as fd,
        ):
            self._volume.verify(fd, row.inode, row.mode)
            for part in parts:
                with opened(part, DIRECTORY, fd) as child:
                    if not self._readable(os.fstat(child)):
                        raise PermissionError("unavailable directory")
                    os.dup2(child, fd, inheritable=False)
            yield fd


def _valid(path: str, name: str) -> bool:
    try:
        check_rel_path(path + "/" + name if path else name)
    except (HuronError, UnicodeError):
        return False
    return True
