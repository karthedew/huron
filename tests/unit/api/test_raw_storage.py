"""Run the real owner and private reader on an isolated temporary directory."""

import os
import stat
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from huron.applications.api.settings import RawProfile
from huron.applications.storage.files import Files
from huron.applications.storage.owner import DirectoryOwner
from huron.applications.storage.reader import Reader
from huron.applications.storage.volume import verify_mount
from huron.core.lake.bootstrap import LakeSettings, bootstrap
from huron.core.lake.storage.models import Directory
from huron.core.lake.storage.operations import Provisioner
from huron.core.metastore.memory import MemoryState
from huron.core.metastore.storage.store import MemoryDirectories
from huron.core.metastore.store import MemoryStore, MemoryTransaction
from huron.core.security.rbac import Role
from huron.pkg.errors import Conflict
from tests.support.api import Service, service, settings
from tests.support.lake import PLATFORM_ADMIN, VALID_METADATA
from tests.support.volume import profile, temporary_volume


def test_volume_identity_and_explicit_mount_flags(tmp_path: Path) -> None:
    raw = profile(tmp_path)
    with pytest.raises((OSError, PermissionError)), raw.volume().open(reader=False):
        pass
    with pytest.raises(ValidationError):
        settings(raw_profiles={"one": raw, "two": raw})
    with pytest.raises(ValidationError):
        RawProfile.model_validate({**raw.model_dump(), "reader_uid": raw.owner_uid})
    for mode in ("ro", "rw"):
        line = f"42 12 0:25 / /lake {mode},noexec,nosuid,nodev - nfs4 nfs:/helio rw"
        verify_mount([line], "42", "/lake", "nfs:/helio", reader=mode == "ro")
        for bad in (
            line.replace("42 ", "43 "),
            line.replace("nfs4", "ext4"),
            line.replace("noexec", "exec"),
            line.replace("/lake", "/other"),
            line.replace("helio", "elsewhere"),
        ):
            with pytest.raises(PermissionError):
                verify_mount([bad], "42", "/lake", "nfs:/helio", reader=mode == "ro")
        with pytest.raises(PermissionError):
            verify_mount([line], "42", "/lake", "nfs:/helio", reader=mode == "rw")


async def test_unbound_records_never_provision_legacy_files(seeded_api: Service) -> None:
    api = seeded_api.client
    headers = await seeded_api.headers("alice")
    endpoint = "/api/v1/collections/" + str(uuid.uuid4())
    for suffix in ("/files", "/download?path=name"):
        assert (await api.get(endpoint + suffix, headers=headers)).status_code == 404


