"""Visibility and continuity at the native metadata API."""

import asyncio
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from huron.core.lake.bindings.models import NativeTarget
from huron.core.lake.native import BrowseKind, NativeDetail, NativePage, Reader, Registration
from huron.core.lake.native.operations import NativeMetadata
from huron.pkg.paging import InvalidCursor
from tests.support.api import Service, service, settings
from tests.support.lake import READER

BASE = "/api/v1/catalogs/heliophysics"
NATIVE = BASE + "/native"
CHILD = BASE + "/namespaces/solar-wind/binding"
TARGET = dict(deployment="lab", realm="HURON", catalog="wind", identity="original")
WIND = dict(TARGET, namespace=["space.10s"], identity="station")


async def test_disabled_unlinked_and_unavailable_are_distinct(seeded_api: Service) -> None:
    params = {"kind": "namespace"}
    user = await seeded_api.headers("erin")
    disabled = await seeded_api.client.get(NATIVE, params=params, headers=user)
    assert disabled.status_code == 409
    assert "disabled" in disabled.json()["detail"]
    async with service(store=seeded_api.runtime.store, polaris_enabled=True) as api:
        client = api.client
        unlinked = await client.get(NATIVE, params=params, headers=user)
        assert unlinked.status_code == 409
        assert "link" in unlinked.json()["detail"]
        admin = await api.headers("carol")
        before = await client.get(BASE + "/binding", headers=admin)
        tag = {**admin, "If-Match": before.headers["etag"]}
        linked = await client.put(BASE + "/binding", headers=tag, json={**TARGET, "namespace": []})
        assert linked.status_code == 200
        missing = await client.get(NATIVE, params=params, headers=user)
        assert missing.status_code == 503
        assert (await client.get(BASE, headers=user)).status_code == 200


SPACE = {"path": "solar-wind", "kind": "icechunk"}
TABLE = "80415cbf-cdcf-48e8-bd8f-c83a517deb41"
SECRET_ENV = "HURON_POLARIS_READER_TEST"


class Directory:
    """A service that lists hidden names on different pages from visible objects."""

    def __init__(self) -> None:
        self.calls = 0
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.fail = False
        self.cycle = False
        self.deny_namespace = False

    async def listing(
        self, target: NativeTarget, kind: BrowseKind, limit: int, token: str | None
    ) -> NativePage:
        self.calls += 1
        if self.fail:
            raise TimeoutError("private address")
        if token is None or self.cycle:
            return NativePage((), "private-token")
        assert token == "private-token"
        if kind == "namespace":
            return NativePage(("space.10s", "hidden"))
        return NativePage(("z", "missing", "forbidden", "a.1", "unapproved"))

    async def detail(
        self, target: NativeTarget, kind: BrowseKind, name: str
    ) -> NativeDetail | None:
        if kind == "namespace" and self.deny_namespace:
            return None
        self.entered.set()
        await self.release.wait()
        if name == "forbidden":
            return None
        if kind == "iceberg":
            return NativeDetail(
                name, TABLE if name == "a.1" else str(uuid4()), 2, 1, "909", "9007199254740993"
            )
        return NativeDetail(name)


@pytest.fixture
async def directory(seeded_api: Service) -> Directory:
    fake = Directory()
    async with service(store=seeded_api.runtime.store, polaris_enabled=True) as api:
        admin = await api.headers("carol")
        ids = []
        for url, data in ((BASE + "/binding", {**TARGET, "namespace": []}), (CHILD, WIND)):
            before = await api.client.get(url, headers=admin)
            tag = {**admin, "If-Match": before.headers["etag"]}
            linked = await api.client.put(url, headers=tag, json=data)
            assert linked.status_code == 200
            ids.append(linked.json())
    reg = Registration(
        UUID(ids[1]["namespace_id"]),
        NativeTarget("lab", "HURON", "wind", ("space.10s",), "station"),
        ("a.1", "forbidden", "z", "absent"),
        (("a.1", TABLE), ("z", TABLE)),
    )
    root = NativeTarget("lab", "HURON", "wind", (), "original")
    reader = Reader(
        UUID(ids[0]["catalog_id"]),
        root,
        (reg, Registration(uuid4(), NativeTarget("lab", "HURON", "wind", ("other",), "unknown"))),
        fake,
    )
    seeded_api.runtime.native = NativeMetadata(
        seeded_api.runtime.store, seeded_api.clock, True, (reader,)
    )
    return fake


