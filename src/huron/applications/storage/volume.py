"""Open and verify a single dedicated Linux NFS mount by its live descriptor."""

from __future__ import annotations

import os
import stat
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from huron.pkg.canonical import document_sha256
from huron.schema.naming import check_segment

if TYPE_CHECKING:
    from collections.abc import Generator

    from huron.core.lake.storage.models import Directory

DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW


@dataclass(frozen=True, slots=True)
class Volume:
    """Expected volume identifier, remote export and service identities."""

    filesystem: str
    source: str
    mount: str
    owner_uid: int
    reader_uid: int
    writer_gid: int
    writer_group: str

    @property
    def signature(self) -> str:
        """Bind reservations to a volume and its service identities."""
        return document_sha256(
            [
                self.filesystem,
                self.source,
                self.owner_uid,
                self.reader_uid,
                self.writer_gid,
                self.writer_group,
            ]
        )

    @contextmanager
    def open(self, *, reader: bool) -> Generator[int]:
        """Check the descriptor's mount, flags, service identity and protected marker."""
        uid = self.reader_uid if reader else self.owner_uid
        if (
            uid == 0
            or os.geteuid() != uid
            or self.writer_gid not in {os.getegid(), *os.getgroups()}
        ):
            raise PermissionError("unexpected process identity")
        with opened(self.mount, DIRECTORY) as root:
            mount_id = _mount_id(root)
            lines = Path("/proc/self/mountinfo").read_text().splitlines()
            verify_mount(lines, mount_id, self.mount, self.source, reader=reader)
            info = os.fstat(root)
            if (
                info.st_uid != self.owner_uid
                or info.st_gid != self.writer_gid
                or info.st_mode & 0o022
            ):
                raise PermissionError("unprotected mount root")
            self._marker(root, mount_id)
            yield root

    def verify(self, fd: int, inode: int, mode: int) -> None:
        """Check the owner, writer group and exact directory mode."""
        info = os.fstat(fd)
        if (info.st_ino, info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) != (
            inode,
            self.owner_uid,
            self.writer_gid,
            mode,
        ):
            raise PermissionError("managed directory identity or mode changed")

    def _marker(self, root: int, mount_id: str) -> None:
        with opened(".huron-volume", FILE, root) as marker:
            record = os.fstat(marker)
            if (
                not stat.S_ISREG(record.st_mode)
                or record.st_uid != 0
                or record.st_nlink != 1
                or record.st_mode & 0o222
                or _mount_id(marker) != mount_id
            ):
                raise PermissionError("unprotected volume marker")
            if os.read(marker, 512) != self.filesystem.encode() + b"\n":
                raise PermissionError("wrong volume")


def verify_mount(lines: list[str], mount_id: str, mount: str, source: str, *, reader: bool) -> None:
    """Match the handle's actual mount entry, never a path prefix or local fallback."""
    line = next((line for line in lines if line.startswith(mount_id + " ")), None)
    if not line:
        raise PermissionError("mount missing")
    left, _, right = line.partition(" - ")
    fields, remote = left.split(), right.split()
    if not (len(fields) >= 6 and fields[4] == mount):
        raise PermissionError("wrong mount point")
    if remote[:2] not in (["nfs", source], ["nfs4", source]):
        raise PermissionError("wrong export")
    if not {"ro" if reader else "rw", "nodev", "nosuid", "noexec"} <= set(fields[5].split(",")):
        raise PermissionError("wrong mount options")


@contextmanager
def opened(name: str, flags: int, parent: int | None = None) -> Generator[int]:
    """Close every descriptor and refuse to cross a mount boundary."""
    fd = os.open(name, flags, dir_fd=parent)
    try:
        if parent is not None and not same_mount(parent, fd):
            raise PermissionError("unexpected mount crossing")
        yield fd
    finally:
        os.close(fd)


def same_mount(parent: int, child: int) -> bool:
    """Compare device IDs and the Linux mount IDs when running on Linux."""
    if os.fstat(parent).st_dev != os.fstat(child).st_dev:
        return False
    return sys.platform != "linux" or _mount_id(parent) == _mount_id(child)


@contextmanager
def ancestry(root: int, volume: Volume, row: Directory) -> Generator[tuple[int, str]]:
    """Verify every structural component under the current root without following links."""
    parts = row.path.split("/")
    if len(parts) != len(row.parents) + 1 or row.signature != volume.signature:
        raise PermissionError("incorrect directory plan")
    for name in parts:
        check_segment(name)
    parent = os.dup(root)
    try:
        for name, inode in zip(parts[:-1], row.parents, strict=True):
            with opened(name, DIRECTORY, parent) as child:
                volume.verify(child, inode, 0o2750)
                os.dup2(child, parent, inheritable=False)
        yield parent, parts[-1]
    finally:
        os.close(parent)


def _mount_id(fd: int) -> str:
    lines = Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines()
    for line in lines:
        if line.startswith("mnt_id:"):
            return line.split()[1]
    raise PermissionError("missing mount identity")