@pytest.mark.skipif(
    os.geteuid() == 0 or os.getegid() == 0, reason="owner tests require non-root identities"
)
async def test_owner_retries_and_reader_only_downloads_verified_published_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = profile(tmp_path)
    volume = temporary_volume(raw)
    secret = "a" * 48
    monkeypatch.setenv(raw.reader_secret_env, secret)
    async with service(raw_profiles={"helio": raw}, polaris_enabled=True) as api:
        client = api.client
        lake = api.runtime.lake
        admin = await api.headers("alice")
        reader = await api.headers("erin")
        writer = await api.headers("dave")
        features = await client.get("/api/v1/capabilities", headers=reader)
        assert features.json()["collection_files"] and raw.reader_url not in features.text
        org = (await lake.organizations.create(PLATFORM_ADMIN, "helio")).organization
        for role, group in [(Role.READER, "helio-readers"), (Role.CONTRIBUTOR, raw.writer_group)]:
            await lake.grants.set_organization_role(PLATFORM_ADMIN, "helio", role, [group])
        bind = "/api/v1/organizations/helio/bindings"
        body = {"organization_id": str(org.id), "profile": "helio"}
        assert (await client.put(bind, json=body, headers=reader)).status_code == 403
        assert (
            await client.put(bind, json={**body, "mount": "/wrong"}, headers=admin)
        ).status_code == 422
        assert (
            await client.put(bind, json={**body, "profile": "missing"}, headers=admin)
        ).status_code == 422
        assert (
            await client.put(
                bind, json={**body, "organization_id": str(uuid.uuid4())}, headers=admin
            )
        ).status_code == 409
        for _ in range(2):
            assert (await client.put(bind, json=body, headers=admin)).json()["state"] == "pending"
        stranger = await api.headers("mallory")
        org_status = f"/api/v1/operations/{org.id}"
        assert (await client.get(org_status, headers=stranger)).status_code == 404
        assert (await client.post(org_status + "/retry", headers=admin)).status_code == 409
        with pytest.raises(Conflict):
            await lake.catalogs.create(PLATFORM_ADMIN, "helio", "sun")
        with volume.open(reader=False) as root:
            owner = DirectoryOwner(root, volume)
            worker = Provisioner(api.runtime.store, api.clock, raw.identity("helio"), owner)
            with pytest.raises(Conflict):
                await bootstrap(api.runtime.store, api.clock, LakeSettings(""))
            existing = tmp_path / "helio"
            existing.mkdir(mode=0o700)
            first = await worker.step()
            assert (
                first
                and first.state == "blocked"
                and stat.S_IMODE(existing.stat().st_mode) == 0o700
            )
            existing.rename(tmp_path / "unmanaged")
            res = await client.post(f"/api/v1/operations/{org.id}/retry", headers=admin)
            assert res.json()["state"] == "pending"
            await worker.step()
            await lake.catalogs.create(PLATFORM_ADMIN, "helio", "sun")
            await worker.step()
            await lake.namespaces.create(PLATFORM_ADMIN, "sun", "", "fields", True)
            await worker.step()
            made = await client.post(
                "/api/v1/catalogs/sun/namespaces/fields/collections",
                headers=writer,
                json={"name": "run", "metadata": VALID_METADATA},
            )
            assert made.json()["storage"] == "pending"
            record = made.json()["id"]
            url = "/api/v1/collections/" + record
            status = "/api/v1/operations/" + record
            assert (await client.get(status, headers=reader)).status_code == 404
            assert (
                await client.post(url + "/activate", headers={**writer, "If-Match": '"1"'})
            ).status_code == 409
            assert (await client.get(url + "/files", headers=writer)).status_code == 409
            plan = await lake.storage.status(PLATFORM_ADMIN, uuid.UUID(record))
            inode = owner.prepare(plan)
            created = tmp_path / plan.path
            created.rename(tmp_path / "moved")
            with pytest.raises(FileNotFoundError):
                owner.prepare(plan)
            assert not created.exists()
            created.mkdir(mode=0o700)
            with pytest.raises(PermissionError):
                owner.prepare(plan)
            assert stat.S_IMODE(created.stat().st_mode) in {0o700, 0o2700}
            created.rename(tmp_path / "unexpected")
            (tmp_path / "moved").rename(created)
            ready = await worker.step()
            assert ready and ready.inode == inode and ready.state == "ready"
            assert await worker.step() is None
            for path in ("helio", "helio/sun", "helio/sun/fields"):
                assert stat.S_IMODE((tmp_path / path).stat().st_mode) == 0o2750
            base = tmp_path / ready.path
            assert stat.S_IMODE(base.stat().st_mode) == 0o2770
            item = base / "sample.bin"
            item.write_bytes(b"measurement")
            item.chmod(0o660)
            private = base / "private"
            private.write_text("hidden")
            private.chmod(0o600)
            (base / "symlink").symlink_to(item)
            (base / "directory").mkdir()
            (base / "directory").chmod(0o2770)
            (base / "directory" / "second").hardlink_to(private)
            fs = Files(root, volume, ready)
            assert {e.name: e.readable for e in fs.list().items} == {
                "directory": True,
                "sample.bin": True,
                "private": False,
                "symlink": False,
            }
            private.chmod(0o660)
            assert not fs.list("directory").items[0].readable
            for i in range(55):
                (base / "directory" / f"part{i:02}").touch()
            listing = fs.list("directory")
            assert len(listing.items) == 50 and listing.next_cursor
            assert len(fs.list("directory", listing.next_cursor).items) == 6
            for dry_run in (True, False):
                with pytest.raises(Conflict):
                    await lake.collections.delete(PLATFORM_ADMIN, ready.id, 1, dry_run)
            assert (await client.get(url + "/files", headers=reader)).status_code == 404
            assert (
                await client.post(url + "/activate", headers={**writer, "If-Match": '"1"'})
            ).status_code == 200
            assert (await client.get(status, headers=reader)).json()["state"] == "ready"
            assert (await client.post(status + "/retry", headers=writer)).status_code == 403
            private_app = Reader(volume, secret)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=private_app.app)
            ) as transport:
                previous = api.runtime.http
                api.runtime.http = transport
                try:
                    monkeypatch.setenv(raw.reader_secret_env, "c" * 48)
                    assert (await client.get(url + "/files", headers=reader)).status_code == 503
                    monkeypatch.setenv(raw.reader_secret_env, secret)
                    # A linked Polaris catalog without a working reader still serves Raw files.
                    catalog = "/api/v1/catalogs/sun"
                    binding = await client.get(catalog + "/binding", headers=admin)
                    linked = await client.put(
                        catalog + "/binding",
                        headers={**admin, "If-Match": binding.headers["etag"]},
                        json={
                            "deployment": "lab",
                            "realm": "HURON",
                            "catalog": "sun",
                            "namespace": [],
                            "identity": "sun-1",
                        },
                    )
                    assert linked.status_code == 200
                    unavailable = await client.get(
                        catalog + "/native?kind=namespace", headers=reader
                    )
                    assert unavailable.status_code == 503
                    page = await client.get(
                        url + "/files", params={"path": "directory"}, headers=reader
                    )
                    cursor = page.json()["next_cursor"]
                    assert cursor
                    last = await client.get(
                        url + "/files",
                        params={"path": "directory", "cursor": cursor},
                        headers=reader,
                    )
                    assert len(last.json()["items"]) == 6
                    response = await client.get(url + "/files", headers=reader)
                    assert response.status_code == 200 and len(response.json()["items"]) == 4
                    for path in ("symlink", "private", "directory", "directory/second"):
                        assert (
                            await client.get(
                                url + "/download", params={"path": path}, headers=reader
                            )
                        ).status_code == 404
                    for path in ("../secret", "/etc/passwd", ".huron-volume"):
                        assert (
                            await client.get(
                                url + "/download", params={"path": path}, headers=reader
                            )
                        ).status_code == 422
                    response = await client.get(url + "/download?path=sample.bin", headers=reader)
                    assert response.content == b"measurement"
                    assert response.headers["content-disposition"].startswith("attachment")
                    assert "no-store" in response.headers["cache-control"]
                    base.chmod(0o750)
                    assert (await client.get(url + "/files", headers=reader)).status_code == 404
                    base.chmod(0o2770)
                    await lake.grants.set_organization_role(
                        PLATFORM_ADMIN, "helio", Role.READER, []
                    )
                    assert (
                        await client.get(url + "/download?path=sample.bin", headers=reader)
                    ).status_code == 404
                finally:
                    api.runtime.http = previous


