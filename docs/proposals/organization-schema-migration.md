# Move shared schema versions into organizations

**Local pilot · 12 December 2026**

The approved local migration covered astro, geo, helio and planetary.
Each organization now has a copy of huron-base v1.
Heliophysics also has space-weather v2 with the local parent.
Four catalogs use the new versions. All 71 collections kept their states and validation results.
The previous versions remain readable. The pilot made no changes to files or permissions.

## Pilot procedure

The [migration tool](../../scripts/migrate_org_schemas.py) supports one platform root and no other shared versions.
It uses HURON_DATABASE_URL. Run it first on a restored backup. Keep the reports private.
Review every assignment, parent, checksum and collection before you approve a digest.
Pause writes and take a new backup before you apply the same digest to the target.

```sh
uv run python scripts/migrate_org_schemas.py astro
uv run python scripts/migrate_org_schemas.py astro --apply "$REVIEWED_DIGEST"
```

Run one organization at a time. The tool locks the four affected tables across organizations during each transaction.
A changed inventory, missing parent, conflicting root or different validation result stops the transaction.
A repeat after success stops at the existing root. Each new version and assignment has an audit record.
The latest parentless huron-base in the organization determines its default.
Organizations without a local root still use the platform default. Provision a new organization with the same procedure.
Automatic provisioning and retirement of platform publication remain future work.

## Design

Let each organization own the schema versions that its catalogs and collections use.
A catalog selects an organization version as its default.
A collection can pin an additional version from the same organization.
For rules that apply to only one collection, keep its inline override.
The override stays with the collection and has no registry entry.

For example, two organizations can use the same base today.
After migration, each owns a separate copy. Publishing a new version in one has no effect on the other.
An organization administrator can publish reusable rules. Existing collection permissions still govern local changes.

## Dependencies before adoption

- The [bootstrap service](../../src/huron/core/lake/bootstrap.py) installs the platform version of `huron-base`.
- The [registry](../../src/huron/core/lake/schemas/registry.py) permits only that base to have no parent.
- [Catalog creation](../../src/huron/core/lake/catalogs/operations.py) looks up the latest platform base when the caller omits the schema ID.
- Catalogs require a schema ID. Collection pins are optional. A collection can also store a JSON override.
- Published versions are immutable. A change to a parent ID requires a new version identity.

## Proposed sequence

1. **Produce a read-only inventory.** For every organization, list all published versions, parent chains, catalog assignments, pins and overrides.
   Include inactive collections, drafts and versions without current users. Include declared organizations and future provisioning defaults.
   Record all shared versions with no references separately. Check clients, configuration and saved links for IDs outside the database.
   Stop for missing parents, cycles, cross-organization references or conflicting names.
2. **Review a dry run.** Produce a mapping keyed by organization and old version ID.
   Include the proposed name, version, new ID, parent ID and document checksum.
   Reuse an existing local version only after checking its complete lineage and document.
   Request a name mapping for collisions. Preserve the order of versions and their original authorship in the audit record.
   Keep unreferenced shared versions in the archive unless an owner requests a copy.
3. **Prepare compatible readers and writers.** Allow an organization to own a root with no parent.
   Give each organization an explicit default root ID. Install a local root when creating a new organization.
   Use the current base document as a provisioning template. Choose the local root when a catalog request omits a schema.
   During transition, keep existing IDs readable. Reject new references to another organization's versions.
   Update the CLI, API, web forms, search, seed data and import tools together.
4. **Rehearse on a restored backup.** Copy each required shared ancestor once per organization, starting with the root.
   Copy dependent local versions whose parent changes. Retain original entries and IDs for historical reads.
   Stage the mappings outside the active registry. Repeating the same run must produce the same IDs and counts.
5. **Require approval before cutover.** Review the inventory, collision decisions, validation report and backup restore results.
   Start with one organization. Pause schema publication, assignments, pins and affected metadata writes for that organization.
   Recheck the inventory revision. Abort on drift. In one transaction, activate the new versions, update the default and remap assignments and pins.
   Record old and new IDs in an audit event. Leave metadata, overrides, files, ownership and NFS permissions unchanged.
6. **Verify before resuming writes.** Compare resolved documents and effective collection rules before and after migration.
   Preserve numeric precision. Require identical validation errors, collection states, counts and effective access.
   Test a new catalog without a schema ID, version comparisons, search, parent links and collection overrides.
   Verify reader, contributor and administrator access from two organizations. Ensure a copied ID cannot expose another organization's data.
7. **Retire shared writes after all organizations pass.** Stop global publication and assignment.
   Resolve old links in an authorized organization context. Ask for an organization when an old ID maps to several copies.
   Retain the archive and mapping until a separate retention decision. Never choose a copy by name alone.

## Recovery

Before writes resume, revert the organization's default, references and active versions from the mapping in one transaction.
Recheck the original checksums and validation results. Keep the failed attempt in the audit history.
After writes resume, pause changes again and inventory new dependencies before reversal.
Reconcile new writes with the owner. A backup restore must preserve intervening work.

## Open decisions

- Should each organization start with the current base requirements or a smaller template?
- Which external consumers still need platform IDs, and for how long?
- Should a collection ever publish private version history, or is its audited override sufficient?

## Proposed publication workflow after the pilot

A parent contributes rules. A previous version records history. Treat these as separate choices.

- **New schema** starts a named series in the selected organization. Offer **Start from scratch** and **Extend an existing version**.
  The first choice creates a base with no parent. The second requires one exact organization version.
- **New version** opens the latest authored document and its parent selection. Keep the series name fixed.
  Show the proposed version, resolved changes and affected assignments before publication.
  If another writer publishes first, require a fresh review. Never replace a published version.
- Show the latest version and assigned versions separately. A catalog uses one exact version.
  Publishing a new base leaves existing catalogs, child versions and collection pins unchanged.
  To adopt a new parent, publish a new child version. To change a catalog, preview the impact and assign the version.
- Keep huron-base as the initial default for new catalogs. Creating another base leaves that default unchanged.
  A collection pin adds rules to the catalog schema. An inline override stays with one collection.

Use the same publication rules for the API, CLI and web. Keep existing publication permissions.
Before enabling independent bases, identify any mandatory metadata fields that Huron relies on.
Enforce mandatory fields independently of the selected base. Test search, activation, validation and rendering with a minimal base.
Check cross-organization denial, publication races, unchanged historical reads and explicit reassignment.
