# Deploy Raw, Icechunk or both

[Design proposal](README.md) · [Console](console.md) · [Raw storage](raw.md) · [Search](search.md)

Use one Huron API and one PostgreSQL database. Each catalog chooses one module when an Org Admin creates it.
The deployment controls which modules are available. The Datalake Admin controls which connections an organization may use.

## Current implementation

Run `datalake get capabilities` or open **Account** to check the deployment.
Raw metadata is always available. The [backend settings](../../operator.md#optional-nfs-directories-and-downloads)
control directory management, downloads and local hierarchy creation for Polaris.
Use [authorization_mode](../../operator.md#choose-one-assignment-source) for group or account assignments.
See [OpenAPI](../../openapi.json) for the implemented routes. The nested module settings and Icechunk adapter below are proposals.

## Configuration

Point `HURON_CONFIG_FILE` at the deployment file. Supply `HURON_DATABASE_URL` separately as a secret.
This example proposes new settings. The [current loader](../../../src/huron/applications/api/settings.py) cannot accept it yet.

```yaml
instance_id: 0192b6a0-0000-7000-8000-000000000001
issuer: https://huron.example.org
company_issuer: https://login.example.org/realms/company
company_audience: huron
authorization_mode: oidc_groups
groups_pointer: /company/groups
platform_admin_group: huron-admins

modules:
  raw:
    enabled: true
    profiles:
      helio-nfs:
        filesystem: helio-volume
        mount: /lake
        owner_uid: 2100
        reader_uid: 2101
        writer_group: helio-contributors
        writer_gid: 4201
  icechunk:
    enabled: true
    connections:
      helio-models:
        endpoint: https://polaris.example.org/api/catalog
        realm: science
        catalog: models
        credentials_ref: polaris-helio-models
```

For [internal assignments](README.md#sign-in-and-role-assignment), replace the three lines from `authorization_mode` through `platform_admin_group`.
Use the verified administrator's account ID in place of this example.

```yaml
authorization_mode: internal
platform_admin_user_id: 3f436dc0-bcb1-5d68-8022-1d1dca845bfc
```

Keep strict YAML validation and environment precedence. Reject duplicate keys, unknown fields, conflicting identity settings and missing required profiles.
Never infer a mount from legacy `root` or `export` fields.
Omit `organizations` for console management. Even an empty list reserves control for the operator.
For an existing deployment, preview the transfer of declared organizations and grants to database ownership.
Remove the legacy key and any environment override after that review.

1. The operator provisions one isolated NFS filesystem for `helio`. The owner worker mounts it at `/lake` with write access.
2. The reader service mounts the same filesystem separately at `/lake` with read-only access. Both processes use GID 4201.
   The API and web processes have no mount. Check [identity and permissions](raw.md) before accepting work.
3. A Datalake Admin binds `helio-nfs` and `helio-models` to the stable organization ID for `helio`.
   In group mode, grant Org Contributor to the exact OIDC group `helio-contributors` in `helio`.
   This grant and membership in the LDAP group remain independent.
4. The Org Admin creates Raw catalog `sun` and connects Icechunk catalog `models`. Huron stores both bindings and audits the actor.

## Module switches

| Raw | Icechunk | Available features and required services |
| --- | --- | --- |
| On | Off | Raw hierarchy, schemas, metadata and files. Deploy the owner and reader. Omit Polaris. |
| Off | On | Remote namespaces and registrations. Deploy the Polaris adapter. Omit NFS, the owner and the reader. |
| On | On | Both catalog kinds, one explorer and one search. Keep separate health checks. |
| Off | Off | Reject this configuration before rollout. |

For an inactive module, `enabled: false` is sufficient. Require no secrets, volumes or network probes.
Start no clients, workers or indexing tasks for it. Hide its resources from navigation, search, counts and suggestions.
Return 404 on direct requests. Protect retained records against parent deletion.
Switches leave NFS access, Polaris privileges, data, bindings, grants and audit history intact.

**Rolling change.** Record a deployment generation and module state in PostgreSQL.
Every replica checks that state before admitting requests or claiming work.

1. Stop new work for the module across all replicas. Drain requests and workers. Resolve uncertain writes before continuing.
2. Mark the module inactive. Reject stale generations. Replace replicas and remove the unused dependencies.
3. To restore service, check the original filesystem or remote identity. Reconcile pending operations and refresh search before admitting traffic.

## API and module responsibilities

Keep the [console client](console.md#one-way-to-call-the-backend) and CLI on `/api/v1`.
Expose enabled modules through `GET /api/v1/capabilities` and permitted actions on each resource.
The API checks both again for every operation. PostgreSQL owns identities, grants, catalog bindings, Raw metadata, operation outcomes and audit history.

Prefer individual grant and revoke operations. Require `If-Match` with the current ETag for grant set replacements and edits to shared settings.
Return 428 for a missing precondition and 412 for a stale version. Preserve the user's edits for comparison.
Keep existing version checks on collection metadata.

### What changes in the contract

Keep the [existing routes](../../openapi.json) for organizations, Raw catalogs, namespaces, grants, schemas and collections.
The following additions use paths relative to `/api/v1`. These interfaces are proposals.

| Request | Result or constraint |
| --- | --- |
| `GET /capabilities` | Enabled modules, assignment mode and supported features. Omit secrets and internal endpoints. |
| `POST /organizations` then `PUT /organizations/{org}/bindings` | Assign approved profile IDs to the organization. Bind each profile to only one organization. Reject overlapping roots. |
| `POST /organizations/{org}/catalogs` | Accept a catalog kind and either a Raw schema or an approved Polaris binding. Keep existing Raw clients compatible. |
| `PATCH /catalogs/{catalog}` | [Edit the display name or description](#editing-catalog-details) with the current catalog ETag. |
| `POST /catalogs/{catalog}/namespaces/{path}/collections` | Return the draft and a durable operation reference. No catalog-root equivalent. |
| `GET /operations/{id}` and `POST /operations/{id}/retry` | Scope status to the resource. Reauthorize retries, check the generation and audit the outcome. |
| `GET /search` | Use one [search contract](search.md#the-search-contract) for suggestions and full results. |
| `GET /collections/{id}/files` and `GET /collections/{id}/download` | List or stream through the [reader service](raw.md#how-readers-get-files). |
| `/catalogs/{catalog}/namespaces/{path}/repositories` | List or register with GET or POST. Append a repository name for GET or DELETE. |

Use the catalog kind to select the namespace owner. Enforce a Raw-only collection policy and reject incompatible operations.
Keep shared catalog IDs and grants. Move kind-specific requirements into the appropriate catalog record.
Require exactly one Raw schema assignment or one Polaris binding. Backfill existing catalogs as Raw without provisioning paths.
Prevent rebinding an occupied profile through an ordinary edit. Require a separate reviewed migration with old and new identities.

### Editing catalog details

**Today.** The [catalog API](../../../src/huron/applications/api/routes/v1/endpoints/catalogs.py) accepts a display name and description at creation.
It can list, read and delete catalogs, read the audit log and read or assign a schema.
It has no operation to edit these two fields. The catalog response includes a version but no ETag.

**Proposal.** Allow a Catalog Admin for that catalog, its Org Admin or a Datalake Admin to edit Huron details.
Apply the same rule to Raw and Icechunk. Keep the ID, catalog name, organization, kind, storage profile and Polaris binding fixed.
An edit changes no NFS paths or Polaris records.

1. Return a strong ETag with `GET /catalogs/{catalog}`. Bind it to the catalog ID, version and representation.
2. Send that exact quoted tag in `If-Match`. Treat the tag as opaque.
3. Accept one or both fields as strings. Require a nonblank `display_name`. An empty `description` clears it.
   Preserve omitted values. Reject an empty object, unknown fields, nulls and invalid values with 422.

```http
PATCH /api/v1/catalogs/sun
If-Match: "f6ea34b0d931"
Content-Type: application/json

{"display_name":"Solar observations","description":"Measurements from Parker Solar Probe."}
```

Lock the catalog and recheck visibility, module and privilege before comparing tags.
Require exactly one strong tag. Return 428 for a missing header, invalid syntax, a weak tag, a wildcard or multiple tags.
Return 412 for a different tag. The console keeps the submitted edits for comparison with a fresh read.
Commit the change, version increment, search update and audit event in one transaction.
Return 200 with the updated catalog and its new ETag.

**Raw schema changes.** Keep schema assignment separate. The existing `PUT /catalogs/{catalog}/schema` revalidates active and incomplete collections.
Propose a read-only impact preview before confirmation. Recompute on assignment because collections can change after the preview.
Add the catalog precondition to assignment when the CLI and console both send it.

**Acceptance checks**

- Edit only the description in each catalog kind. Check that search and the audit log reflect the edit.
- Reject a rename or binding change even if the request also contains a valid display name. Save neither field.
- Deny edits by readers, contributors and administrators outside their scope. Conceal hidden catalogs with 404.
- Submit two edits with one tag. Only the first succeeds. Reject the old tag after deletion and recreation under the same name.

### Schema registry

**Today.** The [API](../../openapi.json) lists versions with GET on `/platform/schemas` or `/organizations/{organization}/schemas`.
Signed-in users can read platform schemas and schemas of organizations they can see.
`GET /schemas/{schema_id}` returns the authored entry. Append `/resolved` to read the document with inherited fields.

POST to either list with `name`, `extends_id` and `document`.
The [registry](../../../src/huron/core/lake/schemas/registry.py) validates the document and parent, then assigns the next immutable version for that name and scope.
Only a Datalake Admin can publish platform schemas. An Org Admin can publish within their organization. A Datalake Admin can publish in any organization.

**Proposal.** Extend the API for the following views and actions.

- Filter by scope and name on the server. Group by scope and name before pagination. Return the latest version and a paged version history.
- **Changes** compares two visible versions of the same schema. Show added and removed fields, changed constraints and changes to required fields.
  Distinguish the previous version from the parent.
- **Used by** lists catalog assignments and direct collection pins separately for the exact version.
  Apply module, resource and draft visibility checks before counting or paging.
- **Validate** runs the publication checks without saving. Return field errors or a resolved preview.
  Repeat authorization and validation at publication.

Publishing changes no assignments. A Catalog Admin or higher [assigns a version separately](#editing-catalog-details).

### Module interfaces

Define each typed port as a `Protocol` in its calling package. Use immutable values and inject adapters at application startup.

| Port | Request and result | Adapter |
| --- | --- | --- |
| `DirectoryStore` | Verified directory plan → observed identity and permissions or a blocked result | Owner worker on one NFS profile |
| `CollectionFiles` | Authorized collection and relative path → bounded listing or byte stream | Private reader service |
| `RepositoryCatalog` | Bound catalog, namespace and repository command → registration, page or outcome | Polaris client |

Keep remote calls outside database transactions. Run the same behavioral tests against fakes and real adapters.
[Search](search.md) uses authorized local metadata and safe Icechunk projections. Recheck remote matches live and exclude unavailable sources.

## Icechunk in Polaris

Target the companion fork's [repository API](https://github.com/karthedew/polaris/blob/95062573438a1b3828c0f75e86c1d0ba3cb9e7e3/spec/polaris-catalog-apis/icechunk-repositories-api.yaml).
Polaris owns namespaces and registrations. Each registration is a [Generic Table](https://github.com/karthedew/polaris/blob/95062573438a1b3828c0f75e86c1d0ba3cb9e7e3/spec/polaris-catalog-apis/generic-tables-api.yaml) of format `icechunk`.
Icechunk owns the repository, snapshots and branches. Registration neither initializes storage nor commits data.

Bind one Huron catalog to one unique endpoint, realm and existing internal Polaris catalog.
Check its type separately from `GET /v1/config?warehouse=models` because external catalogs can advertise unsupported operations.
Check the realm flag `ENABLE_ICECHUNK_REPOSITORIES` and advertised routes.
Use `/polaris/v1/{prefix}/namespaces/{namespace}/icechunk-repositories` relative to the configured endpoint.
Encode nested levels with `%1F`. Never bypass the [extension's checks](https://github.com/karthedew/polaris/blob/95062573438a1b3828c0f75e86c1d0ba3cb9e7e3/site/content/in-dev/unreleased/icechunk-repository.md) through generic endpoints.

Resolve the secret reference server-side for a dedicated principal scoped to this catalog.
Polaris checks that principal. Huron checks the individual and records both identities.

| Huron permission | Remote operation | Polaris privilege |
| --- | --- | --- |
| Org Reader or higher in scope | List and inspect | `TABLE_LIST`, `TABLE_READ_PROPERTIES` |
| Catalog Admin or higher | Register a name and approved location | `TABLE_CREATE` |
| Catalog Admin or higher | Remove the registration only | `TABLE_DROP` |

Grant namespace access separately. Enable namespace changes only with the corresponding remote privileges.
Omit data privileges, credential requests and delegation headers. Strip storage credentials, sensitive properties and signed URLs from responses, logs and indexes.

Persist the request ID and intended change before submission. Polaris cannot replay a create by idempotency key.
After timeout or conflict, load the name and compare normalized location and properties. Block ambiguous results for review.
Require exclusive control of registration writes for removal. Serialize by remote name and check the target again before removal.
Never retry an uncertain removal automatically. Removing a registration preserves all repository objects.
If Polaris fails, show that source as unavailable and keep Raw usable.