async def test_polaris_dispatch_skips_even_a_pending_filesystem_parent(tmp_path: Path) -> None:
    raw = profile(tmp_path)
    store = _ObservedStore()
    async with service(store=store, raw_profiles={"solar": raw}, polaris_enabled=True) as api:
        lake = api.runtime.lake
        admin = await api.headers("alice")
        org = (await lake.organizations.create(PLATFORM_ADMIN, "solar")).organization
        await lake.storage.bind(PLATFORM_ADMIN, org.name, org.id, "solar")
        owner = _Owner()
        worker = Provisioner(store, api.clock, raw.identity("solar"), owner)
        await worker.step()
        catalog = (await lake.catalogs.create(PLATFORM_ADMIN, org.name, "sun")).catalog
        path = "/api/v1/catalogs/sun/namespaces"
        body = {"name": "models", "backend": "polaris"}
        store.lookups.clear()
        created = await api.client.post(path, headers=admin, json=body)
        assert created.status_code == 201 and not created.json()["storage"]
        assert not store.lookups
        assert set(store.state.directories) == {org.id, catalog.id}
        inherited = await api.client.post(path, headers=admin, json={"name": "data"})
        assert inherited.status_code == 409
        assert store.lookups == [catalog.id]
        await worker.step()
        local = await api.client.post(
            path, headers=admin, json={"name": "data", "backend": "filesystem"}
        )
        assert local.status_code == 201 and local.json()["storage"]
        store.lookups.clear()
        nested = await api.client.post(path, headers=admin, json={**body, "parent": "data"})
        assert nested.status_code == 201 and not nested.json()["storage"]
        assert not store.lookups
        await worker.step()
        assert await worker.step() is None
        assert owner.paths == ["solar", "solar/sun", "solar/sun/data"]
        unbound = await api.client.post(
            path, headers=admin, json={"name": "child", "parent": "models", "backend": "filesystem"}
        )
        assert unbound.status_code == 409


