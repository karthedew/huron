"""One durable, renewable unit of embedding work per published collection."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid

    from huron.core.metastore.rows import Db


@dataclass(frozen=True, slots=True)
class Job:
    """A lease is valid only while the same source version and token remain."""

    id: uuid.UUID
    version: int
    lease: uuid.UUID
    text: str


class IndexQueue:
    """Claim briefly, release locks during inference, then verify the lease again."""

    def __init__(self, db: Db) -> None:
        self._db = db

    async def claim(self) -> Job | None:
        """Recover an abandoned job after one minute. Skip other workers' locks."""
        row = await self._db.fetchrow(_CLAIM)
        return Job(**row) if row else None

    async def retry(self, job: Job) -> bool:
        """Delay a failed lease for up to five minutes without delaying newer work."""
        result = await self._db.execute(
            """update huron.search_jobs set lease=null,
               next_attempt=now()+least(300,power(2,least(attempts,9)))*interval '1 second'
               where id=$1 and version=$2 and lease=$3""",
            job.id,
            job.version,
            job.lease,
        )
        return result == "UPDATE 1"

    async def complete(self, job: Job, model: str, vector: tuple[float, ...]) -> bool:
        """Install a compatible result once. A stale, removed or superseded job does nothing."""
        row = await self._db.fetchrow(
            _COMPLETE, job.id, job.version, job.lease, model, list(vector)
        )
        return row is not None

    async def reindex(self, batch_size: int = 500) -> int:
        """Invalidate leases and requeue all published rows in independent small batches."""
        if not 1 <= batch_size <= 10000:
            raise ValueError("choose a batch size between 1 and 10000")
        after = None
        count = 0
        while batch := await self._db.fetch(_REINDEX, after, batch_size):
            count += len(batch)
            after = batch[-1]["id"]
        return count


# No document, label list, grants or arbitrary JSON leaves PostgreSQL. Even within
# the allowlist, accept primitive strings only and bound every field before transport.
_CLAIM = """
    with pending as (
      select id from huron.search_jobs where next_attempt<=now()
      order by next_attempt,id limit 1 for update skip locked
    ), job as (
      update huron.search_jobs set lease=gen_random_uuid(),attempts=attempts+1,
        next_attempt=now()+interval '60 seconds'
      where id in (select id from pending) returning id,version,lease
    )
    select j.id,j.version,j.lease,concat_ws(chr(10),c.identifier,
       left(huron.search_text(c.metadata->'title'),512),
       left(huron.search_text(c.metadata->'description'),4096),
       left((select string_agg(huron.search_text(item),' ' order by ord)
             from jsonb_array_elements(case when jsonb_typeof(c.metadata->'keywords')='array'
               then c.metadata->'keywords' else '[]'::jsonb end)
               with ordinality as t(item,ord) where ord<=64),1024),
       left(huron.search_text(c.metadata->'instrument'),256),
       left(huron.search_text(c.metadata->'mission'),256)) as text
    from job j join huron.collections c on c.id=j.id and c.version=j.version
    where c.state<>'draft'
"""

# Take the source lock before the job lock, in the same order as the write trigger.
_COMPLETE = """
    with current_source as (
      select id,catalog_id from huron.collections where id=$1 and version=$2
      and state<>'draft' for update
    ), saved as (
      update huron.search_jobs j set embedding=$5::real[],model=$4,next_attempt=null,lease=null
      from current_source c where j.id=c.id and j.version=$2 and j.lease=$3
      returning c.catalog_id
    )
    update huron.search_revisions set semantic=gen_random_uuid()
    where kind='collection' and not draft and owner in (select catalog_id from saved)
    returning owner
"""

_REINDEX = """
    with batch as (
      select c.id,c.catalog_id,c.version from huron.collections c
      where ($1::uuid is null or c.id>$1) and c.state<>'draft'
      order by c.id limit $2 for update
    ), queued as (
      insert into huron.search_jobs(id,version,queued_at,next_attempt)
      select id,version,now(),now() from batch
      on conflict (id) do update set version=excluded.version,queued_at=now(),next_attempt=now(),
          attempts=0,lease=null,model=null,embedding=null
    ), changed as (
      update huron.search_revisions set semantic=gen_random_uuid()
      where kind='collection' and not draft and owner in (select catalog_id from batch)
    )
    select id from batch order by id
"""
