"""A temporary-directory substitute for the two NFS mounts in tests."""

import os
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from huron.applications.api.settings import RawProfile
from huron.applications.storage.volume import DIRECTORY, Volume, opened


class LocalVolume(Volume):
    """Supply an isolated root for file operations. Production checks still require NFS."""

    @contextmanager
    def open(self, *, reader: bool) -> Generator[int]:
        with opened(self.mount, DIRECTORY) as fd:
            yield fd


def temporary_volume(raw: RawProfile) -> LocalVolume:
    """Keep the real profile identity on a local test directory."""
    v = raw.volume()
    return LocalVolume(
        v.filesystem, v.source, v.mount, v.owner_uid, v.reader_uid, v.writer_gid, v.writer_group
    )


def profile(root: Path) -> RawProfile:
    return RawProfile(
        filesystem="test-volume",
        source="nfs:/helio",
        mount=str(root),
        owner_uid=os.geteuid() or 2100,
        reader_uid=2101,
        writer_group="helio-contributors",
        writer_gid=os.getegid() or 4201,
        reader_url="https://reader.test",
        reader_secret_env="HURON_READER_SECRET",
    )
