# How Huron works

Huron helps scientists find and describe raw data. It records collection metadata and controls
access to the catalog and file downloads. The storage owner controls direct NFS access.

## What Huron is for

Use the CLI or web to find a collection by name, description or label. A record can describe data
in any storage system. A catalog entry has its own revision and an audit history.

## Organizations, catalogs, namespaces and collections

An organization contains catalogs. Each catalog can have several levels of namespaces.

<figure class="architecture-components flow">
  <img src="../../web/docs-site/public/diagrams/collection-path.svg" width="448" height="366" alt="The organization helio contains the heliophysics catalog. Inside solar-wind, the ace namespace holds the mag-l2-2024 collection." />
  <figcaption>The full identifier starts at the catalog. Each dot separates two levels.</figcaption>
</figure>

- An **organization** is the top-level scope for catalogs and grants.
- A **catalog** is a tree of namespaces and collections in one organization. It has one metadata
  schema.
- A **namespace** is a level in a catalog. It holds other namespaces. It holds collections only when
  it allows them.
- A **collection** describes one body of raw data with metadata.

A collection belongs to one namespace and cannot contain another collection. A namespace can hold child namespaces and
collections. A catalog supplies the metadata schema and access rules for every collection below it.

An identifier names a namespace or a collection. It is the catalog, the namespaces and the name,
with dots between them. The organization is not part of the identifier.

Catalog names and organization names are unique in the service. A namespace and a collection never
have the same name under one parent. Each name uses lowercase letters, digits, `-` and `_`, and
starts with a letter or a digit. Huron reserves the names `huron` and `metadata`.

Each name has at most 63 bytes, and a full identifier has at most 255 bytes. A display name or a
metadata title can use spaces and uppercase letters. Changing a title does not change the
identifier. Huron does not move or rename organizations, catalogs, namespaces or
collections.

The CLI reads an identifier relative to the current catalog first. When that identifier names
nothing in the current catalog, the CLI reads it as written. Thus `solar-wind.ace.mag-l2-2024` and
`heliophysics.solar-wind.ace.mag-l2-2024` name the same collection while `heliophysics` is current.
[Finding your way](../user-guide.md#finding-your-way) shows how to select the current catalog.

## Where metadata and files live

The CLI and web app send metadata changes to the same API. The API checks your permissions
and saves the catalog record and its history in PostgreSQL. The measurement files stay on the storage system.

An organization can use Huron for metadata alone. With **managed storage**, Huron also builds a directory tree on NFS.
By default, a child of a managed directory gets a directory request.
Catalogs and namespaces created for Polaris skip that request.
A separate worker, the **directory owner**, creates the directory on a writable NFS mount.

<figure class="architecture-components flow">
  <img src="../../web/docs-site/public/diagrams/managed-storage.svg" width="448" height="452" alt="The API saves a record and a pending directory request in PostgreSQL. A directory owner creates the directory on a writable NFS mount and reports Ready or Blocked." />
  <figcaption>Wait for Ready before you add a child or activate a collection. If you see Blocked, contact your administrator.</figcaption>
</figure>

The catalog identifier starts with the catalog name. The NFS path also includes the organization name, here `helio`.

- **Catalog identifier** — `heliophysics.solar-wind.ace.mag-l2-2024`
- **Directory relative to the NFS mount** — `helio/heliophysics/solar-wind/ace/mag-l2-2024`

To copy files into a draft, you need a writable mount and membership in the NFS writer group.
For downloads through [Files](../user-guide.md#files-on-managed-storage), a private reader uses a read-only mount.
See [how the backend creates directories](../architecture.md#managed-nfs-directories) and [how clients sign in](../architecture.md#sign-in-and-the-token-exchange).

## Who does what

Operators run the service and the web app. They can [declare organizations in the service configuration](../operator.md#configuration).
The table shows what each role can do when Huron uses the company directory for group membership.

| Role | Can do |
| --- | --- |
| Platform Admin | Every privilege. Creates organizations in unmanaged mode and publishes platform schemas. |
| Org Admin | Creates catalogs, grants the Catalog Admin role and publishes organization schemas. |
| Catalog Admin | Creates namespaces, assigns the schema of the catalog, grants the Reader and Contributor roles and deletes any collection. |
| Contributor | Creates collections, publishes metadata and deletes collections they created. |
| Reader | Browses, searches and reads the audit log. |

For direct grants and OIDC group claims, administrators grant Catalog Admin on a catalog. They grant Reader and Contributor on an organization.
No role can delete a resource with a reserved directory.
[Access and roles](access-and-roles.md) describes the scopes and delegation rules.

## The collection lifecycle

A Contributor reserves a name with a draft, supplies metadata and activates the record. Readers see
active and incomplete collections. A new catalog requirement can make an active collection incomplete.
A valid metadata change makes it active again.
For managed storage, Huron requests a writable directory at draft creation. Activation waits for the directory.
Readers use [Files](../user-guide.md#files-on-managed-storage) after activation. Deletion of an unbound record preserves its audit history.

[Find a collection with the CLI](../cli-quickstart.md) or [create a draft](../cli-recipes.md#create-a-draft-collection).
See [Metadata and schemas](metadata-and-schemas.md)
for validation and schema pins.

## Assets and native records

Open **Assets** in a catalog or namespace to check its link and the operations you can use.
A deployment can support local collections, Polaris, or both. Each catalog and namespace needs its own Polaris link.
A link records the expected target. The operator must also approve the native identity for live reads.

For example, inspect the namespace and its local descriptions with these commands.

```sh
datalake get hierarchy heliophysics --namespace solar-wind
datalake get assets heliophysics solar-wind
```

When a reader is available, use `datalake get native heliophysics --namespace solar-wind --kind icechunk`.
Use `--kind iceberg` for tables. Supply a native name as a single value to `--name`, even when it contains dots.
An unavailable service can prevent a live lookup. You can still read authorized local descriptions.

A schema publisher can map fields to concepts for one schema version.
A catalog administrator can then describe a settled collection, an Icechunk repository or an Iceberg table.
Each description has a permanent ID, a processing level and its original mapping version.
To relate two descriptions, supply both IDs and the evidence. You need update permission in both catalogs.
A reader must have access to both descriptions to see the assertion.

Use **Requests** on a linked namespace to inspect a registration request.
You can cancel pending work. A blocked request needs inspection before you retry it.
A retry checks the original registration. It cannot create a second one.
An approved tool must initialize a new Icechunk repository before use.
