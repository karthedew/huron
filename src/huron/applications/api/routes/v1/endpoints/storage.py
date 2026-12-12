"""Status, recovery and authenticated file reads for explicitly bound organizations."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING
from urllib.parse import quote

import httpx
from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from huron.applications.api.authorization import ActorDep
from huron.applications.api.dependencies import LakeDep, RuntimeDep
from huron.applications.api.routes.v1.schema.storage import BindStorage, FilesOut, OperationOut
from huron.pkg.errors import NotFound, Unavailable
from huron.schema.naming import check_rel_path

if TYPE_CHECKING:
    from starlette.types import Receive, Scope, Send

    from huron.core.lake.storage.models import Directory


router = APIRouter(tags=["storage"])


@router.put("/organizations/{organization}/bindings")
async def bind(
    organization: str, body: BindStorage, actor: ActorDep, lake: LakeDep
) -> OperationOut:
    """Reserve a profile for an empty organization by ID. Existing bindings cannot change."""
    row = await lake.storage.bind(actor, organization, body.organization_id, body.profile)
    return _status(lake, row)


@router.get("/operations/{resource}")
async def operation(resource: uuid.UUID, actor: ActorDep, lake: LakeDep) -> OperationOut:
    """Show the directory operation for a visible resource."""
    return _status(lake, await lake.storage.status(actor, resource))


@router.post("/operations/{resource}/retry")
async def retry(resource: uuid.UUID, actor: ActorDep, lake: LakeDep) -> OperationOut:
    """Retry verification after the operator corrects a blocked operation."""
    return _status(lake, await lake.storage.status(actor, resource, retry=True))


@router.get("/collections/{collection_id}/files")
async def files(
    collection_id: uuid.UUID, actor: ActorDep, runtime: RuntimeDep, path: str = "", cursor: str = ""
) -> FilesOut:
    """List immediate children on the read-only export."""
    if path:
        check_rel_path(path)
    if cursor:
        check_rel_path(cursor)
    row = await runtime.lake.storage.read(actor, collection_id, download=False)
    response = await _call(runtime, row, path, cursor, download=False)
    try:
        return FilesOut.model_validate_json(response.content)
    except ValueError as error:
        raise Unavailable("the reader returned an invalid listing") from error


@router.get("/collections/{collection_id}/download", response_class=StreamingResponse)
async def download(
    collection_id: uuid.UUID, actor: ActorDep, runtime: RuntimeDep, path: str
) -> StreamingResponse:
    """Download a regular group-readable file from the current verified collection."""
    check_rel_path(path)
    row = await runtime.lake.storage.read(actor, collection_id, download=True)
    response = await _call(runtime, row, path, "", download=True)
    return _Download(response, path.rsplit("/", 1)[-1])


class _Download(StreamingResponse):
    def __init__(self, response: httpx.Response, name: str) -> None:
        self._response = response
        headers = {
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe=""),
        }
        length = response.headers.get("content-length", "")
        if length.isdecimal():
            headers["Content-Length"] = length
        super().__init__(
            response.aiter_bytes(), media_type="application/octet-stream", headers=headers
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self._response.aclose()


def _status(lake: LakeDep, row: Directory) -> OperationOut:
    profile = lake.storage.profile(row)
    return OperationOut(
        id=row.id,
        organization_id=row.organization_id,
        catalog_id=row.catalog_id,
        kind=row.kind,
        state=row.state,
        path=row.path,
        writer_group=profile.writer_group,
    )


async def _call(
    runtime: RuntimeDep, row: Directory, path: str, cursor: str, *, download: bool
) -> httpx.Response:
    config = runtime.settings.raw_profiles[row.profile]
    body = {
        "id": str(row.id),
        "organization_id": str(row.organization_id),
        "catalog_id": str(row.catalog_id),
        "profile": row.profile,
        "signature": row.signature,
        "root": row.path,
        "parents": list(row.parents),
        "inode": row.inode,
        "path": path,
        "cursor": cursor,
    }
    try:
        request = httpx.Request(
            "POST",
            config.reader_url + ("/download" if download else "/list"),
            headers={
                "Authorization": "Bearer " + config.reader_secret(),
                "Accept-Encoding": "identity",
            },
            json=body,
        )
        response = await runtime.http.send(request, stream=download, follow_redirects=False)
    except (httpx.HTTPError, ValueError) as error:
        raise Unavailable("the collection reader is unavailable") from error
    if response.status_code == 200:
        return response
    await response.aclose()
    if response.status_code == 404:
        raise NotFound("the requested file is unavailable")
    raise Unavailable("the collection reader is unavailable")