async def test_disabled_or_unknown_backend_never_falls_back_to_inheritance(api: Service) -> None:
    admin = await api.headers("alice")
    await api.runtime.lake.organizations.create(PLATFORM_ADMIN, "solar")
    path = "/api/v1/organizations/solar/catalogs"
    for backend, expected in [("polaris", 409), ("unknown", 422), ("filesystem", 409)]:
        response = await api.client.post(
            path, headers=admin, json={"name": "sun", "backend": backend}
        )
        assert response.status_code == expected
    created = await api.client.post(path, headers=admin, json={"name": "sun"})
    assert created.status_code == 201 and not created.json()["storage"]


async def test_disabled_filesystem_preserves_reservations_and_never_calls_the_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = profile(tmp_path)
    store = MemoryStore()
    profiles = {"solar": raw}
    async with service(store=store, raw_profiles=profiles) as api:
        lake = api.runtime.lake
        worker = Provisioner(store, api.clock, raw.identity("solar"), _Owner())
        org = (await lake.organizations.create(PLATFORM_ADMIN, "solar")).organization
        await lake.storage.bind(PLATFORM_ADMIN, org.name, org.id, "solar")
        await worker.step()
        await lake.catalogs.create(PLATFORM_ADMIN, org.name, "sun")
        await worker.step()
        await lake.namespaces.create(PLATFORM_ADMIN, "sun", "", "fields", True)
        await worker.step()
        first = await lake.collections.create(
            PLATFORM_ADMIN, "sun", "fields", "ready", VALID_METADATA
        )
        await worker.step()
        second = await lake.collections.create(
            PLATFORM_ADMIN, "sun", "fields", "pending", VALID_METADATA
        )
        ready, pending = first.collection.id, second.collection.id

    def unexpected_read(request: httpx.Request) -> httpx.Response:
        pytest.fail("The disabled reader received a request.")

    monkeypatch.setenv(raw.reader_secret_env, "b" * 48)
    async with service(store=store, raw_profiles=profiles, filesystem_enabled=False) as offline:
        admin = await offline.headers("alice")
        lake = offline.runtime.lake
        before = store.state.copy()
        async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected_read)) as reader:
            original = offline.runtime.http
            offline.runtime.http = reader
            try:
                for suffix in ("files", "download?path=data"):
                    response = await offline.client.get(
                        f"/api/v1/collections/{ready}/{suffix}", headers=admin
                    )
                    assert response.status_code == 409
            finally:
                offline.runtime.http = original
        for record in (ready, pending):
            with pytest.raises(Conflict):
                await lake.collections.activate(PLATFORM_ADMIN, record, 1)
            with pytest.raises(Conflict):
                await lake.collections.delete(PLATFORM_ADMIN, record, 1, False)
        with pytest.raises(Conflict, match="disabled"):
            await lake.collections.create(PLATFORM_ADMIN, "sun", "fields", "extra")
        with pytest.raises(Conflict, match="disabled"):
            await lake.storage.status(PLATFORM_ADMIN, pending, retry=True)
        assert store.state == before
        assert (await lake.collections.get(PLATFORM_ADMIN, pending)).storage == "pending"
    async with service(store=store, raw_profiles=profiles) as restored:
        lake = restored.runtime.lake
        assert (await lake.collections.activate(PLATFORM_ADMIN, ready, 1)).storage == "ready"
        with pytest.raises(Conflict, match="ready"):
            await lake.collections.activate(PLATFORM_ADMIN, pending, 1)


