"""One fenced worker for one volume. Replays only proven service-created directories."""

from __future__ import annotations

import asyncio
import fcntl
import os
import stat
from typing import TYPE_CHECKING

from huron.applications.storage.volume import DIRECTORY, FILE, ancestry, opened
from huron.core.lake.storage.operations import Provisioner
from huron.core.metastore.postgres import PostgresStore
from huron.pkg.canonical import document_sha256
from huron.pkg.clock import SystemClock

if TYPE_CHECKING:
    from huron.applications.storage.volume import Volume
    from huron.core.lake.storage.models import Directory, Profile


class DirectoryOwner:
    """Apply one directory plan on an already verified root descriptor."""

    def __init__(self, root: int, volume: Volume) -> None:
        self._root = root
        self._volume = volume

    def prepare(self, directory: Directory) -> int:
        """Create privately, record the inode, then open the group permissions."""
        with ancestry(self._root, self._volume, directory) as (parent, name):
            receipt = ".huron-" + str(directory.id)
            try:
                os.stat(receipt, dir_fd=self._root, follow_symlinks=False)
            except FileNotFoundError:
                os.mkdir(name, 0o700, dir_fd=parent)
                created = True
            else:
                created = False
            with opened(name, DIRECTORY, parent) as child:
                info = os.fstat(child)
                if info.st_uid != self._volume.owner_uid:
                    raise PermissionError("unexpected owner")
                digest = document_sha256(
                    [directory.path, directory.signature, directory.kind, info.st_ino]
                )
                self._record(receipt, digest.encode(), created)
                if stat.S_IMODE(info.st_mode) not in {0o700, 0o2700, directory.mode}:
                    raise PermissionError("unexpected permissions")
                if stat.S_IMODE(info.st_mode) != directory.mode:
                    os.fchown(child, -1, self._volume.writer_gid)
                    os.fchmod(child, directory.mode)
                self._volume.verify(child, info.st_ino, directory.mode)
                return info.st_ino

    def _record(self, name: str, value: bytes, created: bool) -> None:
        if created:
            fd = os.open(
                name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=self._root
            )
            try:
                if os.write(fd, value) != len(value):
                    raise OSError("short journal write")
                os.fsync(fd)
            finally:
                os.close(fd)
        with opened(name, FILE, self._root) as receipt:
            info = os.fstat(receipt)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != self._volume.owner_uid
                or info.st_nlink != 1
                or info.st_mode & 0o077
                or os.read(receipt, 128) != value
            ):
                raise PermissionError("unverified directory")


async def run_owner(database_url: str, profile: Profile, volume: Volume) -> None:
    """Poll from a dedicated worker. Require a volume lock in addition to deployment fencing."""
    store = PostgresStore(database_url, pool_size=1)
    await store.connect()
    try:
        with volume.open(reader=False) as root:
            lock = os.open(
                ".huron-owner", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600, dir_fd=root
            )
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                while True:
                    with volume.open(reader=False) as current:
                        if not os.path.samestat(os.fstat(root), os.fstat(current)):
                            raise PermissionError("mount changed")
                        worker = Provisioner(
                            store, SystemClock(), profile, DirectoryOwner(current, volume)
                        )
                        result = await worker.step()
                    if result is None:
                        await asyncio.sleep(2)
            finally:
                os.close(lock)
    finally:
        await store.close()
