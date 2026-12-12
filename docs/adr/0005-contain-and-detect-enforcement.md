# Contain and detect, not prevent

Status: superseded (2026-12-06). The [metadata catalog amendment](../../IMPLEMENTATION_PLAN.md#amendment-2026-12-06-manage-raw-collection-metadata)
leaves filesystem permissions and checks for changes to raw data with the storage owner.

## Context

Scientists own the files they write over NFS, and only a directory's owner can change its ACL.

## Decision

Structural directories are writable only by admins; collection directories by contributors; huron check reports manual writes, changed files and ACL drift.

## Consequences

Cheap and transparent. It does not stop a contributor writing into their own collection by hand; a service-side writer would be needed for that.
