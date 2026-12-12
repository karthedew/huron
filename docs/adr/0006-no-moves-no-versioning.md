# No moves and no file versioning

Status: amended (2026-12-06). Catalog identifiers still cannot move. The storage owner now manages
all file history and recovery. See the [metadata catalog amendment](../../IMPLEMENTATION_PLAN.md#amendment-2026-12-06-manage-raw-collection-metadata).

## Context

Moving collections and keeping file history multiply the failure cases of a share the service cannot see.

## Decision

Collections, namespaces, catalogs and organizations are never renamed or moved, and recorded files have no history. Recovery is the storage snapshot policy.

## Consequences

Paths stay stable for readers and pipelines. A mistake is fixed by creating a new collection or restoring from a snapshot.
