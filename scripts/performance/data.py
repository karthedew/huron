"""Generate disposable survey catalogs and predict ordered pages without querying Huron."""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import islice
from typing import TYPE_CHECKING
from uuid import UUID

if TYPE_CHECKING:
    from collections.abc import Iterable

    import asyncpg

ROLES = ("admin", "contributor", "reader")
PROFILES = (*ROLES, "catalog", "platform")
DISTRIBUTION = (*PROFILES, *("reader",) * 10, *("contributor",) * 5)
_EDITS = 501
_BATCH = 5_000
_PIN = UUID(int=12)
type Row = tuple[str, str]


@dataclass(frozen=True, slots=True)
class Case:
    """A request and its exact ordered result, including any spelling correction."""

    name: str
    params: dict[str, str | list[str]]
    ids: tuple[str, ...]
    paths: tuple[str, ...]
    suggestion: str | None = None
    catalog: bool = False
    second: bool = False


@dataclass(frozen=True, slots=True)
class Dataset:
    """Scale the search surface while keeping the edit targets outside the survey."""

    size: int
    seed: int
    users: int = 500
    large_catalog: bool = False

    def __post_init__(self) -> None:
        if self.size < 10_000 or self.users < 1:
            raise ValueError("Choose at least 10000 collections and one user")

    @property
    def edits(self) -> int:
        """Preserve existing scale fixtures. Add separate edit rows beyond 500 users."""
        return max(_EDITS, self.users + 1)

    def edit_id(self, index: int) -> str:
        """Reserve row zero for conflicts and one other row per active session."""
        if not 0 <= index < self.edits:
            raise ValueError("Edit row outside the fixture")
        return str(UUID(int=1000 + index))

    @property
    def detail(self) -> str:
        """A full identifier visible to all roles."""
        return self._catalogs()[2].row(1)[1]

    def visible(self, role: str) -> int:
        """Count searchable survey collections excluding every tenth row (drafts)."""
        return sum(c.count - c.count // 10 for c in self._catalogs(role))

    def cases(self, role: str) -> tuple[Case, ...]:
        """Derive the oracle from numbered rows and grants, independent of the API."""
        catalogs = self._catalogs(role)
        atlas = next(c for c in catalogs if c.name == "atlas")
        first = catalogs[0]
        common = first.page()
        catalog = atlas.page()
        hidden = role not in ("admin", "platform")
        return (
            _case("exact", self.detail, [atlas.row(1)]),
            _case("common", "observation", common),
            _case("second", "observation", common, second=True),
            _case("rare", "perigee", [atlas.row(1)]),
            _case("typo", "observatoin", [], suggestion="observation"),
            _case("none", "zzzunknown", []),
            _case("restricted-typo", "quarantien", [], suggestion=None if hidden else "quarantine"),
            _case("type", "", [(str(c.id), c.name) for c in catalogs], type="catalog"),
            _case("label", "observation", first.page(2), label="site=north"),
            _case(
                "drafts",
                "unreleased",
                [] if role == "reader" else first.page(10, drafts=True),
                drafts="1",
            ),
            _case("schema", "", first.page(13), schema_id=str(_PIN)),
            _case("suggest", "ob", common, limit=5),
            _case("suggest-prefix", "obse", common, limit=5),
            _case("suggest-restricted", "quarant", [] if hidden else [first.row(1)], limit=5),
            _case("catalog-text", "observation", catalog, catalog=True),
            _case("catalog-second", "observation", catalog, catalog=True, second=True),
            _case(
                "catalog-labels",
                "observation",
                atlas.page(6),
                catalog=True,
                label=["site=north", "band=red"],
            ),
            _case("catalog-state", "observation", atlas.page(7), catalog=True, state="incomplete"),
            _case(
                "fanout",
                "observation",
                [r for c in catalogs for r in c.page()[:5]],
                limit=5 * len(catalogs),
            ),
        )

    def _catalogs(self, role: str = "admin") -> tuple[_Catalog, ...]:
        # Keep the same three grant boundaries at every scale. The "vault" canary
        # and the separate editing organization count toward the requested total.
        count = 4 if self.size < 100_000 else (12 if self.size < 1_000_000 else 24)
        names = ["abyss", "archive", "atlas"] + [f"zone{i:02}" for i in range(3, count)]
        rows, extra = divmod(self.size - _EDITS - 1, count)
        if self.large_catalog:
            rows, extra = 1000, 0
        role = {"platform": "admin", "catalog": "reader"}.get(role, role)
        start, end = {"admin": (0, count), "contributor": (1, 3), "reader": (2, 3)}[role]
        return tuple(
            _Catalog(
                i,
                names[i],
                self.size if i == 2 and self.large_catalog else rows + (i < extra),
                self.seed,
            )
            for i in range(start, end)
        )


async def seed(
    db: asyncpg.Connection, size: int, seed: int, users: int = 500, *, large_catalog: bool = False
) -> None:
    """Create the fixture atomically in an empty database made by migrated_database."""
    data = Dataset(size, seed, users, large_catalog)
    name = await db.fetchval("select current_database()")
    if not re.fullmatch(r"huron_test_[0-9a-f]{12}", name):
        raise ValueError("Use a fresh Huron test database")
    async with db.transaction():
        if await db.fetchval("select exists(select from huron.organizations)"):
            raise ValueError("The performance database already contains organizations")
        # Keep transition tables for the search projection small. These settings
        # end with the seed transaction and never affect measured requests.
        await db.execute("set local work_mem = '32MB'; set local statement_timeout = '90s'")
        await db.execute(_SETUP.replace("EDIT_COUNT", str(data.edits)))
        for c in data._catalogs():
            await db.execute(
                """insert into huron.catalogs
                   (id, organization_id, name, display_name, description, schema_id,
                    version, created_at, created_by)
                   values ($1,$2,$3,$3,'',$4,1,now(),'seed')""",
                c.id,
                UUID(int=1),
                c.name,
                UUID(int=11),
            )
            parent = None
            for depth, part in enumerate(c.path.split(".")):
                uid = UUID(int=200 + c.index * 5 + depth)
                await db.execute(
                    """insert into huron.namespaces
                       (id,catalog_id,parent_id,name,path,collections_allowed,version,
                        created_at,created_by)
                       values ($1,$2,$3,$4,$5,true,1,now(),'seed')""",
                    uid,
                    c.id,
                    parent,
                    part,
                    ".".join(c.path.split(".")[: depth + 1]),
                )
                parent = uid
            for start in range(1, c.count + 1, _BATCH):
                end = min(c.count, start + _BATCH - 1)
                await db.execute(
                    _ROWS,
                    c.id,
                    parent,
                    c.name,
                    c.path,
                    c.count,
                    c.offset,
                    _PIN,
                    start,
                    end,
                )
                if end % 100_000 == 0:
                    print(f"Generated {end:,} collections in {c.name}", flush=True)
        await db.execute(_GRANTS)
        if (
            await db.fetchval("select count(*) from huron.collections")
            != sum(c.count for c in data._catalogs()) + data.edits + 1
        ):
            raise RuntimeError("Unexpected fixture size")
    await db.execute("analyze huron.collections")
    if await db.fetchval("select to_regclass('huron.search_documents') is not null"):
        await db.execute("analyze huron.search_documents")


@dataclass(frozen=True, slots=True)
class _Catalog:
    index: int
    name: str
    count: int
    seed: int

    @property
    def id(self) -> UUID:
        return UUID(int=100 + self.index)

    @property
    def path(self) -> str:
        return ".".join(("runs", "season", "night", "frame")[: 1 + self.index % 4])

    @property
    def offset(self) -> int:
        # PostgreSQL adds a row number to this signed bigint. Reserve one block
        # per catalog and use the low 24 seed bits so the largest block still fits.
        return ((self.seed % 2**24) * 32 + self.index + 1) * 10_000_000_000

    def row(self, n: int) -> Row:
        return str(
            UUID(int=self.offset + n)
        ), f"{self.name}.{self.path}.tile{n:0{max(6, len(str(self.count)))}}"

    def page(self, step: int = 1, *, drafts: bool = False) -> list[Row]:
        # Every catalog has enough matching rows to fill both pages.
        return list(
            islice(
                (self.row(i) for i in range(step, self.count + 1, step) if (i % 10 == 0) == drafts),
                50,
            )
        )


def _case(
    name: str,
    q: str,
    rows: Iterable[Row],
    *,
    suggestion: str | None = None,
    catalog: bool = False,
    second: bool = False,
    limit: int = 25,
    **filters: str | list[str],
) -> Case:
    page = list(islice(rows, limit if second else 0, 2 * limit if second else limit))
    params: dict[str, str | list[str]] = {"q": q, "limit": str(limit), **filters}
    if not catalog and name != "fanout":
        params["org"] = "survey"
    return Case(
        name,
        params,
        tuple(i for i, _ in page),
        tuple(p for _, p in page),
        suggestion,
        catalog,
        second,
    )


_SETUP = """
insert into huron.organizations (id,name,display_name,description,version,created_at,created_by)
select lpad(n::text,32,'0')::uuid,org,org,'',1,now(),'seed'
from (values (1,'survey'),(2,'work'),(3,'vault')) as o(n,org);

insert into huron.schemas (id,organization_id,name,version,document,created_at,created_by)
select lpad(to_hex(n),32,'0')::uuid, lpad(org::text,32,'0')::uuid,'huron-base',v,
       case when org=1 then
       '{"type":"object","properties":{"quality":{"type":"string"}},"required":["quality"]}'
       else '{"type":"object"}' end::jsonb,now(),'seed'
from (values (11,1,1),(12,1,2),(13,2,1),(14,3,1)) as s(n,org,v);

insert into huron.catalogs (id,organization_id,name,display_name,description,schema_id,
                            version,created_at,created_by)
select lpad(to_hex(n),32,'0')::uuid,lpad(org::text,32,'0')::uuid,cat,cat,'',
       lpad(to_hex(s),32,'0')::uuid,1,now(),'seed'
from (values (21,2,'edits',13),(22,3,'hidden',14)) as c(n,org,cat,s);

insert into huron.namespaces (id,catalog_id,name,path,collections_allowed,version,
                              created_at,created_by)
select id,id,'runs','runs',true,1,now(),'seed' from huron.catalogs;

insert into huron.collections (id,catalog_id,namespace_id,name,identifier,state,version,
                               metadata,created_at,created_by,updated_at,activated_at)
select lpad(to_hex(1000+i),32,'0')::uuid,id,id,'row'||i,name||'.runs.row'||i,
       'active',1,'{}',now(),'seed',now(),now()
from huron.catalogs cross join generate_series(0,EDIT_COUNT) as i
where (i=EDIT_COUNT)=(name='hidden');
"""

_ROWS = """
insert into huron.collections (id,catalog_id,namespace_id,name,identifier,state,version,metadata,
                               schema_id,created_at,created_by,updated_at,activated_at)
select lpad(to_hex($6::bigint+i),32,'0')::uuid,$1,$2,tile,$3::text||'.'||$4::text||'.'||tile,
       case when i%10=0 then 'draft' when i%7=0 then 'incomplete' else 'active' end,
       1,jsonb_build_object(
           'title','Observation '||tile||case
             when i%10=0 then ' unreleased'
             when i=1 and $3='abyss' then ' quarantine'
             else '' end,
           'description', case when i%50=1 then repeat('Calibrated field measurements. ',100)
                               else 'Field measurements' end,
           'keywords', case when i=1 and $3='atlas' then '["perigee"]'::jsonb else '[]'::jsonb end,
           'labels',jsonb_build_object(
               'site',case when i%2=0 then 'north' else 'south' end,
               'band',case when i%3=0 then 'red' else 'blue' end))
           || case when i%7=0 then '{}' else '{"quality":"checked"}' end::jsonb,
       case when i%13=0 then $7::uuid end,now(),'seed',now(),
       case when i%10<>0 then now() end
from (select i,'tile'||lpad(i::text,greatest(6,length($5::int::text)),'0') as tile
      from generate_series($8::int,$9::int) i) t
"""

_GRANTS = """
insert into huron.grants (id,scope_type,scope_id,role,ldap_group,created_at,created_by)
select gen_random_uuid(),'organization',id,'org_admin','perf-admin',now(),'seed'
from huron.organizations where name='survey'
union all
select gen_random_uuid(),'catalog',id,role,'perf-'||profile,now(),'seed'
from huron.catalogs join (values
    ('atlas','catalog','catalog_admin'),('edits','catalog','contributor'),
    ('atlas','reader','reader'),('atlas','contributor','contributor'),
    ('archive','contributor','contributor'),('edits','admin','contributor'),
    ('edits','reader','contributor'),('edits','contributor','contributor')
) as g(catalog,profile,role) on name=catalog
"""
