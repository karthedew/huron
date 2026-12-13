"""Review or apply a single organization's move from one platform root to a local root."""

import argparse
import asyncio
import hashlib
import json
import os
import uuid

import asyncpg

from huron.core.lake.schemas.models import BASE_SCHEMA_NAME
from huron.core.lake.schemas.registry import SchemaResolver
from huron.core.metastore.schemas.postgres import PostgresSchemas

_ACTOR = "huron-schema-migration"


def _plan(org, schemas):
    roots = [r for r in schemas if r["organization_id"] is None]
    if len(roots) != 1 or roots[0]["name"] != BASE_SCHEMA_NAME or roots[0]["extends_id"]:
        raise ValueError("This pilot requires one platform root and no other shared versions.")
    root = roots[0]
    own = [r for r in schemas if r["organization_id"] == org]
    if any(r["name"] == BASE_SCHEMA_NAME for r in own):
        raise ValueError("Local root already present or name collision. No changes made.")
    mapping = {}
    pending = [root, *own]
    while pending:
        ready = [r for r in pending if r is root or r["extends_id"] in mapping]
        if not ready:
            raise ValueError("Missing, cyclic or foreign parent.")
        for row in ready:
            pending.remove(row)
            previous = max((r["version"] for r in own if r["name"] == row["name"]), default=0)
            mapping[row["id"]] = {
                "id": uuid.uuid5(org, str(row["id"])),
                "name": row["name"],
                "version": previous + row["version"],
                "parent": mapping[row["extends_id"]]["id"] if row["extends_id"] else None,
                "author": row["created_by"],
                "checksum": row["checksum"],
            }
    return mapping


async def _inventory(db, org):
    schemas = await db.fetch(
        """select id,organization_id,name,version,extends_id,created_by,
        encode(sha256(convert_to(document::text,'UTF8')),'hex') as checksum
        from huron.schemas where organization_id=$1 or organization_id is null
        order by name, version""",
        org,
    )
    catalogs = await db.fetch(
        "select id,name,version,schema_id from huron.catalogs where organization_id=$1 order by id",
        org,
    )
    collections = await db.fetch(
        """select c.id,c.catalog_id,c.identifier,c.version,c.state,c.schema_id,
        c.schema_override is not null as has_override,
        encode(sha256(convert_to(row(c.metadata,c.schema_override)::text,'UTF8')),'hex') as checksum
        from huron.collections c join huron.catalogs k on k.id=c.catalog_id
        where k.organization_id=$1 order by c.id""",
        org,
    )
    mapping = _plan(org, schemas)
    if any(r["schema_id"] and r["schema_id"] not in mapping for r in [*catalogs, *collections]):
        raise ValueError("Foreign schema assignment.")
    report = {
        "organization": org,
        "copies": [{"old": key, **v} for key, v in mapping.items()],
        "catalogs": list(map(dict, catalogs)),
        "collections": list(map(dict, collections)),
    }
    return report


async def _validation(db, org):
    resolver = SchemaResolver()
    store = PostgresSchemas(db)
    results = {}
    for row in await db.fetch(
        """select c.id,c.metadata,c.schema_override,c.schema_id,k.schema_id as base,c.state
        from huron.collections c join huron.catalogs k on k.id=c.catalog_id
        where k.organization_id=$1""",
        org,
    ):
        problems = await resolver.problems(
            store, row["base"], row["schema_override"], row["metadata"], row["schema_id"]
        )
        results[row["id"]] = (row["state"], problems)
    return results


async def _audit(db, org, kind, subject, catalog, detail):
    action = "schema.publish" if kind == "schema" else kind + ".assign_schema"
    await db.execute(
        """insert into huron.audit
        (at,actor,action,object_type,object_id,catalog_id,organization_id,detail)
        values(now(),$1,$2,$3,$4,$5,$6,$7)""",
        _ACTOR,
        action,
        kind,
        subject,
        catalog,
        org,
        json.loads(json.dumps(detail, default=str)),
    )


async def _apply(db, report):
    org = report["organization"]
    before = await _validation(db, org)
    store = PostgresSchemas(db)
    mapping = {}
    for copy in report["copies"]:
        old, new = copy["old"], copy["id"]
        mapping[old] = new
        await db.execute(
            """insert into huron.schemas
            (id,organization_id,name,version,extends_id,document,created_at,created_by)
            select $1,$2,name,$3,$4,document,now(),$5 from huron.schemas where id=$6""",
            new,
            org,
            copy["version"],
            copy["parent"],
            _ACTOR,
            old,
        )
        resolver = SchemaResolver()
        if await resolver.resolve(store, old) != await resolver.resolve(store, new):
            raise ValueError("Resolved schema changed.")
        await _audit(db, org, "schema", new, None, copy)
    for kind in ("catalog", "collection"):
        for row in report[kind + "s"]:
            old = row["schema_id"]
            if old is None:
                continue
            new = mapping[old]
            sql = (
                "update huron.catalogs set schema_id=$1,version=version+1 where id=$2"
                if kind == "catalog"
                else "update huron.collections set schema_id=$1,version=version+1,updated_at=now() "
                "where id=$2"
            )
            await db.execute(sql, new, row["id"])
            await _audit(
                db,
                org,
                kind,
                row["id"],
                row.get("catalog_id", row["id"]),
                {"old": old, "schema_id": new},
            )
    if await _validation(db, org) != before:
        raise ValueError("Collection state or validation changed.")


async def _run(args):
    url = os.environ["HURON_DATABASE_URL"].replace("postgresql+asyncpg", "postgresql")
    db = await asyncpg.connect(url)
    try:
        await db.set_type_codec(
            "jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads
        )
        async with db.transaction(isolation="repeatable_read", readonly=args.apply is None):
            if args.apply is not None:
                await db.execute("set local lock_timeout='5s'")
                await db.execute(
                    "lock table huron.organizations,huron.schemas,huron.catalogs,"
                    "huron.collections in share row exclusive mode"
                )
            org = await db.fetchval(
                "select id from huron.organizations where name=$1", args.organization
            )
            if org is None:
                raise ValueError("Unknown organization.")
            report = await _inventory(db, org)
            digest = hashlib.sha256(
                json.dumps(report, sort_keys=True, default=str).encode()
            ).hexdigest()
            if args.apply is not None:
                if digest != args.apply:
                    raise ValueError("Inventory changed or digest is incorrect.")
                await _apply(db, report)
    finally:
        await db.close()
    print(
        json.dumps(
            {"digest": digest, "applied": args.apply is not None, **report}, default=str, indent=2
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("organization")
    parser.add_argument("--apply", metavar="REVIEWED_DIGEST")
    asyncio.run(_run(parser.parse_args()))
