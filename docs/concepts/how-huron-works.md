# How Huron works

Huron helps scientists find and describe raw data. It records collection metadata and controls
access to the catalog and file downloads. The storage owner controls direct NFS access.

## What Huron is for

Use the CLI or web to find a collection by name, description or label. A record can describe data
in any storage system. A catalog entry has its own revision and an audit history.

## Organizations, catalogs, namespaces and collections

Huron has four levels:

```text
organization  helio
└─ catalog    heliophysics          one metadata schema
   └─ namespace  solar-wind
      └─ namespace  ace             allows collections
         └─ collection  run7

identifier:  heliophysics.solar-wind.ace.run7
```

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
nothing in the current catalog, the CLI reads it as written. Thus `solar-wind.ace.run7` and
`heliophysics.solar-wind.ace.run7` name the same collection while `heliophysics` is current.
[Finding your way](../user-guide.md#finding-your-way) shows how to select the current catalog.

## The three parts

Both the CLI and the web send metadata changes to the API. Huron applies the same permissions to both.
The API uses PostgreSQL for the catalog and its history. Neither client needs a data mount.
See [Architecture](../architecture.md) for the request and sign-in paths.

## Who does what

Operators run the service and the web. The role table describes the default directory mode. They can declare the organizations in the service
configuration (see [Configuration](../operator.md#configuration)). Five roles govern catalog operations:

| Role | Can do |
| --- | --- |
| Platform Admin | Every privilege. Creates organizations in unmanaged mode and publishes platform schemas. |
| Org Admin | Creates catalogs, grants the Catalog Admin role and publishes organization schemas. |
| Catalog Admin | Creates namespaces, assigns the schema of the catalog, grants the Reader and Contributor roles and deletes any collection. |
| Contributor | Creates collections, publishes metadata and deletes collections they created. |
| Reader | Browses, searches and reads the audit log. |

In the other two modes, administrators grant Catalog Admin on a catalog. They grant Reader and Contributor on an organization.
No role can delete a resource with a reserved directory.
[Access and roles](access-and-roles.md) describes the scopes and delegation rules.

## The collection lifecycle

A Contributor reserves a name with a draft, supplies metadata and activates the record. Readers see
active and incomplete collections. A new catalog requirement can make an active collection incomplete.
A valid metadata change makes it active again.
For managed storage, Huron requests a writable directory at draft creation. Activation waits for the directory.
Readers use [Files](../user-guide.md#files-on-managed-storage) after activation. Deletion of an unbound record preserves its audit history.

```bash
huron login
huron org helio
huron catalog heliophysics
huron search -q parker
huron checkout solar-wind.ace.run7
huron edit meta
huron validate meta
huron publish meta
```

See the [user guide](../user-guide.md) for the commands and [Metadata and schemas](metadata-and-schemas.md)
for validation and schema pins.
