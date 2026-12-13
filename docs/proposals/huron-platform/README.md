# Huron management console and data lake

**Platform design · 12 December 2026**

The console, API and CLI support catalog management, protected edits, schema history, scoped search and optional NFS directories.
See the [operator guide](../../operator.md) for the configuration that runs today.
The sections below also describe planned work. Remote Icechunk catalogs, live module switching, directory retirement and automatic drift checks remain proposals.
The console uses the existing shared Svelte controls. The shadcn-svelte migration remains open.

A scientist should be able to find data by topic, see who can use it and open the files.
An administrator should be able to create the entire hierarchy and manage access in the same workspace.
Both the console and the CLI use one Huron API.

```mermaid
flowchart TB
  Browser --> Web["SvelteKit console · shadcn-svelte"]
  Web -->|HuronApi| API["Huron API · identity, roles, search, audit"]
  CLI --> API
  IdP["Company OIDC"] -->|Verified identity| API
  API --> PG[("PostgreSQL")]
  API --> Raw["Raw · namespaces, schemas and collections"]
  API --> Ice["Icechunk · catalog adapter"]
  Raw -->|Durable operations| Owner["Directory owner"]
  Raw -->|File requests| Reader["Read-only service"]
  Owner --> NFS[("NFS")]
  Reader --> NFS
  Writer["LDAP writer on a managed client"] -->|Direct copies| NFS
  Ice --> Polaris["Polaris · Icechunk registrations"]
```

