# A schema registry, catalog assignment and collection overrides

Status: extended (2026-12-06). A collection can also pin an exact registry version. Catalog
requirements still apply, and the collection keeps its inline override. See [Metadata and schemas](../concepts/metadata-and-schemas.md).

## Context

Science domains need their own required metadata, and some collections need more.

## Decision

Versioned JSON Schema documents extend huron-base; a catalog is assigned one entry; a collection may compose an override on top. Assigning a schema re-validates the catalog's collections.

## Consequences

Search across a catalog can rely on its schema's fields. Overrides can only add or tighten, never drop a required field.