async def test_visible_pages_hide_native_tokens_unapproved_and_denied_names(
    seeded_api: Service, directory: Directory
) -> None:
    api = seeded_api
    client = api.client
    user = await api.headers("erin")
    assert (
        await client.get(NATIVE, params=SPACE, headers=await api.headers("mallory"))
    ).status_code == 404
    assert (await client.get(NATIVE, params={"kind": "iceberg"}, headers=user)).status_code == 422
    assert (
        await client.get(NATIVE, params=dict(SPACE, limit=101), headers=user)
    ).status_code == 422
    invalid = await client.get(NATIVE, params=dict(SPACE, path="a\0"), headers=user)
    assert invalid.status_code == 422
    assert directory.calls == 0
    ns = await client.get(NATIVE, params={"kind": "namespace"}, headers=user)
    assert ns.json() == {"items": [{"name": "space.10s"}], "next_cursor": None}
    assert "no-store" in ns.headers["cache-control"]
    query = dict(SPACE, limit=1)
    first = await client.get(NATIVE, params=query, headers=user)
    assert first.json()["items"] == [{"name": "a.1"}]
    assert "private-token" not in first.text
    next_page = dict(query, cursor=first.json()["next_cursor"])
    for changes in (
        {"limit": 2},
        {"kind": "iceberg"},
        {"kind": "namespace"},
        {"cursor": "tampered"},
    ):
        assert (
            await client.get(NATIVE, params={**next_page, **changes}, headers=user)
        ).status_code == 400
    for changes in ({"sort": "name"}, {"order": "desc"}, {"filter": "a"}):
        assert (
            await client.get(NATIVE, params={**next_page, **changes}, headers=user)
        ).status_code == 422
    assert (
        await client.get(NATIVE, params=next_page, headers=await api.headers("dave"))
    ).status_code == 400
    assert directory.calls == 4
    second = await client.get(NATIVE, params=next_page, headers=user)
    assert second.json() == {"items": [{"name": "z"}], "next_cursor": None}
    assert (await client.get(NATIVE, params=next_page, headers=user)).status_code == 400
    assert directory.calls == 6


async def test_details_require_both_list_membership_and_the_original_grant(
    seeded_api: Service, directory: Directory
) -> None:
    client = seeded_api.client
    headers = await seeded_api.headers("erin")
    for name in ("unapproved", "forbidden", "absent"):
        result = await client.get(
            NATIVE + "/detail", params=dict(SPACE, name=name), headers=headers
        )
        assert result.status_code == 404
        assert name not in result.text
    table = dict(SPACE, kind="iceberg")
    changed = await client.get(NATIVE + "/detail", params=dict(table, name="z"), headers=headers)
    assert changed.status_code == 404
    result = await client.get(NATIVE + "/detail", params=dict(table, name="a.1"), headers=headers)
    assert result.json()["current_snapshot_id"] == "9007199254740993"
    assert "no-store" in result.headers["cache-control"]
    directory.deny_namespace = True
    assert (await client.get(NATIVE, params=SPACE, headers=headers)).status_code == 503
    directory.deny_namespace = False
    directory.cycle = True
    assert (await client.get(NATIVE, params=SPACE, headers=headers)).status_code == 503
    directory.fail = True
    failure = await client.get(NATIVE, params=SPACE, headers=headers)
    assert failure.status_code == 503 and "private" not in failure.text
    assert (await client.get(BASE + "/namespaces/solar-wind", headers=headers)).status_code == 200