@pytest.mark.parametrize("wrong_profile", [False, True])
async def test_dispatch_rechecks_a_new_filesystem_binding_on_each_replica(
    tmp_path: Path, wrong_profile: bool
) -> None:
    store = _ObservedStore()
    raw = profile(tmp_path)
    profiles = {"solar": raw.model_copy(update={"filesystem": "other"})} if wrong_profile else {}
    async with (
        service(store=store, raw_profiles=profiles, polaris_enabled=True) as old,
        service(store=store, raw_profiles={"solar": raw}) as new,
    ):
        lake = new.runtime.lake
        worker = Provisioner(store, new.clock, raw.identity("solar"), _Owner())
        org = (await lake.organizations.create(PLATFORM_ADMIN, "solar")).organization
        await lake.storage.bind(PLATFORM_ADMIN, org.name, org.id, "solar")
        await worker.step()
        await lake.catalogs.create(PLATFORM_ADMIN, org.name, "sun")
        await worker.step()
        await lake.namespaces.create(PLATFORM_ADMIN, "sun", "", "fields", True)
        await worker.step()
        draft = await lake.collections.create(
            PLATFORM_ADMIN, "sun", "fields", "run", VALID_METADATA
        )
        await worker.step()
        replica = old.runtime.lake
        store.lookups.clear()
        namespace = await replica.namespaces.create(
            PLATFORM_ADMIN, "sun", "", "remote", backend="polaris"
        )
        assert not namespace.storage and not store.lookups
        before = store.state.copy()
        with pytest.raises(Conflict):
            await replica.catalogs.create(PLATFORM_ADMIN, "solar", "new")
        with pytest.raises(Conflict):
            await replica.collections.activate(PLATFORM_ADMIN, draft.collection.id, 1)
        assert store.state == before


class _Owner:
    def __init__(self) -> None:
        self.paths: list[str] = []

    def prepare(self, directory: Directory) -> int:
        """Record each path and return a distinct inode."""
        self.paths.append(directory.path)
        return len(self.paths)


class _ObservedStore(MemoryStore):
    def __init__(self) -> None:
        super().__init__()
        self.lookups: list[uuid.UUID] = []

    @asynccontextmanager
    async def transaction(self, *, snapshot: bool = False) -> AsyncGenerator[MemoryTransaction]:
        """Observe all directory lookups made by a request."""
        async with super().transaction(snapshot=snapshot) as tx:
            tx.directories = _ObservedDirectories(tx.state, self.lookups)
            yield tx


class _ObservedDirectories(MemoryDirectories):
    def __init__(self, state: MemoryState, lookups: list[uuid.UUID]) -> None:
        super().__init__(state)
        self.lookups = lookups

    async def get(self, resource: uuid.UUID, *, lock: bool = False) -> Directory | None:
        """Remember which resources needed a directory check."""
        self.lookups.append(resource)
        return await super().get(resource, lock=lock)