| Review question | Design |
| --- | --- |
| Can a new user find data without knowing its path? | [First visit, search and the console](console.md) |
| Which edits work today, and how do we add them to the console? | [CLI, API and web editing plan](editing.md) |
| How will Huron combine keyword and semantic search? | [PostgreSQL, pgvector and Valkey](search.md#engine-choice) |
| How will we verify support for 100 and 500 active users? | [OpenShift validation](../performance-tests.md#openshift-validation) |
| Who can create, administer and read each object? | [Hierarchy](#hierarchy) and [access](#access) |
| How do contributors write drafts and readers get files without ACLs? | [Raw storage and file access](raw.md) |
| How do we deploy either module or both? | [Configuration, API and the Polaris extension](deployment.md) |
| Which branch should we start from? | [Existing work and rollout](#existing-work-and-rollout) |

## A first visit

1. Mina signs in and searches **solar wind** in Heliophysics. She has the Org Reader role.
2. She sees **Solar wind measurements**, its catalog path and a matching description. She opens **Files** and downloads a measurement.
3. Jo, an Org Contributor, follows the same breadcrumb to **Fields**. He selects **New collection** and reviews the destination and writer group.
4. Jo creates `run042`. The owner process prepares the directory immediately. Jo can copy files into the draft once storage reports **Ready**.
5. Jo completes the required metadata and selects **Activate**. Mina can now find the collection and read files through Huron.

**Confirmed requirements.** Drafts get writable directories at creation. Org Readers need file access through a separate read-only path.
**Proposed defaults.** Use a read-only service. Readers see active and incomplete collections. Drafts stay visible to contributors and administrators.
Activation controls reader visibility. It does not freeze files.

## Hierarchy

```text
Heliophysics                         organization  helio
├── sun                              Raw catalog
│   └── psp                          namespace     Collections off
│       └── fields                   namespace     Collections allowed
│           ├── calibration          namespace     Collections off
│           └── run042               collection    sun.psp.fields.run042
└── models                           Icechunk catalog, if enabled
    └── forecasts                    Polaris namespace
        └── solar-wind               Icechunk registration
```

- A Datalake Admin creates organizations. An Org Admin creates catalogs within one organization.
  Keep stable IDs and globally unique Huron catalog names. Display names may change without moving data.
- Each catalog has one immutable kind, Raw or Icechunk. An organization can have both kinds.
  The catalog kind decides which module owns the contents. Only Raw catalogs require a metadata schema.
- A Raw catalog holds namespaces. Every collection has exactly one namespace in the same catalog.
  Creating `sun.run042` fails. Creating `sun.psp.run042` fails because `psp` disallows collections.
- A namespace can always contain child namespaces. **Allow collections** applies only to direct children and defaults to off.
  Show the policy separately from the visible count. An enabled, empty namespace can accept its first collection.
- Sibling namespaces and collections share a name pool. Reserve names across drafts, pending work and retained paths.
  Prevent a concurrent create and policy change from passing separate checks. Use the same catalog lock for both.
- Reject disabling a namespace with direct collections, including drafts. Reject removal of nonempty parents.
  Keep the [segment and identifier rules](../../../src/huron/schema/naming.py) and enforce catalog membership in database keys.
  Enforce a composite reference from each collection's catalog and namespace IDs to the same namespace row.
- Keep the registry, exact catalog version, optional collection pin, inline override and version checks.
  A schema change can mark an active collection incomplete. Restoring valid metadata restores active status. Neither change alters directory permissions.

## Access

Use [Polaris's scoped privilege model](https://polaris.apache.org/releases/1.9.1/managing-security/access-control/) as a reference.
Huron assigns five fixed roles. Check the privilege for the requested action and resource on every call.
The proposed scopes below narrow several current grant options.

| Role | Grant scope | What the role permits | Roles it can assign |
| --- | --- | --- | --- |
| Datalake Admin | Entire deployment | Full Huron control and visibility, including all organizations, administration, platform schemas, storage bindings and recovery | All five at their defined scopes |
| Org Admin | One organization | All its catalogs, organization settings and schemas, catalog creation, removal and all catalog operations | Catalog Admin on a named catalog, Org Contributor and Org Reader within this organization |
| Catalog Admin | One catalog | [Edit the catalog display name and description](deployment.md#editing-catalog-details). Manage namespaces, collection policy, schema assignment, all collections and storage retries. | None |
| Org Contributor | All present and future catalogs in one organization | Reader actions, create collections, edit any collection's metadata, see and activate any draft, remove own empty drafts | None |
| Org Reader | All present and future catalogs in one organization | Browse, search, see published metadata, read available files and inspect repository registrations | None |

Admins also have the content privileges of contributors inside their scope.
Only a Datalake Admin can bind a storage profile or Polaris connection to an organization.
A Catalog Admin can see the containing organization and their catalog. Sibling catalogs need their own grant.
Only Catalog Admins and higher can retire active or incomplete collections or remove another person's draft.
Every removal requires an empty directory.
The [extension contract](deployment.md#icechunk-in-polaris) specifies additional checks on remote operations.

Grants add privileges within their scope. One grant cannot cancel another. The console shows each source and where to edit it.
A grant on a child never grants authority over the parent. Users without grants see their own account and how to request access.
Hidden resources return 404. Denied actions on visible resources return 403.
Apply these rules to direct URLs, suggestions, counts, logs, operation status and exports.
Limit full grant lists, account lookup and administrative audit to authorized managers within scope.
Show other users their own sources, access contact and permitted activity. Exclude draft details from reader-visible events.

**Direct NFS access is separate.** On an authorized mount, the organization's LDAP writer group can write to every ready collection in that organization.
This includes drafts. A Huron role cannot grant Linux group membership. Revoking only a Huron role leaves that direct access intact.
The [storage design](raw.md#two-independent-access-checks) covers how to check both.

### Sign-in and role assignment

Keep company OIDC for both modes. The web uses the authorization code flow with PKCE. The CLI retains its browser and device flows.
The broker validates the company ID token before using claims. Check the issuer, audience, allowed signing algorithm, signature, time limits and applicable authorized party.
Check state and nonce where the flow uses them. Identify accounts by the verified issuer and subject, never by email or display name.
Verify that the web and CLI receive matching subjects for the same account.
See [OpenID Connect Core](https://openid.net/specs/openid-connect-core-1_0.html#ClaimStability).

| Deployment setting | Input to Huron grants | Resolution |
| --- | --- | --- |
| `oidc_groups` | Group strings from the verified company JWT | Read one configured [JSON Pointer](https://datatracker.ietf.org/doc/html/rfc6901), such as `/groups` or `/company/groups`. Match exact values to scoped group grants. |
| `internal` | Stable Huron account ID | Ignore group claims. Resolve direct assignments to signed-in accounts. No local passwords or directory lookup. |

Choose one source for the deployment. Keep inactive assignments for review and exclude them from authorization.
In group mode require a bounded array of nonempty strings. Reject missing, malformed or truncated claims at exchange.
An empty array grants nothing. Deduplicate names. Never infer roles or numeric GIDs from group text.

Seed one protected Datalake Admin group or account in the selected mode.
For internal mode, the operator can derive the existing deterministic account UUID from a verified issuer and subject.
Test the bootstrap identity before switching. Refuse removal of the last administrator.
Account pages expose a copyable ID. Grant editors can resolve an exact ID and confirm the intended account without listing every user.

Issue short-lived Huron tokens. Check current grants in the request transaction.
A grant revocation applies on the next request. A changed upstream group claim needs a fresh ID token.
Propose a 15-minute maximum for group evidence, measured from the upstream issue time and capped by upstream expiry.
Exchanging the same token cannot extend that limit. On mode, issuer or claim changes, invalidate prior sessions and tokens across replicas.
Record the actor ID, source, scope, action, outcome and correlation ID. Exclude tokens and raw claim payloads.

## Existing work and rollout

The [current roadmap](https://github.com/karthedew/huron/issues/35) and [epic 28](https://github.com/karthedew/huron/issues/28)
describe a metadata catalog independent of storage. This proposal would change storage ownership, authorization, web writes and integration scope.
It leaves the binding [implementation plan](../../../IMPLEMENTATION_PLAN.md#amendment-2026-12-06-manage-raw-collection-metadata)
and [web design](../../web-design.md) in force during review.

| Source inspected | Reuse | Leave behind or review |
| --- | --- | --- |
| [main at 50102ab](https://github.com/karthedew/huron/tree/50102abd58824a93f7fb61bbae1be8b47aa90a0d) | Explicit namespaces, collection policy, OIDC, API, schemas and tests | CLI ownership of directories, ACL plans and file commits |
| Working tree on `main` | Account grants, pins, archive migration, metadata lifecycle, search and server-side web client | Uncommitted work. Preserve and verify it before establishing a baseline. Its metadata-only service ignores legacy storage roots. |
| [tusd-integration](https://github.com/karthedew/huron/tree/41a5ea7ec45c2d49b514509a7c523149df5168a7) | Study path checks, directory ownership and repair patterns | Its service controls uploads and clients mount for reads only. Its `0003_uploads` and local `0003_metadata_catalog` both descend from `0002`. |
| [raw-storage](https://github.com/karthedew/huron/tree/225ebd389ef49138b606dd803cbc2d78914489b9) | Historical Polaris screens and fixtures | Older hierarchy, authority model and obsolete `icechunk-tables` paths |

**Recommendation.** Preserve the working tree on main as the candidate baseline. Review the other branches for specific ideas.
Avoid a wholesale merge or an automatic migration between the two `0003` histories.

### Proposed sequence and exit checks

1. **Review the design.** Walk through the [first-use tasks](console.md#usability-review) with new readers, contributors and admins.
   Verify NFS identity assumptions on a disposable export. Record accepted changes in dated plan and web amendments, the repository rules and the roadmap.
2. **Protect existing data.** Inventory the actual migration head. Back up the database and storage. Rehearse restore.
   Compare IDs, grants, schema versions, audit history and archived inventory before and after migration.
   Keep the old storage untouched. Mark legacy collections unbound until a reviewed mapping proves their identity and permissions.
   Never infer ownership from an old username or emptiness from an archived inventory.
3. **Establish authority.** Verify both identity modes, role scope and revocation across API, CLI and console.
   Keep `platform_admin` as the stored name for Datalake Admin. Retain `contributor` and `reader` at organization scope.
   Report catalog-only members and organization-wide catalog admins for explicit conversion. Never widen a grant automatically.
4. **Prove that both clients can edit the same record.** Follow the [editing plan](editing.md).
   Protect local CLI drafts. Test a collection edit from both clients. Add catalog details to both clients.
5. **Prove one complete Raw workflow.** Create an organization, catalog, namespace and draft from the console.
   Verify a real group copy, a denied parent write, safe retry, activation and a successful reader download.
   Verify that the CLI sees the same data and cannot bypass permissions.
6. **Complete management and search.** Test every role, onboarding, error recovery, audit, keyboard access and the [search acceptance cases](search.md#search-acceptance-cases).
   Exercise enrollment and offboarding with the directory team.
7. **Add Icechunk independently.** Test discovery, authorized registration and removal, outages and both switches.
   Verify Raw alone without Polaris, Icechunk alone without NFS and both together. Rehearse disable, restore and rollback without deleting data.

### Decisions to confirm before rollout

- Does the site accept shared editing and deletion inside each collection, including ongoing changes after activation?
- Can the storage team isolate each organization's files, supply stable IDs and ensure that copied files allow group reads?
- Do existing catalog-specific grants require narrower access than an organization-wide writer group can provide?
- Which internal Polaris catalogs and credentials can Huron use? Who else can change those registrations?

If file changes need individual approval or immutable publication, direct group writes alone cannot meet that requirement.
That decision changes the data path and belongs before implementation.