@pytest.mark.parametrize("revoke", [True, False])
async def test_a_delayed_read_rechecks_the_original_grant_and_link(
    seeded_api: Service, directory: Directory, revoke: bool
) -> None:
    api = seeded_api
    headers = await api.headers("erin")
    admin = await api.headers("carol")
    first = await api.client.get(NATIVE, params=dict(SPACE, limit=1), headers=headers)
    directory.entered.clear()
    directory.release.clear()
    pending = asyncio.create_task(
        api.client.get(NATIVE + "/detail", params=dict(SPACE, name="a.1"), headers=headers)
    )
    await asyncio.wait_for(directory.entered.wait(), 2)
    try:
        async with service(store=api.runtime.store, polaris_enabled=True) as writer:
            client = writer.client
            if revoke:
                updated = await client.put(
                    BASE + "/grants/reader",
                    headers=admin,
                    json={"ldap_groups": [], "previous_groups": ["helio-readers"]},
                )
            else:
                current = await client.get(CHILD, headers=admin)
                removed = await client.delete(
                    CHILD, headers={**admin, "If-Match": current.headers["etag"]}
                )
                updated = await client.put(
                    CHILD, headers={**admin, "If-Match": removed.headers["etag"]}, json=WIND
                )
            assert updated.status_code == 200
    finally:
        directory.release.set()
    result = await pending
    assert result.status_code == (404 if revoke else 409)
    assert "a.1" not in result.text
    stale = await api.client.get(
        NATIVE, params=dict(SPACE, limit=1, cursor=first.json()["next_cursor"]), headers=headers
    )
    assert stale.status_code == (404 if revoke else 400)
    assert directory.calls == 4


async def test_reader_approval_cannot_be_supplied_by_a_catalog_editor(
    seeded_api: Service, directory: Directory, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = seeded_api
    headers = await api.headers("carol")
    root = (await api.client.get(BASE, headers=headers)).json()["id"]
    profile = {
        **TARGET,
        "catalog_id": root,
        "role": "reviewed",
        "client_id": "one",
        "client_secret_env": SECRET_ENV,
        "endpoint": "https://reader.invalid",
        "namespaces": [
            {
                "namespace_id": str(uuid4()),
                "namespace": ["space.10s"],
                "identity": "station",
                "iceberg": {"t": TABLE},
            }
        ],
    }
    for readers in (
        [profile, profile],
        [dict(profile, namespaces=[dict(profile["namespaces"][0], namespace=["x", "y"])])],
        [
            profile,
            dict(profile, catalog_id=uuid4(), client_id="two", client_secret_env=SECRET_ENV + "2"),
        ],
        [dict(profile, namespaces=profile["namespaces"] * 2)],
        [dict(profile, identity=" ")],
    ):
        with pytest.raises(ValidationError):
            settings(polaris_readers=readers)
    monkeypatch.delenv(SECRET_ENV, raising=False)
    async with service(
        store=api.runtime.store, polaris_enabled=True, polaris_readers=[profile]
    ) as running:
        assert (await running.client.get(NATIVE, params=SPACE, headers=headers)).status_code == 503
    monkeypatch.setenv(SECRET_ENV, "credential")
    profile["namespaces"][0]["detail_role"] = "dedicated"
    for identity in ("original", "different"):
        async with service(
            store=api.runtime.store,
            polaris_enabled=True,
            polaris_readers=[dict(profile, identity=identity)],
        ) as running:
            assert (
                await running.client.get(NATIVE, params=SPACE, headers=headers)
            ).status_code == 503
    assert directory.calls == 0


async def test_unconsumed_continuations_expire_and_have_a_fixed_capacity(
    seeded_api: Service, directory: Directory
) -> None:
    async def page(cursor: str | None = None) -> str | None:
        result = await seeded_api.runtime.native.listing(
            READER, "heliophysics", "solar-wind", "icechunk", 1, cursor
        )
        return result.next_cursor

    first = await page()
    assert first
    for _ in range(1024):
        last = await page()
    with pytest.raises(InvalidCursor):
        await page(first)
    seeded_api.clock.advance(timedelta(minutes=2))
    with pytest.raises(InvalidCursor):
        await page(last)
    assert directory.calls == 2050
