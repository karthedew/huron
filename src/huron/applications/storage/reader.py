"""Private authenticated service on the read-only export, isolated from the owner."""

from __future__ import annotations

import os
import secrets
import threading
from typing import TYPE_CHECKING, Annotated
from uuid import UUID  # noqa: TC003 - request validation resolves this annotation

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from huron.applications.storage.files import Files, Listing
from huron.core.lake.storage.models import Directory
from huron.pkg.errors import HuronError

if TYPE_CHECKING:
    from collections.abc import Iterator

    from starlette.types import Receive, Scope, Send

    from huron.applications.storage.volume import Volume


class ReadRequest(BaseModel):
    """Only the authorized API supplies the verified root and its observed ancestry."""

    model_config = ConfigDict(extra="forbid")
    id: UUID
    organization_id: UUID
    catalog_id: UUID
    profile: str
    signature: str
    root: str
    parents: tuple[int, ...]
    inode: int
    path: str
    cursor: str = ""

    def directory(self) -> Directory:
        """Build an immutable request for an already provisioned collection."""
        return Directory(
            self.id,
            self.organization_id,
            self.catalog_id,
            "collection",
            self.profile,
            self.signature,
            self.root,
            "ready",
            self.parents,
            self.inode,
        )


class Reader:
    """Serve only the configured origin's authenticated requests for this volume."""

    def __init__(self, volume: Volume, secret: str) -> None:
        self._volume = volume
        self._secret = "Bearer " + secret
        self._streams = threading.BoundedSemaphore(8)
        self.app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
        self.app.post("/list")(self.list)
        self.app.post("/download")(self.download)

    def list(self, body: ReadRequest, authorization: Annotated[str, Header()]) -> Listing:
        """List one page, exposing no storage error messages."""
        self._authenticate(authorization)
        try:
            with self._volume.open(reader=True) as root:
                return Files(root, self._volume, body.directory()).list(body.path, body.cursor)
        except (OSError, HuronError) as error:
            raise HTTPException(404, "Item unavailable") from error

    def download(
        self, body: ReadRequest, authorization: Annotated[str, Header()]
    ) -> StreamingResponse:
        """Acquire the file before returning HTTP success and release it on disconnect."""
        self._authenticate(authorization)
        if not self._streams.acquire(blocking=False):
            raise HTTPException(503, "Busy")
        try:
            with self._volume.open(reader=True) as root:
                fd, size = Files(root, self._volume, body.directory()).download(body.path)
        except (OSError, HuronError) as error:
            self._streams.release()
            raise HTTPException(404, "Item unavailable") from error
        return _FileStream(fd, size, self._streams)

    def _authenticate(self, header: str) -> None:
        if not secrets.compare_digest(header.encode(), self._secret.encode()):
            raise HTTPException(401, "Unauthorized")


class _FileStream(StreamingResponse):
    def __init__(self, fd: int, size: int, streams: threading.BoundedSemaphore) -> None:
        self._fd = fd
        self._streams = streams
        super().__init__(
            self._chunks(size),
            media_type="application/octet-stream",
            headers={"Content-Length": str(size), "Cache-Control": "private, no-store"},
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            os.close(self._fd)
            self._streams.release()

    def _chunks(self, remaining: int) -> Iterator[bytes]:
        while remaining:
            block = os.read(self._fd, min(remaining, 1024 * 1024))
            if not block:
                raise OSError("the file changed during transfer")
            remaining -= len(block)
            yield block
