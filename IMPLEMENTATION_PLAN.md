# Huron implementation plan

**M17–M21 cover the local Polaris and Icechunk rollout.** Isolated implementation and verification are under way. Live acceptance remains open.
Start with [M17.1](#m171-inventory-the-target-and-verify-recovery). Preserve the existing databases, storage, registrations and grants.
Deliver read-only discovery first. Enable registration and native tool access independently.
Keep `oidc_groups`. [Huron decides access](#amendment-2026-12-21--huron-authorization-for-polaris) and Polaris enforces each decision.

M11–M16 are complete at `2fbff8c4`. Compare the [implementation evidence](#deployment-evidence-2026-12-19) with the [local baseline](#local-rollout-baseline-2026-12-20).
Use [§11](#11-milestones) for task status, the [rollout guide](roadmap/local-polaris-implementation.md) for procedures and [§10](#10-plan-wide-rules) for verification.

## How to execute this plan

1. Read [AGENTS.md](AGENTS.md), the latest applicable amendments in §3 and the task's dependencies.
2. Select one ready task in [§11](#11-milestones). Follow dependencies in order. Use §12 for decisions that affect later tasks.
3. Set its `Status` to `in progress`. Start with a failing behavior check or a reproducible configuration check.
4. Make the smallest complete change. Include migrations, adapters, clients, documentation and tests affected by its contract.
5. Run §10 and the task's verification. Record the revision, environment, results, skips and unresolved limits under the task.
6. After independent review, the verifier sets `Status` to `complete`. Record an unmet requirement as a blocker for that task.

Sections 3–9 take precedence over task descriptions. Record any conflict in the task's execution notes.
A later dated amendment takes precedence over conflicting text.
Record a changed decision as a dated amendment at the end of §3. Keep existing names unless an amendment changes them.
Section 13 defines release readiness. For the full previous specification, use `git show a073409e:IMPLEMENTATION_PLAN.md`.

## 1. Goal

One Huron controller manages the logical hierarchy, descriptive metadata, versioned metadata schemas, grants and audit history.
The `datalake` CLI and the SvelteKit web application use the same FastAPI service.
One organization can own many catalogs. One catalog can contain all supported kinds.

| Deployment | Catalog contents | Data operations |
| --- | --- | --- |
| Filesystem only | File collections, including existing metadata-only records | An authorized owner prepares bound directories. Users manage the files. |
| Polaris only | Icechunk repositories and Iceberg tables | Polaris supplies scoped credentials. Authorized tools access storage directly. |
| Combined | All three kinds in one catalog | Each operation uses its explicit backend. A Polaris outage leaves local metadata and filesystem operations available. |

Keep existing unbound installations usable without a mount or a Polaris connection.
Support PostgreSQL 18 from the first task. Preserve the existing catalog during upgrades.

## 2. Non-goals

- Do not restore POSIX ACL management, recursive permission changes, file inventories, sidecars or CLI push and commit recovery.
- Leave bulk transfers and resumable uploads (including tus) to external tools. Operators and users own file snapshots, backups and recovery.
- Keep conversion, fusion, native data commits, SQL execution and scientific computation in external tools and engines.
- Exclude an internal package rename, new role types, automatic adoption by name and automatic deletion of backend data.
- Keep NFS server availability outside Huron. Defer the four environmental checks in §12 until their stated triggers.

## 3. Decisions

Use the December amendments below. D-1 through D-28 retain their meaning only where later decisions preserve it.
D-29 through D-35 describe the execution scope. Explicit choices that remain open appear in §12.

<details>
<summary>Original decisions D-1 through D-28 and October amendments</summary>

**Model**

- D-1 Hierarchy: Organization → Catalog → Namespace (recursive, any depth within path-length limits) →
  Collection. A namespace may hold child namespaces and, when `collections_allowed` is true, collections.
  A namespace and a collection may not share a name under the same parent.
- D-2 Catalog names are unique across the whole platform. Organization names are unique across the
  platform. Namespace and collection names are unique among their siblings.
- D-3 A collection's identifier is `catalog.ns1.ns2.name`: the catalog name, the dotted namespace path and
  the collection name. A namespace's identifier is `catalog.ns1.ns2`. The organization is not part of the
  identifier; it appears in the on-disk path and in administrative routes.
- D-4 Name segments match `[a-z0-9][a-z0-9_-]{0,62}`, NFC-normalized, lowercase, at most 63 bytes. The
  segments `huron`, `metadata` and anything starting with `.` are reserved. An identifier is at most 255
  bytes.
- D-5 A collection has states `draft`, `active` and `incomplete`. Deletion removes the row; the audit log
  keeps the history. Only `active` and `incomplete` collections have a directory.
- D-6 A collection carries one integer `version`, starting at 1 and incremented by every write to the row
  (metadata, schema override, activation, commit). It is the ETag for `If-Match` and the `base_version`
  a commit must carry.
- D-7 A commit is synchronous: one request with `base_version`, `adds` (relative path, size, sha256) and
  `removes`; the service applies it in one transaction or refuses it whole. A commit whose `base_version`
  is not the current version is refused with 409 `BASE_VERSION_CONFLICT`.
- D-8 No idempotency keys. A CLI that loses the response to a commit re-reads the collection: if the
  version advanced and its files are recorded, the commit succeeded.

**Roles**

- D-9 Five roles, modeled on Polaris: Platform Admin (platform scope), Org Admin (organization scope),
  Catalog Admin, Contributor and Reader (catalog scope). Each role is a fixed set of named privileges
  (section 5.2); authorization checks privileges, never role names, so finer scopes and custom roles can
  come later. (Extended 2026-10-31: the three catalog roles may also be granted at organization scope,
  where every catalog of the organization inherits them; see the amendment at the end of this section.)
- D-10 Roles are granted to LDAP groups, never to individual users. The Huron token carries the user's
  groups; each request maps groups to roles through the current grants table. The platform admin group
  comes from configuration and is seeded as a grant at startup. (Extended 2026-10-31: declared
  organizations and their org admin groups are reconciled at startup too; see the amendment at the end
  of this section.)
- D-11 A contributor may delete a collection they created (`created_by` matches the actor); a catalog
  administrator may delete any collection. This mirrors the sticky bit on namespace directories, where
  only the directory's owner can remove it.
- D-12 Huron is the auth broker: the CLI logs in to the institutional OIDC provider, exchanges that token
  at the service for a Huron-signed ES256 JWT, and uses the Huron token everywhere. The service fetches
  the user's LDAP groups from the group directory at exchange time and puts them in the token. The service
  publishes OIDC discovery and JWKS documents so another system (Polaris, later) can trust Huron tokens.

**Metadata and schemas**

- D-13 A schema registry holds versioned JSON Schema documents, scoped to the platform (the seeded
  `huron-base`) or to an organization. A document may `extend` another registry entry. Composition
  inherits the parent's properties and required fields; the child may add properties, add required
  fields and redefine a property's constraints, but may not drop a required field or change a required
  property's type.
- D-14 Each catalog is assigned exactly one registry entry (a specific version). Publishing a new version
  never changes a catalog; assignment is an explicit catalog-admin action.
- D-15 A collection may carry a schema override: an inline document composed on top of the catalog's
  assigned schema under the same rules as D-13. The schema a collection's metadata is validated against
  is always resolve(catalog assignment, collection override).
- D-16 When a catalog's assignment changes, every active or incomplete collection in it is re-validated:
  failures become `incomplete`, passes become `active`, each change bumping `version` and writing an audit
  entry. A collection's own metadata and override change in one request and must validate together.
- D-17 Metadata is stored in PostgreSQL as JSONB and is the source of truth. The CLI writes a
  `metadata.json` sidecar into the collection directory after activation and after every metadata
  publish, so the information survives apart from the service. `huron adm check` reports a stale sidecar.

**Storage and enforcement**

- D-18 Plain NFS. The share is mounted at a configurable prefix (default `/projects/huron`) on designated
  machines. The service on OpenShift mounts nothing; only the CLI touches the filesystem.
- D-19 Directories are created by the CLI as the user running it, after the service has authorized and
  recorded the change. The root directory is prepared once by the storage administrator with the script
  in `scripts/init-root.sh`. (Amended 2026-10-31: the storage administrator prepares each declared or
  rooted organization's directory with `huron adm provision-orgs`; see the amendment at the end of
  this section.)
- D-20 Every directory the CLI creates has setgid set and carries POSIX ACLs derived from the catalog's
  effective role groups (section 6.2). Structural directories (organization, catalog, namespace) are
  writable only by their administrators. A namespace with `collections_allowed` additionally gives the
  contributor groups write access and has the sticky bit set. Collection directories give contributors
  write access and carry default ACLs so new files are group-writable.
- D-21 Platform admin groups receive an inherited `rwx` default ACL at every level, so administrators can
  remove clutter without elevated privileges. Organization admin groups receive the same within their
  organization.
- D-22 Enforcement is contain-and-detect. Accepted: a scientist can write into their own collection
  directory without the CLI; the service trusts reported hashes; only a directory's owner can change its
  ACLs, so a changed group mapping is re-applied by owners running `huron adm apply-acl`, and the rest is
  reported by `huron adm check`. The upgrade path, if ever needed, is HTTP ingest to a service that mounts the
  share, behind the same `Storage` interface the CLI uses now.
- D-23 The push write path: copy each file to `<rel_path>.huron-part` in the collection directory while
  hashing, `fsync`, rename into place, then commit. Removals are committed first and unlinked after. A
  retried push skips files already present with the recorded size and hash.

**Code**

- D-24 Layout: `src/huron/{pkg,schema,core,applications}` as in section 4.2. No directory under `src/`
  or `tests/` contains an underscore (`__init__.py` is a file, not a directory). No `_impl` or other
  "private" directories: visibility is expressed by names inside modules and by `__init__.py` exports.
- D-25 In every module, public classes and functions come first, private (underscore-prefixed) classes
  and functions after them. A test enforces both this and D-24.
- D-26 Runtime database access is asyncpg with hand-written SQL. Table definitions are SQLAlchemy Core
  objects used by Alembic migrations and by the schema-map check; no ORM sessions at runtime.
- D-27 Every store has an in-memory fake and a PostgreSQL adapter that pass the same contract test suite.
  Unit tests use the fakes; contract and integration tests use PostgreSQL in a container.

### Amendment (2026-10-31): the web client and the development stack

- **Section 2's "web UI" non-goal is narrowed.** A read-only web client of the API is in scope:
  `web/`, a SvelteKit server that signs people in with the company OIDC provider, exchanges the ID
  token at `POST /api/v1/auth/exchange` for a Huron token that only the server holds, and lets
  people switch between the organizations they can see, browse catalogs, namespaces and
  collections, and search a catalog or an organization. It writes nothing: changes stay with the
  CLI, the only part that touches the share (D-18, D-19), and the pages show the `huron` command
  where the signed-in user could act. A web UI that writes, and every other item of that bullet,
  stays out of scope. The design is [docs/web-design.md](docs/web-design.md). Section 2's text is
  unchanged.
- **Company JWKS.** `CompanyTokenVerifier` (`src/huron/core/security/broker/company.py`) keeps only
  usable signing keys: besides entries without a `kid`, as before, it now skips entries whose `use`
  is something other than `sig` (an entry without `use` stays) and entries PyJWT cannot load.
  Keycloak publishes an `RSA-OAEP` encryption key next to its `RS256` signing key, and loading that
  key failed every exchange with a 500. `tests/unit/security/test_exchange.py` covers it.
- **The whole application in Docker.** `docker-compose.app.yml` (`make app`, compose project
  `huron-app`) runs PostgreSQL, the migrations, the API, the group directory, Keycloak 26.0, the web
  and a one-shot seed of the web's e2e fixture. The containers share one network namespace and
  publish their ports on 127.0.0.1 only, and Keycloak runs with `KC_HOSTNAME`, so the issuer is
  `http://127.0.0.1:8081/realms/company` in the containers and on the host alike. It replaces the
  `app` profile of `docker-compose.yml` (M5.5), whose containers could not reach the issuer the
  tokens carry; `scripts/e2e.sh` (M10.3) runs on it as its own project, `huron-e2e`. `make up`
  still starts PostgreSQL and Keycloak alone, for `make api` on the host.
- **`dev.env`'s issuer.** `HURON_COMPANY_ISSUER` is `http://127.0.0.1:8081/realms/company`, the
  issuer Keycloak writes into its tokens. It was `http://keycloak:8081/realms/company`, which the
  host cannot resolve and no token carries, so `make api` refused every login.
- **The development realm.** `scripts/keycloak/company-realm.json` gains `huron-web`, the web's
  confidential client (code flow only, PKCE S256, exact callback and post-logout URIs on ports
  3000, 5173 and 4173, and an audience mapper that adds `huron-cli` to its ID tokens only), and
  the accounts `admin` (platform admin) and `user` (contributor and reader);
  `tests/unit/test_dev_realm.py` checks them. `huron-cli` loses its `pkce.code.challenge.method`
  attribute: with it, Keycloak 26 demands PKCE at the device endpoint too, and the CLI's device
  flow sends none, so `huron login --device` failed. The loopback flow still sends S256.
- **CLI follow-up.** `Oidc.device_flow` (`src/huron/applications/cli/login.py`) should send PKCE
  S256: a `code_challenge` with the device authorization request and the `code_verifier` with the
  device token request. `huron-cli` can then require PKCE again.
- **Compose follow-up.** `docker-compose.yml` (`make up`) publishes PostgreSQL (5432) and Keycloak
  (8081) on every network interface, with their development credentials; it should bind both to
  127.0.0.1, as `docker-compose.app.yml` does. `scripts/devgroups.py`, which the host stack runs
  beside them, listens on 0.0.0.0 too; on the host it could bind 127.0.0.1, while in `make app` it
  must stay reachable through the published port. Until then `web/README.md` and `README.md` say to
  run the host stack on a trusted machine and network.

### Amendment (2026-10-31): declared organizations, per-organization roots and the configuration file

Decided with the user on 2026-10-31; the record is
[docs/adr/0007-declared-organizations.md](docs/adr/0007-declared-organizations.md). Each organization
has a root, on its own export or a shared one, such as `helio` at `/data1/huron/helio` and `geo` at
`/data1/huron/geo`, and the organizations, their administrators and their roots are declared in the
service configuration. Sections 4, 5.2, 5.6, 6.1, 6.2, 6.4, 7, 8, 9 and 11 carry the consequences; the
text of D-1 to D-27 is unchanged apart from the pointers on D-9, D-10 and D-19.

- **The configuration file.** `HURON_CONFIG_FILE` names a YAML file whose top-level keys are the
  field names of `Settings` (`src/huron/applications/api/settings.py`) plus `organizations`.
  Precedence: `HURON_*` environment variables, then the file, then the defaults. Unknown top-level
  keys and two entries with the same organization name fail startup, so a typo such as
  `organisations:` cannot silently mean unmanaged mode. Secrets (`database_url`) are documented as
  environment only; the file accepts them but the deployments never put them there. `HURON_ORGANIZATIONS`,
  a JSON list, replaces the file's list, for tests and emergencies. The file is read with
  pydantic-settings' YAML source in a strict subclass (`pyyaml` and `pydantic-settings` are already
  dependencies).
- **Organization entries.** `name` (the segment rules of D-4, `huron.schema.naming`), `display_name`
  (default `""`), `description` (`""`), `groups` (the LDAP groups of the organization-wide roles,
  below), `root` (optional;
  an absolute, normalized path without `..`) and `export` (`""`; an informational NFS source such as
  `nfs1:/export/data1`, shown in mount hints). The organization's directory is always
  `<root>/<name>`; no other path can be configured. Below it the layout is unchanged,
  `<org dir>/<catalog>/<namespace…>/<collection>`, so the relative paths the API returns
  (`helio/sun/…`) are unchanged too: the absolute path is the root of the organization named by the
  first segment, `/`, and the relative path. An organization without `root` stays at
  `<mount_prefix>/<name>`, the CLI's configured prefix.
- **Managed and unmanaged mode.** An `organizations` key that is present, even as `[]`, is managed
  mode. Without it the service is unmanaged and behaves as before: `POST /organizations` and
  `huron create org` work, and every organization lives under the mount prefix.
- **D-10 extended.** Declared organizations are reconciled at startup, as the platform admin group is
  seeded. `bootstrap()` (`src/huron/core/lake/bootstrap.py`) takes them through `LakeSettings` and
  reconciles in its transaction under a new advisory lock port, `tx.lock_bootstrap()`
  (`pg_advisory_xact_lock` on PostgreSQL, an `asyncio` lock or no-op in the memory fake), so two
  replicas starting together do not race; the lock guards the existing `huron-base` and signing-key
  seeds too. A missing organization is created (`created_by` `huron-bootstrap`, audit
  `organization.create`). A different `display_name` or `description` is updated through the new
  `OrganizationStore.update` port (`version` + 1, new audit action `organization.update`). The
  organization-scope grant set of each of the four roles of `groups` (`org_admin`, `catalog_admin`,
  `contributor`, `reader`) is replaced to equal the declared groups exactly, with the
  `organization.grant` and `organization.revoke` entries any grant change writes. An organization in the database that the
  configuration does not declare is logged as a warning with its `catalog_count`, stays usable through
  the API and is never deleted; its directory does not follow it, since its root came from the
  configuration (D-28). A run that finds nothing to change writes nothing, not even an audit entry. Only
  invalid configuration fails startup.
- **D-28 (new) Managed organizations.** In managed mode the configuration decides which
  organizations exist and who administers them. `POST /organizations` answers 409
  `ORGANIZATIONS_MANAGED`. `DELETE /organizations/{org}` of a declared organization and
  `PUT /organizations/{org}/grants/{role}` on one, for any of the four organization-scope roles,
  answer 409 `ORGANIZATION_DECLARED`. An
  undeclared organization (one removed from the configuration) may still be deleted once it is empty.
  The name is the key: a rename is the removal of one entry and the addition of another, and the old
  organization stays, undeclared, until it is emptied and deleted. Per-catalog grants inside a
  declared organization stay API-managed. An undeclared organization has no root (roots are configuration, not
  rows), so the CLI looks for its directory under the mount prefix only: removing a rooted
  organization strands its directory until it is declared again with the same root, which restores
  it, so an organization is emptied while declared and removed afterwards. The CLI learns managed
  mode from `organizations_managed` of `GET /healthz`; `adm verify-mounts` reports an undeclared
  organization as `undeclared` without failing, `adm check` as the warning `org_undeclared` when the
  mount prefix is not a marked share, and `delete org` skips its directory then, with a hint.
- **Organization-wide role groups (decided with the user on 2026-10-31).** Each entry's `groups`
  maps `org_admin`, `catalog_admin`, `contributor` and `reader` to LDAP groups, declared once for
  the organization; every key is optional (default `[]`), the groups are de-duplicated and sorted,
  and any other key fails startup. `admin_groups` is removed without an alias (pre-release): a
  configuration that still uses it fails startup with a message naming `groups.org_admin`. The
  three catalog roles may be granted at organization scope (section 5.2), and every catalog of the
  organization, existing and future, inherits them through the authorizer's enclosing-scope rule;
  per-catalog grants are unchanged and add to the inherited groups, never remove one. In unmanaged
  mode the organization-scope sets are API-managed: `org_admin` needs `ORGANIZATION_GRANT`
  (Platform Admin), and `catalog_admin`, `contributor` and `reader` need `CATALOG_GRANT_ADMIN` at the
  organization (Org Admin or Platform Admin): an organization-scope Catalog Admin, although it holds
  `CATALOG_GRANT_MEMBER` in every catalog of the organization and so edits each catalog's member
  grants, does not grant organization-wide members. A catalog's effective groups (section 6.2) merge the organization-scope catalog-role
  groups in, so its ACL plans name them; `GET /catalogs/{catalog}/grants/sources` reports each
  group's source. Migration `0002_organization_catalog_roles` widens `ck_grants_role_scope`
  (section 7). The record is ADR 0007, section "Organization-wide role groups".
- **D-18 restated.** The service still mounts nothing. `root`, `export` and the `path` derived from
  them are configuration the API reports, never paths it opens.
- **D-19 amended.** The storage administrator prepares each organization directory, not
  `huron create org`: `huron adm provision-orgs` requires the root to exist (it never creates a root),
  creates `<root>/<org>`, applies the organization ACL plan of section 6.2 and writes the
  per-organization marker of section 6.1; `--emit-script` prints the same steps as a shell script for
  roots that only `root` can write. Catalog, namespace and collection directories are created by the
  CLI as the user, as before. `scripts/init-root.sh` stays, for the mount prefix of organizations
  that are neither declared nor rooted.
- **Deployment.** The kustomize base `deploy/openshift` (M10.1) gains a `configMapGenerator` for
  `huron.yaml` with `HURON_CONFIG_FILE` and its volume, and a Helm chart, `deploy/helm/huron`, is
  added (M10.6). Both are supported. The API pod mounts no share in either.
- **Development.** `huron.dev.yaml` at the repository root declares `helio` (display name
  `Heliophysics Division`, root `/data1/huron`, `groups` `org_admin` `helio-org-admins`,
  `catalog_admin` `helio-catalog-admins`, `contributor` `helio-contributors`, `reader`
  `helio-readers`), `geo` (`Earth Science`, `/data1/huron`, `org_admin` `geo-org-admins`, `reader`
  `geo-readers`) and `noaa` (`NOAA`, `/data1/huron`, `org_admin` `noaa-org-admins`, `reader`
  `noaa-readers`), the names and groups of the web's demo fixture and `scripts/dev-groups.yaml`.
  The seed's per-catalog grants from the fixture stay; they overlap the inherited groups and add to
  them. `make app` mounts it read-only into the API as
  `/etc/huron/huron.yaml` and recreates the API when the file changes; `make api` reads it through
  `HURON_CONFIG_FILE` in `dev.env`. Editing that one file and re-running `make app` (or restarting
  `make api`) applies a new configuration. In managed mode the seed (`docker/seed/run.mjs`) creates
  no organization and no `org_admin` grant; it loads the catalogs, namespaces and collections of the
  declared organizations and skips the fixture's undeclared ones (`astro`, `planetary`).

</details>

### Amendment (2026-12-06): manage raw collection metadata

[Epic #28](https://github.com/karthedew/huron/issues/28) tracks the transition from the NFS implementation on `main`.
It is part of the [Huron Roadmap](https://github.com/karthedew/huron/issues/35).
The decisions below describe the target. They take precedence over older storage and group-only requirements in sections 3–9.

- **Hierarchy and lifecycle (D-1 to D-8).** Keep organizations, catalogs, nested namespaces, and collections.
  Activation validates metadata. It requires no directory or files. Keep optimistic concurrency for metadata writes.
- **Storage (D-17 to D-23).** Retire file inventories, commits, transfers, sidecars, mount checks, provisioning, and POSIX ACL management.
  Keep metadata in PostgreSQL. Storage operators control access to raw bytes separately.
  Upgrades must preserve catalog records, role mappings, schema versions, and audit history.
  They must leave existing raw bytes and filesystem permissions intact.
- **Authorization (D-9 to D-12).** Keep the five fixed Huron roles and OIDC login.
  Each organization has its own role assignments. Catalogs inherit their organization's assignments.
  Accept an LDAP group or a signed-in user as a grantee. Identify a user by the verified OIDC issuer and subject.
  Apply the same scope and delegation checks to both. Login alone grants no role.
- **Schema registry (D-13 to D-16).** Keep the catalog's pinned registry version as the default.
  Allow an explicit registry version on a collection. Preserve existing inline overrides and organization boundaries.
  A new version in the registry does not change existing assignments.
- **Polaris.** Evaluate discovery from Polaris against the companion repository's Generic Table API and Icechunk extension.
  The integration method remains open. Huron does not require Polaris to operate its catalog.

### Amendment (2026-12-12): management clients

The [editing workflow](docs/proposals/huron-platform/editing.md) extends sections 3–9.
The web and CLI may change catalog records through the same API. The API checks privileges and records changes.
Use the original revision for edits. Preserve conflicting drafts until the author reviews the latest record.
Catalog Admins and higher may change a catalog display name or description. Keep its identity and storage location fixed.
Use a strong tag for catalog details and the existing version tag for collections.
These rules supersede the read-only web restriction and the old CLI-only write path.

The [role and sign-in rules](docs/proposals/huron-platform/README.md#access) apply when operators
select `oidc_groups` or `internal`. Keep `directory` as the compatibility default for existing installations.
Explicit modes use the five fixed scopes. Keep inactive grants in storage without widening them.
A client can create records, set namespace policy and activate drafts through the existing operations.
Use the original organization or namespace tag on edits. Use the previous group list for group replacements.
Schema publication creates a new version. Preview and assignment are separate requests.
These rules supersede conflicting client and role rules in sections 3–9.
The [organization search](docs/concepts/search.md) adds a ranked API across object types.
Keep the existing per-catalog endpoint and CLI syntax. Filter by visibility before ranking or suggesting words.
Group latest schema versions before pagination. Show direct assignments separately from inheritance.
Publication and validation share authorization and composition rules. Only publication writes a version.
Require the catalog and parent namespace to match in PostgreSQL. Migration `0004_catalog_membership` validates existing references.
Stop the upgrade on any mismatch. Never infer a replacement parent.

### Amendment (2026-12-12): deployment capabilities

An authenticated `GET /api/v1/capabilities` identifies available modules, supported assignment sources,
organization management and file support. It exposes no secrets or service addresses.
The CLI and Account page distinguish enabled features from the roles of the current user.

### Amendment (2026-12-12): opt-in Raw exports

The [Raw storage workflow](docs/proposals/huron-platform/raw.md) applies to an explicitly bound, empty organization.
Keep all prior organizations and data untouched. The operator configures `raw_profiles` and a platform admin selects one by name.
Use a durable directory request keyed by each immutable resource ID and commit it with the new resource.
One fenced owner holds an exclusive file lock on the volume. A restarted worker rechecks the same operation and inode receipt.
Require verified ancestors, a ready directory before activation and separate credentials for a read-only service.
Keep deletion blocked for all reserved resources until a verified retirement workflow is available.
The application manages metadata as before on unbound records. No CLI creates a directory on behalf of the owner.

### Amendment (2026-12-12): independent organization schemas

The [publication workflow](docs/proposals/organization-schema-migration.md#proposed-publication-workflow-after-the-pilot)
updates D-13 through D-16 and sections 5.5, 8 and 9. Keep publication permissions and historical reads.
The latest version of a series determines its next number. Only an explicit parent contributes inherited rules.
Use the same checks for the web, CLI and API. Keep catalog assignment separate from publication.

### Amendment (2026-12-12) — Search and OpenShift scaling

Keep PostgreSQL authoritative for metadata, permissions and audit history.
Use PostgreSQL full-text search and pg_trgm for lexical search. Use pgvector for optional semantic search.
Choose Valkey for shared caching and web sessions. Isolate sessions from cache eviction.
Defer Apache Solr, Neon and Microsoft Garnet.

The [search design](docs/proposals/huron-platform/search.md#engine-choice) explains the engine choice.
See the [index and worker guide](docs/proposals/indexed-search.md) and the [scaling report](docs/proposals/scaling.md).
Verify [OpenShift capacity](docs/proposals/performance-tests.md#openshift-validation) at 100 active users, then at 500.
These are acceptance goals. The local trials do not establish either capacity.

### Amendment (2026-12-13) — CLI name

Install the CLI as `datalake`. Use this name for help, examples, error messages and commands in the web app.
The command replaces `huron` in earlier sections and milestones. Keep existing verbs, options and reference page URLs.
Keep the Python package name, OIDC client IDs, environment variables and configuration and state paths unchanged.

### Amendment (2026-12-18) — PostgreSQL 18

Use PostgreSQL 18 for development, deployment, database tests and design experiments.
This replaces the PostgreSQL 16 target in sections 7 and 10 and the container examples in M0.3 and M4.1.
The development stacks and fresh deployment examples use PostgreSQL 18.
Keep the `huron` schema. Test lexical search with `pg_trgm` and test semantic search separately with `pgvector` when enabled.

For the [official PostgreSQL 18 image](https://github.com/docker-library/docs/blob/master/postgres/README.md#pgdata), mount the volume at `/var/lib/postgresql`.
Use a fresh volume for a new cluster. Preserve the old cluster during a [major version upgrade](https://www.postgresql.org/docs/18/upgrading.html).
Rehearse the upgrade and recovery with a copy of the data before changing a deployment.

### Amendment (2026-12-18) — Mixed catalogs and execution from develop

This amendment governs §§4–9 and replaces the earlier single-share architecture and execution order.
The [December metadata amendment](#amendment-2026-12-06-manage-raw-collection-metadata) and the later opt-in export rules still apply.

- **D-29. One logical hierarchy.** The controller manages organizations, catalogs, namespace policy and registrations.
  Use independent filesystem and Polaris capabilities. Polaris supports both Icechunk and Iceberg.
  Keep existing identifiers and lifecycle rules for collections. “File Collections” remains proposed display text.
- **D-30. Separate authorities.** Huron authorizes catalog operations and mediated reads.
  The filesystem checks direct access. Polaris authorizes vending and the storage system checks issued credentials.
  A metadata grant alone cannot authorize data access. Engines own computation and data writes.
  The [local authorization amendment](#amendment-2026-12-21--huron-authorization-for-polaris) replaces the Polaris authorization rules for M17–M21.
- **D-31. Order writes and revocation.** Bind each mutation to its original resource ID.
  Order the final privilege check and local mutation against every grant change that can invalidate the decision.
  When revocation wins, reject the waiting write without a mutation or success audit.
  When the authorized write wins, commit it before revocation. Preserve revision and group preconditions.
  For remote changes, order the dispatch decision with revocation as specified in §6.2.
- **D-32. Explicit bindings.** Record local identity, backend identity, binding revision and observed state separately.
  Require trusted evidence before accepting a replacement or retrying an uncertain operation.
  Recheck current visibility, identity and revision after external I/O. Never hold a database transaction across that I/O.
- **D-33. Directory recovery only.** The filesystem owner manages the hierarchy through the collection root.
  Contributors control additions, replacements and removals below it. Recover durable directory requests without replaying user file operations.
  A metadata revision says nothing about the current bytes.
- **D-34. Discovery.** PostgreSQL owns metadata, permissions and audit. Keep the existing PostgreSQL search path.
  Plan for Ossie interchange and a rebuildable Solr index. Defer live integration until the checks in §12.
  Keep ontology definitions, descriptive schema versions, native data schemas and index mappings distinct.
- **D-35. Execution boundary.** M11–M16 are the active milestones. The original M0–M10 statuses and §14 describe earlier work.
  The four deferred checks in §12 do not block implementation. Each applies only to the deployment or integration it covers.

### Amendment (2026-12-18) — Separate PostgreSQL 18 installations

Use `postgres18-data` for the host stack and `postgres18-demo` for the Docker application.
Keep the previous `postgres-data` volume outside the Compose model.
Require an explicit fresh installation if only the old volume exists. Preserve the original for a rehearsed upgrade.
Name the new Argo CD Application and CloudNativePG cluster `huron-postgres18` and its owner Secret `huron-postgres18-owner`.
These names keep the fresh deployment separate from an existing `huron-postgres` cluster. Keep the Huron database and schema names.

### Amendment (2026-12-18) — Authorization revisions

Use one durable `authorization_revision` for the configured platform administrators, identity policy and declared organizations.
Use integers from 1 to 9007199254740991 so deployment tools preserve each revision exactly. The default is 1.
Under the bootstrap and platform locks, accept only a newer revision or an identical replay of the active settings.
Apply a new revision, its grants and its audit entries in one transaction. A replay writes nothing.
Keep independent grants and reconcile only the active organization roles under D-28.
Read the current administrator and check the identity policy with each grant lookup, including on older running replicas.
For a rollback, deploy the earlier settings with a higher revision.
Follow the [upgrade and rotation steps](docs/operator.md#authorization-revisions) before replacing an existing administrator.

### Amendment (2026-12-19) — Select directory work at creation

Keep Raw metadata available in every deployment. The optional `filesystem_enabled` switch preserves existing profiles when omitted.
Explicit disablement suspends filesystem work and keeps reservations. The separate `polaris_enabled` switch defaults to false.
For catalog and namespace creation, `backend` defaults to `inherit`. The `filesystem` option requires a verified parent.
The `polaris` option skips directory work even under a bound parent. It creates only a local record.
These options leave native claims to M13.2. They do not assign one backend to an entire catalog.
Check current profile identity at reservation and activation. Keep access checks independent of the switches.

### Amendment (2026-12-19) — Explicit Polaris claims

A catalog can claim one native catalog. Each namespace can claim one direct child of its linked parent.
Match the deployment, realm, catalog and ordered namespace components exactly. Preserve dots within a component.
Reserve both the target and its stable identity within a deployment and realm. Require catalog update authority.
Record the expected identity as text. An administrator's assertion starts unverified and grants no remote access.
The replacement trials in §12 ruled out names, paths and locations as proof of continuity.
Require independent proof of the same registration before any remote use. Block use if the service cannot supply that proof.

Use the binding tag for every change. Include the local IDs, revision and immediate parent revision.
Unlink children first. Retain the new revision after unlinking and require a separate request to relink.
Disabling Polaris preserves claims and allows inspection. No local request deletes a native object.

### Amendment (2026-12-19) — Local descriptive records

Use immutable registry versions for descriptions. Keep engine schemas and storage credentials outside these records.
Publish each local field mapping against one exact schema ID. Give each mapping its own ID and version.
Two successive registry documents retained different field names in the resolution trial. Map each name to the same concept explicitly.
For a file collection, capture settled metadata with its collection ID and version.
For Icechunk and Iceberg, validate local descriptions against an explicit profile in the catalog's permitted schema scope.
Record an opaque reference and the exact namespace binding revision. Keep processing level independent of format.
These records assert provenance. They cannot establish native identity or grant access.

Require catalog update authority to describe an asset or assert a relationship. Check both catalogs for each assertion.
Keep the original file description visible after metadata edits while the same settled collection remains visible.
An analytical description requires its original namespace binding revision. Relinking hides the earlier description.
The trial showed that access to one catalog in an organization left its sibling hidden.
Check each endpoint independently. Hide the assertion, author and evidence if either endpoint is hidden.
Do not expose remote names or counts until the service proves matching list and detail access.

### Amendment (2026-12-19) — Isolated companion services

Use one Polaris realm called `HURON` in the optional test deployment. Keep it separate from organization authorization.
Use one PostgreSQL 18 database with a schema owner and a runtime role for each service.
Install `pg_trgm` in the Huron schema under its owner. Limit database creation rights to the installation window.
The disposable trial preserved both services through restart and restoration into a new database on the same cluster.
Keep the existing filesystem stacks independent. Use the [companion deployment](deploy/polaris/README.md) only on a test host.

### Amendment (2026-12-19) — Approved native metadata readers

Select one dedicated principal per catalog. Use a separate detail role for each nested namespace. Pin the local IDs, ordered native path and registration identities independently.
Grant reads on individual objects. Never restore an old role on a replacement. Require the original table UUID for Iceberg too.
The companion listed siblings without detail access. Both formats lost their individual detail grants on replacement.
Inherited detail grants still permitted access to replacements. Do not use them.
In the same-name namespace trial the parent role still returned 200. The isolated child role returned 403.
Use a new reviewed role and configuration after a replacement. Keep unsupported grant arrangements disabled.

Intersect approved names with live listings and successful detail reads before forming a page.
Use a bounded scan and single-use handles on the serving process. Discard the answer if local visibility or any relevant binding changes.
See [native metadata](deploy/polaris/README.md#native-metadata) for the limits and the approval procedure.

### Amendment (2026-12-19) — Restricted hierarchy requests

Accept namespace creation and Icechunk registration directly under an explicitly linked namespace.
Require current catalog update authority and the binding tag. Allow cancellation only before dispatch.
Require a separate operator approval for each exact parent ID, binding fingerprint, kind, child name and any storage location.
Use a private provisioner scoped to that parent. The live trial denied vending, refresh, deletion and changes to properties.

Use only an exclusive subtree where other clients cannot create, change, replace or delete registrations.
Keep adoption separate through explicit binding and independent reader approval.
Leave Iceberg creation, Icechunk initialization and data access to tools. Unlinking never deletes remote data.
Create with a random receipt. Check the receipt and exact target through the published interface.
In the failure trial the service reported a vending error after registration. Reconcile the original request without repeating creation.
A retry permits inspection only. Block ambiguous results and keep the parent reserved until resolution.

### Amendment (2026-12-19) — Direct tool identities

This records the M15.1 broker design. For the local rollout, use [Huron authorization for Polaris](#amendment-2026-12-21--huron-authorization-for-polaris).

Use a separate trusted tool broker for an explicitly approved account and native registration.
Verify the issuer and subject for a person or workload. Require current direct Huron privileges at each issue and renewal.
Use Reader privileges for reads and Contributor privileges for writes. Ignore group grants on this path.
Pin the link and parent revisions, the storage prefix and the Iceberg UUID.
Require a dedicated principal with exact object grants. Never transfer the role or its grants to a replacement.
For Icechunk this independent grant is the proof of continuity. Keep issuance disabled without that guarantee.
Keep the principal and OAuth token private. Only an approved storage lease goes to the caller.

Use a 15-second revocation bound for the disposable provider profile, including propagation and storage expiry.
Limit the advertised lifetime to 12 seconds. Recheck the Huron grant after the remote call.
Do not enable another provider without operator approval and evidence for its complete revocation interval.
See the [tool procedure](deploy/polaris/README.md#direct-tool-access).

### Amendment (2026-12-19) — Hierarchy labels

Keep “Collections” for the existing records. Use “Assets” for the local descriptions of all three kinds.
Show native tables and repositories separately from their local descriptions. Keep the existing identifiers and links.

### Amendment (2026-12-21) — Local Polaris rollout

M17–M21 extend D-35 with deployment work for the existing local Datalake, Polaris and RustFS services.
M11–M16 retain their completed implementation status. Their isolated trials do not establish readiness for this installation.
M18 delivers read-only discovery. M19 adds registration. M20 adds authenticated tool access and native data operations.
M21 checks recovery at each enabled stage. A completed stage does not imply that later capabilities are ready.

Keep the existing databases, registrations and storage. Record the actual Polaris realm instead of assuming the companion's `HURON` realm.
Keep the Keycloak `company` realm separate from the Polaris realm. Keycloak `master` accounts administer the identity provider.
Keep the existing binding, reader and provisioning safeguards. Apply the authorization amendment below to native tool access.

Run destructive and replacement checks only against disposable resources. Use isolated services for outage and restore trials first.
Then apply the reviewed configuration to the named target. This permits the planned target changes under §10.
Keep credentials and backups private. Record only configuration references, resource identities and sanitized results in the repository.

### Amendment (2026-12-21) — Huron authorization for Polaris

For M17–M21 this amendment supersedes the Polaris rules in D-30 and the direct-account broker requirement from 19 December.
Keep the existing `oidc_groups` configuration. Keycloak authenticates users and supplies LDAP group names in the signed OIDC claim.
Huron maps those groups to current scoped roles. Polaris asks Huron for authorization and enforces the answer.
Polaris supplies short storage leases to authorized tools. RustFS enforces each lease. Engines read and write data directly.

**One role assignment covers metadata and data.** Keep discovery, reading, writing and administration distinct operations.
Use the [five existing roles](src/huron/core/security/rbac/roles.py). A user needs no additional data grant or personal Polaris role.

| Effective role | Scope | Access to enabled native resources |
| --- | --- | --- |
| Reader | Organization | Discover metadata and read data |
| Contributor | Organization | Reader access, data writes and supported native commits |
| Catalog Admin | One catalog | Contributor access and existing catalog management operations |
| Org Admin | Organization | Catalog Admin access across the organization |
| Platform Admin | Deployment | Administration and data access across the deployment |

Organization roles cover current and future catalogs. Without an applicable role, hide protected resources and deny data access.
Enabling a format makes its approved data available to existing groups within scope. Review that impact before activation.
Keep other deployments' assignment modes intact. This decision leaves filesystem permissions unchanged.

**Separate deployment controls.** Keep discovery available while provisioning and tool access are off.
Require both `polaris_enabled` and `polaris_provisioning_enabled` for provisioning. The new setting defaults to false.
Require current Huron authority and unexpired group evidence at dispatch. Keep committed requests recoverable by inspection.
Qualify native tool access separately for each format. No role permits access to a disabled format or an unapproved registration.
Keep the metadata principal and provisioner restricted to their own operations. Neither can obtain storage leases.

**Current authorization.** Check caller evidence, current grants, binding revisions and the exact native identity for each decision.
Polaris must deny access when Huron cannot decide. Never substitute a cached permission, service identity or broader native grant.
Preserve the 12-second lease ceiling. Require storage denial within 15 seconds of committed removal of the last applicable Huron grant.
Measure LDAP membership changes separately. Group evidence expires at the earlier of company token expiry and 15 minutes after its issue.
A shorter Huron token lifetime also applies. A new exchange of the same company token cannot extend the group deadline.

## 4. Architecture

### 4.1 Components

The web server and CLI call the API. The API coordinates domain operations and checks authorization.
PostgreSQL holds the durable state. Valkey can hold sessions and cached answers under the existing deployment rules.
The API and web server need no NFS mount. The owner worker and read service use separate identities.
The Polaris adapter calls published interfaces. Never query another service's schema to serve a request.
For native tools, a Polaris authorizer calls a private Huron decision endpoint.
The endpoint uses local bindings, registration evidence and current grants. It never calls Polaris during the decision.

### 4.2 Package tree

| Location | Responsibility |
| --- | --- |
| `src/huron/pkg`, `src/huron/schema` | Generic utilities, metadata documents, validation and naming |
| `src/huron/core/security` | Broker, fixed roles, privileges, grant resolution |
| `src/huron/core/lake` | Domain operations, caller-owned ports, storage requests and audit |
| `src/huron/core/metastore`, `migrations` | Memory and PostgreSQL stores, transactions and schema evolution |
| `src/huron/applications` | FastAPI, Typer, storage processes and composition of external clients |
| `web`, `deploy`, `docs` | Management client, deployment inputs, generated contracts and operator guidance |

### 4.3 Dependency graph

Keep the import contracts in [pyproject.toml](pyproject.toml) and the dependency rules in [AGENTS.md](AGENTS.md).
Domain operations depend on protocols. Inject external adapters at the application boundary.
Keep native credentials, provider SDKs and transport payloads out of domain models.
Use in-memory fakes and shared store contracts for persistence. Exercise actual database constraints on PostgreSQL 18.

### 4.4 Code conventions

Keep D-24 through D-27 and the [repository conventions](AGENTS.md#code-conventions).
Use Python 3.12 or later. Annotate public functions and pass strict mypy and `ty check`.
Export public names in `__all__`. Import through the package where the dependency rules permit it.
Use asynchronous service operations and a synchronous CLI. Use frozen dataclasses and explicit constructor dependencies.
Represent domain failures with registered `HuronError` codes. Keep error details safe for the receiving client.
Document public behavior and errors. Keep public definitions first. Use stable `area.event` names in `structlog` and omit secrets.

## 5. Domain model

### 5.1 Hierarchy, identifiers and naming

Keep D-1 through D-4 for existing names, parent policy and dotted paths. Use the [naming rules](src/huron/schema/naming.py).
The organization owns the catalog. A namespace can have children even if it disallows direct collections.
Reserve sibling names across namespaces and collections, including drafts. Preserve composite catalog membership constraints.
A display name change never changes identity or storage location.

Give every managed asset a stable local ID. Associate its kind, logical parent and backend reference explicitly.
Keep Polaris namespace components as ordered strings. Never split a native name on dots to infer a local hierarchy.
Keep original, calibrated and derived processing levels independent of file, repository or table format.

### 5.2 Roles, privileges and grants

Keep the five roles and the [scope and delegation rules](docs/proposals/huron-platform/README.md#access).
Use the verified issuer and subject for account identity. Login alone grants no role.
Preserve `directory` compatibility, verified group claims in `oidc_groups` and direct accounts in `internal`.
Keep inactive grants stored and exclude them from authority. Distinguish captured group membership from current catalog grants.
Preserve D-28 for declared organizations and API-managed catalog grants. Omission never deletes an organization.

For each mutation, resolve the original target and any named parents. Acquire the required locks in one documented order.
Read the original IDs again and construct a fresh authorizer after waiting.
Check current scope, authority and preconditions before mutating. Keep the authorization decision ordered through commit.
Include platform, inherited organization, catalog, group, direct user and startup changes in the ordering analysis.
Preserve visibility rules when an identity disappears, changes or loses authority.

### 5.3 Collection lifecycle

Keep `draft`, `active` and `incomplete`. Activation checks the effective metadata schema.
A bound collection also needs a ready directory. A draft can already have a directory.
Changing the catalog schema recomputes settled records in the same transaction. Preserve version checks for concurrent edits.
A backend outage must leave locally authorized metadata edits available. Keep deletion blocked for every reserved resource.

### 5.4 Backend bindings

A binding identifies the local resource, configured backend, native target, identity evidence and revision.
Keep a single current claim per external target in the approved deployment and realm scope.
A conditional write and a database constraint must arbitrate competing claims.
Advance the revision when a binding changes or disappears. Never let relinking revive an old cursor.
Keep unlinking separate from deleting native data. Preserve an uncertain reservation until reconciliation resolves it.

### 5.5 Metadata schemas

Keep [metadata composition and validation](docs/concepts/metadata-and-schemas.md) and the [adoption rules](docs/proposals/organization-schema-migration.md).
Use immutable registry IDs, organization scope and explicit inheritance. Preserve compatible inline overrides.
Check authored documents against [the supported subset](src/huron/schema/documents/schema-document-v1.json).
Compose the catalog default, optional collection pin and override in that order.
With a pin, enforce both resolved registry documents. Without a pin, preserve the existing override rules.
Keep publication, preview, validation and assignment separate. The service assigns the next version of a series.
Preserve historical reads, backfill no inferred parent and require an expected version when extending a series.

#### Accepted amendment (2026-12-12)

An organization can publish any named schema without a parent. Only `huron-base` can be a platform root.
`huron-base` always has no parent. New catalogs default to its latest local version, or the platform version before adoption.
After adoption, require local ancestry for new parents, catalog assignments and pins. Preserve existing references.
Other bases do not change the default. Metadata must be a JSON object of at most 1 MiB.
The selected rules determine required fields. Use the identifier when a title is absent.

Use `expected_version` on publication and on `POST …/schemas/preview`. Zero or omission starts a new series.
For an existing series, require the latest version number. Reject stale and concurrent attempts with HTTP 412.
Preview returns resolved rules, changes since the latest version and its direct catalog, pin and child counts.
Validation checks permissions and composition alone. Neither operation writes a version.
The CLI exports the authored document with `describe schema --authored`.
Use `adm publish schema --preview` and the same `--expected-version` for review and publication.

### 5.6 Audit and relationships

Append the audit event in the same transaction as the state change. Preserve existing entries.
Use the [audit vocabulary](src/huron/core/lake/audit/models.py). Keep IDs, actor, action, scope and safe details.
Rejected writes leave no success event. Separate requested, applied, blocked and reconciled outcomes for external work.
Record the requesting actor and the worker that acts on the request. Direct storage changes need storage logs.

Record authorized relationship assertions with endpoints, relation, author, evidence and the applicable mapping version.
Distinguish equivalent representations from derived products. Exact input references and retention determine reproducibility.
A semantic tag cannot grant access or prove equivalence.

## 6. Storage and recovery

### 6.1 Filesystem

Follow the [current operator procedure](docs/operator.md#optional-nfs-directories-and-downloads) and the December export amendment.
A platform admin binds an empty organization to an operator-approved `raw_profiles` entry.
Keep existing and unbound records intact. Skip directory reservation for a Polaris-only operation, even under a filesystem-bound parent.

Commit a directory request with the creating transaction, keyed by the immutable resource ID.
One fenced owner holds the volume lock. Check the mounted volume, ancestors, receipt, inode, owner, group and mode.
Use mode `2750` on structural parents and `2770` on collection roots.
Resume only a proven request. Block an unexpected path or uncertain identity for explicit review and retry.
Never apply ACLs or recursively change user permissions. Never replay user file changes.

The export's writer group can change files across its ready collections, including drafts.
A Huron grant change cannot revoke an open descriptor or refresh a process's groups.
Use a separate authenticated reader with a read-only mount. Check visibility and readiness for every mediated read.
Keep path traversal, symlink, hard link and mount boundary protections. Report inaccessible content without exposing host paths.

### 6.2 Polaris

Keep the metadata principal, hierarchy provisioner and individual tool identities separate.
The metadata principal must lack data delegation, mutation and grant-management privileges.
Restrict the provisioner to approved operations. Tools request credentials from Polaris and use storage directly.
Keep storage credentials out of the metadata API, browser, logs, audit details and cursors.

For group requests, store the verified authorization deadline with the intent. Never store a bearer token.
Check the deadline before preliminary inspection and again under the dispatch locks after any wait.
Cancel a pending group request if the deadline is missing or has passed. Treat equality as expired.
Require a fresh authenticated request and operator approval to create the child after cancellation.
Expiration after committed dispatch permits inspection of the original result under worker authority.

Use a durable intent for hierarchy changes. Bind it to the resource, actor, requested action and binding revision.
Authorize dispatch in a short transaction ordered with revocation. Check the original actor, binding and revision.
If revocation wins, cancel dispatch. Once dispatch commits, the remote operation can finish after revocation.
Reconcile the observed result under the worker's authority. Keep it hidden from callers who lost access.
After a timeout or partial failure, inspect the registration before any retry. Authorize any new dispatch separately.
A failed credential request can follow successful creation. Never infer continuity from a repeated name and location.
When evidence is insufficient, block the operation. Preserve pending records when disabling a module.

For native tools, bind each decision to the verified caller, operation, deployment, realm, exact registration and current Huron link.
Require an exclusive storage prefix and pin the Iceberg table UUID. Prove Icechunk continuity independently of name and location.
Check before issuing or renewing credentials. Recheck identity and authority after generation, before delivery.
Discard the lease on any mismatch or failure. Authorize each native commit separately.
Keep storage credentials out of the decision service. Never hold a Huron transaction during remote calls.

## 7. Persistence

Use PostgreSQL 18 and the `huron` schema. Preserve `huron_file_archive`, existing migration IDs and historical records.
Start from [the migration chain](migrations/versions) through `0007_browse_indexes`. Add revisions from the actual head.
Keep SQLAlchemy Core definitions aligned with migrations and runtime SQL in asyncpg adapters.

Use `tx.lock_catalog(id)` and the [adapter's lock key](src/huron/core/metastore/postgres.py) across catalog writers.
Keep catalog locks before collection row locks. Include bootstrap and authorization locks in one consistent order.
An authority change must participate in that order even if no target grant row exists.
A second privilege check alone leaves a race after the check. Avoid exclusive organization locks on unrelated edits.

Keep PostgreSQL full-text search and `pg_trgm` for lexical search. Test pgvector separately when enabled.
Give migration roles and runtime roles only the necessary privileges. Restrict database `CREATE` to the migration window.
If services share one database, give each its own schema owner and separate runtime login.
Keep extension operators visible to both Huron roles through a trusted search path.
Preserve ownership and grants on restore. Test application reconnects, reads and new writes against the restored database.

## 8. API surface

The deployed contract starts with [docs/openapi.json](docs/openapi.json) under `/api/v1`.
Use bearer authentication for protected operations and stable `application/problem+json` errors.
Keep the existing exchange, discovery and health exceptions. Preserve existing metadata-only clients and public identifiers.
Apply the remote paging rules only to new continuations that depend on a backend binding.

| Contract | Required behavior |
| --- | --- |
| Capabilities | Authenticated deployment features and assignment sources. Check the caller and resource separately. Omit credentials and private endpoints. |
| Provisioning | Report the effective switch in `provision_enabled`. Keep `can_provision` specific to caller and scope. While disabled, reject mutations and preserve authorized status reads. |
| Edits | Keep the original strong tag for organization, catalog and namespace edits, and the collection version tag for collection writes. Compare the prior direct group set on replacement. |
| Precondition errors | Return 428 for a missing required tag, 412 for a stale tag and 409 for a changed group set or conflicting claim. Preserve the current optional inputs until a documented client transition. |
| Authority | Return 404 for hidden or missing resources and 403 for a denied action on a visible one. Never apply a waiting write to a replacement ID. |
| Remote reads | Check visibility before dispatch and again before responding. Match original ID, binding and revision. Reject changed bindings. Distinguish disabled, unlinked, empty and unavailable. |
| Paging | Bind continuations to operation, local scope, deployment, realm, native target and identity, revision, kind, namespace tuple, filters and order. Reject mismatches before remote calls. |
| Discovery | Apply current visibility before ranking, pagination, suggestions, counts and facets. Require both endpoints for relationship results, traversal and export. |

Bound remote response sizes, page sizes and elapsed time. Preserve large native identifiers exactly.
Allow only reviewed response fields. Never translate an upstream service failure into a user sign-in failure or an empty page.

**Accepted amendment (2026-11-01, browse sorting).** Catalog lists, namespace children and namespace
collection lists accept `sort=name|created_by|created_at` and `order=asc|desc`, defaulting to name
ascending. Sorting precedes pagination, with the unique name breaking ties in the same direction.
Non-default cursors record their sort field and direction; changing either rejects that cursor.
Existing name-ascending cursors remain compatible. Visibility and draft filtering still precede
the page limit. The API retains its existing limit range and default; the web's browse tables
request 20 rows.

## 9. CLI and web

Keep the `datalake <verb> <noun>` interface, `datalake adm`, organization and catalog selection, flags and state locations.
Use [the CLI commands](src/huron/applications/cli/commands) and generated reference for current names.
The October spelling changes apply only to retained commands. Preserve existing `huron` internals and OIDC client IDs.
Keep display configuration separate from identity. The CLI never prepares collection directories.

Follow [docs/web-design.md](docs/web-design.md) and its accepted amendments.
Use server-side sessions and named actions. Keep Huron tokens server-side.
Use the same API checks for CLI and web writes. Preserve drafts after conflicts and display the latest revision for comparison.
Expose capabilities separately from permitted actions. Label counts by kind and distinguish incomplete results from an empty catalog.
Preserve accessible navigation, bounded rendering, safe serialization and the public documentation routes.

## 10. Plan-wide rules

Run commands from the repository root unless a task names another directory.
Use an isolated PostgreSQL 18 server and a test login with database creation rights.
Set `HURON_TEST_DATABASE_URL` for a dedicated server or use the default `postgres:18` container.
The [test fixture](tests/support/postgres.py) checks the actual server major version.
Use disposable resources for database, storage and deployment trials. Leave the developer's stacks and volumes untouched.

| Change | Required checks |
| --- | --- |
| Every task | `git diff --check`, `make gate`, the task's verification and independent review. Check new files too. |
| PostgreSQL or service boundary | `make test-contract` and `make test-integration`. Require nonempty selections and report skipped features. |
| API contract | `make openapi`, `uv run pytest tests/unit/api/test_openapi_snapshot.py`, then `npm run generate:api` in `web/`. Check generated clients in the same change. |
| Web | From `web/` run `npm run check`, `npm test`, `npm run lint`, `npm run build` and `npm run test:e2e`. Apply [visual QA](AGENTS.md#visual-qa). |
| Deployment | `docker compose config --quiet`, `docker compose -f docker-compose.app.yml config --quiet` and `make check-deployments`. Check runtime behavior separately. |
| Documentation and user text | `make docs-check`, `uv run python scripts/ste_check.py` and `uv run python scripts/check_links.py IMPLEMENTATION_PLAN.md`. |

The [Makefile](Makefile) defines the gate. It includes static checks, CLI reference, writing checks, non-integration tests with coverage, complexity and schema comparison.
Keep the 90% coverage floor and 100% line coverage on new or changed Python files in `src/huron`.
The verifier can document an exception for an unreachable line with the reason.
Both radon commands must print nothing. Report a skipped optional check separately. A skip cannot establish acceptance for that feature.
Follow [testing standards](AGENTS.md#testing-standard). Test public behavior with fakes, real PostgreSQL transactions and deterministic synchronization.
Keep test names free of task numbers. Keep secrets out of source and evidence. When committing, use one task per commit.
Use `M<n>.<m>: <task title>` and summarize the changes and checks in the body.

## 11. Milestones

Only the tasks in this table form the execution queue. Skip completed tasks. No task depends on the historical backlog.
Paths under `core/` and `applications/` below are relative to `src/huron/`.
New test files named below are deliverables. Run their commands after adding the tests.

| Milestone | Tasks | Outcome |
| --- | --- | --- |
| M11 | M11.1–M11.2 | Tests and fresh installations use PostgreSQL 18 |
| M12 | M12.1–M12.3 | Writes respect identity, revocation and current configuration |
| M13 | M13.1–M13.3 | One hierarchy supports independent backends and descriptive records |
| M14 | M14.1–M14.3 | Polaris persistence, protected metadata reads and hierarchy operations |
| M15 | M15.1–M15.3 | Direct tool access, management clients and discovery |
| M16 | M16.1 | Verification and deployment guidance for each enabled combination |
| M17 | M17.1–M17.2 | Inventory, recovery baseline and verified company accounts |
| M18 | M18.1–M18.2 | Read-only discovery with provisioning disabled by default |
| M19 | M19.1 | Namespace creation and Icechunk registration with current authority at dispatch |
| M20 | M20.1–M20.3 | Huron group authorization for Polaris and verified native data access |
| M21 | M21.1 | Repeatable deployment, recovery and capability-specific acceptance |

### Milestone 11 — PostgreSQL 18

#### M11.1 PostgreSQL 18 test baseline

- Dependencies: None. This is the first task on `develop`.
- Intent: Make the standard test path reproduce the successful PostgreSQL 18.6 trial.
- Scope: Update `tests/support/postgres.py`, `scripts/check_schema_map.py`, `docs/contributing.md` and the test instructions in `AGENTS.md`.
  Preserve the server URL override. Change the default disposable image to `postgres:18`.
  In the shared `server_url()` path, check `server_version_num` on the connected server before creating a database or running migrations.
  Cover both paths and the wrong-major diagnostic in `tests/contract/test_migration.py`.
- Acceptance: Both paths report major version 18, migrate an empty database and exercise `pg_trgm`.
  Schema comparison and downgrade pass. A wrong major gives a clear test diagnostic.
  Record the image and extension versions. Keep the optional pgvector test visible.
- Verification: Run the following twice, with a disposable 18 server URL and with the variable unset in an isolated shell.
  For an offline run, check that the exact `postgres:18` tag and the testcontainers helper images are available.
  Run §10. Leave the developer's stack alone.

  ```sh
  uv run pytest -rs tests/contract/test_migration.py tests/contract/test_indexing.py
  uv run python scripts/check_schema_map.py
  make test-integration
  ```

- Status: complete
- Execution on 2026-12-18 used the working tree on `develop` at `a073409e`, Linux, Python 3.12.4 and testcontainers 4.15.0.
  - The URL override used a disposable `postgres:18.6` server. With the variable unset, testcontainers started `postgres:18`.
    Both local tags had image ID `sha256:8bca9649e52d948114ccc8164b55b7ab26b64e729893e420114bb5c87bf7c7cc`.
    The local helper was `testcontainers/ryuk:0.8.1` (image ID `e1c72b0438b5`).
  - Each run reported PostgreSQL 18.6 and `pg_trgm` 1.6. Fresh migrations, lexical search, schema comparison and downgrade passed.
    Each run passed 11 migration and indexing tests and all 4 integration tests.
    Simulated PostgreSQL 16 and 19 responses stopped setup before callers received a URL.
  - Both runs skipped the optional semantic search test. The image lacks `pgvector`, so these results cover lexical search only.
  - The first gate found three obsolete `_impl` directories under `src/huron/core/` that contained only ignored bytecode.
    Moving those caches outside `src/` resolved the failure. All six convention tests then passed.
  - `make gate` passed with 1,069 tests and 97.47% coverage. `make test-contract` passed 68 tests.
    Both skipped only the optional `pgvector` case. Both radon checks produced no output.
    `git diff --check`, `make docs-check`, the writing check and the plan link check passed.
- Independent review on 2026-12-18 confirmed both server paths and the gate results.
  The reviewer reran both rejection tests and verified that setup stops before database creation.

#### M11.2 Development stacks and deployment templates

- Dependencies: M11.1.
- Scope: Update both Compose files, `deploy/argocd/postgres.yaml`, deployment checks and current guidance under `deploy/` and `docs/`.
  Use new volume names and mount at `/var/lib/postgresql`. Preserve existing volumes and historical benchmark reports.
  Check the supported CloudNativePG chart and image combination before changing the example.
- Acceptance: Fresh isolated stacks report major 18. Data survives container recreation.
  Existing 16 data stays intact. Document how to recognize an old volume, stop a rollout and retain the original cluster.
  Never attach a 16 data directory to an 18 process or silently present an empty catalog as an upgrade.
- Verification: Run §10 deployment checks. In a disposable project, create a catalog, recreate the database container with its volume and read the same ID.
  Check extension availability, migrations and readiness. Simulate a project with only the old volume.
  Require a stop or an explicit choice of a fresh installation. Defer the existing-cluster rehearsal to §12.
- Status: complete
- Execution on 2026-12-18 used the working tree on `develop` at `a073409e`, Linux, Python 3.12.4 and Docker Compose 2.29.2.
  - Both Compose configuration checks and `make check-deployments` passed.
    A shared project name initially selected the same database in both stacks.
    Distinct volume names now protect the host database from the demo reset. All six guard tests passed.
  - Disposable projects used private loopback ports and the cached `postgres:18` image from M11.1.
    Both stacks reported PostgreSQL 18.6, `pg_trgm` 1.6 and revision `0007_browse_indexes`.
    The volume mounted at `/var/lib/postgresql` and the server used `18/docker`. The trigram similarity check passed.
  - The host trial used the in-process API with test identities against the Compose database.
    The Docker trial used cached images, the current API source and migrations, Keycloak and the demo seed.
    The API passed `/readyz` before and after database recreation. The web container passed `/healthz`.
    The host catalog retained ID `01a28b6a-52de-730c-a318-bac635fa4254`.
    The Docker catalog retained ID `01a28b6a-e30e-704b-a7cb-057417706942`.
  - Both projects stopped at the guard and at direct Compose startup with only a PostgreSQL 16 volume.
    An explicit fresh start created a separate 18 database. After its reset, each temporary 16 server returned its original test record.
  - Helm 3.22.1 rendered the [CloudNativePG example](deploy/argocd/postgres.yaml) with chart `cluster` 0.9.0 for Kubernetes 1.35.
    The [operator matrix](https://cloudnative-pg.io/docs/1.31/supported_releases/) covers PostgreSQL 18 with CloudNativePG 1.31.
    The image digest matches the [Standard Trixie catalog](https://github.com/cloudnative-pg/artifacts/blob/main/image-catalogs/catalog-standard-trixie.yaml) for PostgreSQL 18.7.
    The check covered the rendered Cluster, extension setup, TLS rule, owner Secret and retention settings. No live Kubernetes rollout ran.
  - The [upgrade procedure](docs/operator.md#upgrade-postgresql) describes the separate rehearsal on a copy of an existing cluster.
    That rehearsal remains deferred under §12.
  - `make gate` passed 1,075 tests with 97.47% coverage. Both radon checks produced no output.
    `make test-contract` passed 68 tests. All four integration tests passed on each M11.1 path.
    The PostgreSQL image lacked `pgvector`, so the optional semantic search test skipped.
    The documentation, writing, link and whitespace checks passed.
  - The web check reported zero errors and warnings. Lint and build passed.
    Vitest passed 1,825 tests and skipped the optional test against a disposable Valkey primary.
    Docker network changes interrupted the first browser run. A separate trace showed Ctrl+K arrived before the page finished loading its scripts.
    The search test now waits for the shell to remember the organization before pressing Ctrl+K.
    The final Chromium run passed 268 tests, including the shortcut test.
    It skipped the optional Raw storage, Valkey replica and visual capture cases. No application UI changed.
    The web checks used Node 26.10.0 and npm 11.19.1 in an isolated copy of the working tree.
- Independent review on 2026-12-18 confirmed both catalog IDs after container recreation and both original PostgreSQL 16 records after reset.
  The reviewer reran the volume tests, checked shared project names, rendered the CloudNativePG chart and verified the gate results.

### Milestone 12 — Identity and write safety

#### M12.1 Protect original identities and revisions

- Dependencies: M11.2.
- Scope: Start in `core/lake/catalogs/operations.py`. Use the existing catalog update as the comparison case.
  Cover deletion, assignment and preview, namespace policy and affected collection creation paths.
  Check IDs after waiting, including the parent. Require exactly one affected row for a mutation.
- Acceptance: Pause a schema assignment. Delete and recreate the catalog through separate API calls.
  Both tagged and untagged attempts leave the replacement, its grants, versions and audit history untouched.
  A stale tag on a visible replacement yields 412. A missing original can never authorize a write by name.
  Two valid assignments advance versions from 1 to 2 to 3. Each audit event names the actual prior schema.
- Verification: Extend and run `uv run pytest tests/contract/test_postgres_races.py tests/unit/api/test_catalog_edits.py tests/integration/test_api_postgres.py`.
  Check stale previews and successful controls.
- Status: complete
- Execution on 2026-12-18 used the working tree on `develop` at `d63d6582`, Linux, Python 3.12.4 and disposable PostgreSQL 18.6 containers.
  - Before the fix, an untagged assignment and preview returned 200 on a replacement catalog.
    A waiting organization delete could remove a new organization. Namespace edits and child creation could follow a reused path.
  - The operations now check the original IDs, parents and current permissions after the lock.
    The stores reject missing rows and duplicate IDs. PostgreSQL also rejects an insert that writes no row.
  - The 47 verification tests passed. API requests paused before the catalog lock while another client deleted and recreated the catalog.
    An old tag gave 412 on visible replacements. Hidden replacements and untagged attempts gave 404.
    The replacement, grants, version, tag and audit log stayed unchanged.
  - Independent PostgreSQL connections observed the waits in `pg_locks`.
    Two assignments advanced the version from 1 to 2 to 3 and logged the correct previous schemas.
    A waiting collection creation used the current policy of its original parent.
  - `make test-contract` passed 89 tests. `make test-integration` passed all 17.
    The optional semantic search test skipped because the PostgreSQL image lacks `pgvector`.
  - `make gate` passed 1,100 tests with 97.53% coverage overall and 100% on all 17 changed source files.
    Both radon checks were silent. The schema comparison, downgrade, documentation, writing and whitespace checks passed.
  - M12.2 covers ordering the final permission check and commit against grant changes.
- Independent review on 2026-12-18 confirmed the replacement and audit tests, the gate results and full coverage of the changed source files.
  The reviewer also simulated lost visibility and reduced privileges during lock waits in memory.

#### M12.2 Order grant changes and protected mutations

- Dependencies: M12.1.
- Scope: Update `core/lake/transaction.py`, store adapters, grant administration and protected writers.
  Inventory every privilege check that precedes a wait. Include bootstrap and direct account operations.
  Document one lock order and the point at which each operation takes effect. Use the same order on all paths.
- Acceptance: Force both commit orders with independent connections and API requests.
  Exercise catalog deletion and grant delegation in `directory`, `internal` and `oidc_groups` with their supported grant sources.
  Cover inherited authority, platform revocation, demotion and surviving independent grants.
  Assert 404 or 403 after loss, no state change and no success audit. When the writer wins, its audit precedes revocation.
  Preserve exact group replacement and 409 on a stale prior list. Check for deadlocks and unrelated organization blocking.
- Verification: Add `tests/integration/test_authorization_order.py`. Use barriers and observed lock waits instead of sleeps.
  Run `uv run pytest tests/integration/test_authorization_order.py tests/contract/test_postgres_races.py tests/unit/api/test_user_grants.py tests/unit/api/test_management.py`.
- Status: complete
- Execution on `develop` at `d63d6582` included M12.1 in the working tree, Linux, Python 3.12.4 and disposable PostgreSQL 18.6 containers.
  - [Write authorization and lock order](docs/architecture.md#write-authorization-and-lock-order) lists the writers, lock order and commit rules.
    Before the change, group delegation and metadata edits ignored a concurrent change of authority.
    A key rotation could succeed after revocation.
  - All 70 verification tests passed. The API cases held the first request at its audit insert.
    PostgreSQL reported the second waiting on the first request's advisory lock.
    Both orders passed for catalog deletion and delegation with group and direct grants in each supported mode.
  - A prior revocation gave 404 or 403 without a success audit. An independent grant still permitted the operation.
    When the write committed first, its audit entry preceded revocation.
    Competing group replacements left one exact set and returned 409 to the stale editor.
    An unrelated organization could still change its grants during the wait.
  - `make test-contract` passed 107 tests. The optional semantic search test skipped because the image lacks `pgvector`.
    `make test-integration` passed all 39 tests.
  - `make gate` passed 1,126 tests with 97.72% coverage overall and 100% on the changed source files.
    The schema comparison and downgrade passed. Both radon checks were silent.
    Documentation, writing and whitespace checks passed.
- Independent review on 2026-12-18 confirmed the lock order, both API commit orders, the gate results and full coverage of the changed source files.
  The reviewer also simulated 39 revocations and demotions in memory and checked two directory retries during a concurrent state change.

#### M12.3 Keep stale replicas from restoring grants

- Dependencies: M12.2.
- Scope: Cover `core/lake/bootstrap.py`, `core/lake/organizations/reconcile.py`, API startup, `applications/api/authorization/actors.py`, settings and deployment inputs.
  Select a single reconciliation writer or a durable ordered configuration revision. Document startup, deliberate rollback and rotation of platform groups and accounts.
- Acceptance: Replay old, new, new, old configuration. The repeated revision writes nothing. The stale startup cannot restore access.
  Send requests to a running replica with old settings after rotating the configured administrator. Deny actions that depended on the old setting. Preserve independent grants.
  Explicit rollback follows a new authorized change and leaves an audit trail. Preserve undeclared organizations and inactive grants.
- Verification: Extend and run `uv run pytest tests/contract/test_postgres_bootstrap.py tests/unit/api/test_managed_organizations.py tests/unit/api/test_settings.py`.
  Include simultaneous startups and failed reconciliation.
- Status: complete
- Execution on 2026-12-18 used `develop` at `d63d6582` with M12.1 and M12.2 in the working tree.
  Tests used Linux, Python 3.12.4 and disposable PostgreSQL 18.6 containers.
  - Before the fix, an older running replica accepted organization creation after rotation of either administrator source.
    Migration `0008_authorization_config` and [authorization revisions](docs/operator.md#authorization-revisions) make the database the authority for each replica.
  - All 67 verification tests passed. The repeated revision issued only reads. Older and conflicting revisions failed startup.
    Concurrent starts kept the higher revision. A failed reconciliation preserved the prior grants, revision and audit trail.
    Restoring the original settings as revision 3 recorded the changes from 1 to 2 and 2 to 3.
  - Existing tokens on an older replica lost the retired administrator grant. Independent grants kept working.
    A change of identity policy denied the previous replica access. Undeclared organizations and inactive assignments survived.
    Populated upgrades preserved independent groups and direct grants. An active revision prevented database downgrade.
  - Review also found an outdated organization edit tag after a declaration was removed.
    The old tag now gives 412 and the current one gives 200. The context endpoint still uses at most three queries.
  - `make test-contract` passed 117 tests. The optional semantic search test skipped because the image lacks `pgvector`.
    `make test-integration` passed all 39 tests.
  - `make gate` passed 1,152 tests with 97.80% coverage overall and 100% on all 40 changed source files.
    Both radon checks were silent. The schema comparison and downgrade on a fresh database passed.
  - Both Compose configurations, deployment rendering and configuration checks passed. No live cluster rollout was attempted.
    Documentation, writing, links and whitespace checks passed.
- Independent review on 2026-12-18 confirmed the gate results and full coverage of the changed source files.
  The reviewer simulated 192 administrator rotations and four policy changes in memory.
  Across 60 checks, replicas agreed on organization visibility, catalog counts, paging and edit tags.
  After a declaration was removed, the older replica rejected the stale tag and accepted the current tag.

### Milestone 13 — One catalog and explicit backend bindings

#### M13.1 Deployment capabilities and directory dispatch

- Dependencies: M12.3.
- Scope: Update API settings, runtime composition, `GET /api/v1/capabilities`, `core/lake/storage/operations.py` and hierarchy creation.
  Distinguish feature availability, actual binding, readiness and user privileges. Retain legacy Raw configuration and metadata-only behavior.
- Acceptance: Exercise filesystem only, Polaris only and combined settings with instrumented fakes.
  No disabled adapter receives calls. A Polaris-only namespace never queues a directory or waits on an unrelated filesystem parent.
  Existing bound collections still require ready storage to activate. Disabled backends keep their records and pending work.
- Verification: Extend and run `uv run pytest tests/unit/api/test_settings.py tests/unit/api/test_raw_storage.py tests/unit/api/test_management.py tests/integration/test_storage_owner.py`.
  Check the capability response for secrets and preserve old clients.
- Status: complete
- Execution on 2026-12-19 used `develop` at `d63d6582` with M12 in the working tree.
  Tests used Linux, Python 3.12.4, PostgreSQL 18.6 in disposable containers, Node 26.10.0 and Chromium.
  - The original API ignored the backend selection. A Polaris namespace under a pending catalog returned 409.
    A disabled restart without profiles also failed with a pending reservation.
  - All 79 verification tests passed. An instrumented store observed no parent directory lookup for Polaris creation.
    The owner prepared only the three expected filesystem paths. The disabled reader received no requests.
    Existing clients still inherited the parent binding. The capabilities response omitted profile details and credentials.
  - The PostgreSQL owner resumed the same pending operation after the original profile was restored.
    A different volume failed startup. Review found a running replica could still inherit a new binding it could not serve.
    Each reservation and bound activation now checks the profile name and volume identity on that replica.
  - `make test-contract` passed 117 tests. The optional semantic search case skipped without `pgvector`.
    `make test-integration` passed all 40 tests. `make gate` passed 1,169 tests with 98.03% coverage overall.
    All 46 changed Python source files had 100% line coverage. Both radon checks were silent.
    The schema comparison, fresh downgrade, both Compose configurations and deployment rendering passed.
  - Regenerated OpenAPI and web types passed the contract checks. Web tests exposed a missing M12.3 audit label.
    The web now recognizes `authorization.change` and summarizes the revision change.
    Web checks reported zero errors and warnings. Lint and build passed. Vitest passed 1,827 tests.
    The optional live session test skipped without a disposable Valkey URL.
    A network change interrupted localhost script downloads in two browser runs.
    The isolated rerun passed 268 Chromium tests with the original assertions and timeouts.
    Three optional tests skipped for temporary storage, rolling restarts and management page captures.
    The documentation build checked 56 pages. The four changed guide pages fit all three widths in both themes.
    Documentation, writing, links and whitespace passed. The offline setup lacks the Svelte autofixer.
  - The owner tests used temporary directories. No live NFS, Polaris or cluster deployment was involved.
    Native bindings and remote calls remain separate tasks.
- Independent review on 2026-12-19 confirmed the gate results, deployment checks, web tests and full coverage of the changed source files.
  The reviewer ran 216 dispatch cases and 24 activation cases in memory.
  Across 198 checks with 22 pairs of replicas, missing or mismatched profiles blocked filesystem work without changing state.
  Polaris creation still succeeded when enabled and left the directory queue unchanged.

#### M13.2 Bind logical and native resources

- Dependencies: M13.1. Settle the mapping choices in §12 before defining the database constraints.
- Scope: Add binding ports, memory and PostgreSQL stores, a forward migration, audit actions and authorized management operations.
  Record native targets and revisions independently of display names. Use the catalog lock and the mutation rules from M12.
- Acceptance: Multiple unlinked catalogs coexist. Two simultaneous claims to the same target produce one link and one success audit.
  Return 409 for the losing claim. Reject stale edits, cross-organization parents and silent retargeting.
  Unlinking invalidates old responses and never deletes remote data. Upgrading leaves existing objects unlinked.
- Verification: Add and run `uv run pytest tests/contract/test_backend_bindings.py`.
  Run the same store cases in memory. Test migration on a populated database, including restoration of preexisting catalog records.
- Status: complete
- Execution on 2026-12-19 used `develop` at `d63d6582` with M12 and M13.1 in the working tree.
  Tests used Linux, Python 3.12.4, disposable PostgreSQL 18.6, Node 26.10.0 and Chromium.
  - The first store check failed because the lake had no binding operations.
    The API now serves `/catalogs/{catalog}/binding` and `/catalogs/{catalog}/namespaces/{path}/binding` under `/api/v1`.
    GET returns a strong ETag. PUT and DELETE require that tag in `If-Match` and return 428 if it is absent.
    The shared OpenAPI parameter still marks the header optional. Clients must send the tag for these writes.
    Claims use only local storage. Unlinking never calls Polaris.
  - All 17 binding cases passed across memory, PostgreSQL and input validation.
    The populated upgrade from 0008 to 0009, rollback and second upgrade preserved both catalogs and the namespace.
    A recorded unlink prevented a destructive downgrade. Two concurrent writers reached the same insert before either could commit.
    Both the name collision and the identity collision gave one link, one success audit and one 409.
  - `make gate` passed 1,200 tests with 98.09% coverage and all 55 changed Python source files at 100%.
    The schema comparison and fresh downgrade passed. Both radon checks were silent.
    The final contract run included the two additional collision tests. All 141 enabled tests passed.
    All 40 integration tests passed.
    Semantic search skipped because the PostgreSQL image lacks `pgvector`.
  - Regenerated OpenAPI, the snapshot and the web client passed. Web checks reported zero errors and warnings.
    Lint, build and 1,829 Vitest tests passed. The live session test skipped without a disposable Valkey URL.
    Catalog Activity showed both actions at all three widths in light, dark and forced colors.
    The offline setup lacks the Svelte autofixer. Documentation, writing, links and whitespace passed.
  - Network changes interrupted four Chromium runs on different pages. The final run allowed two retries per test.
    Of the 268 enabled tests, 267 passed on the first attempt. The phone layout test passed on its first retry.
    Its trace recorded 13 requests with `ERR_NETWORK_CHANGED`. No assertions or timeouts changed.
    Three optional checks skipped for temporary storage, rolling restarts and management page captures.
- Independent review on 2026-12-19 confirmed the gate results and full coverage of the 55 changed source files.
  The reviewer ran 118 HTTP cases on each store. Each six-way claim produced one success and five conflicts.
  Both stores preserved 16 nested levels and rejected stale tags after unlinking and relinking.
  In 24 PostgreSQL races, catalog and namespace writes respected platform, organization and catalog revocations in both commit orders.

#### M13.3 Descriptive records and relationships

- Dependencies: M13.2. Settle the descriptive scope in §12.
- Scope: Extend the registry, domain records, relationship stores and API representations for the selected analytical metadata policy.
  Keep native array and table schemas separate. Version the mapping from descriptive fields to concept IDs.
- Acceptance: Represent one file collection, an equivalent Icechunk representation, a calibrated derivative and a related Iceberg summary.
  Preserve the original references after renaming a field in a later schema. Retain the author and evidence for each relationship.
  Hide a relationship whenever the caller lacks access to either endpoint. Test each endpoint separately.
- Verification: Add `tests/contract/test_asset_metadata.py`. Run `uv run pytest tests/contract/test_asset_metadata.py tests/contract/test_schema_adoption.py tests/unit/api/test_collection_schema_pin.py`.
  Use local mappings. Live Ossie validation is separate.
- Status: complete
- Execution on 2026-12-19 used `develop` at `d63d6582` with M12 and earlier M13 tasks in the working tree.
  Tests used Linux, Python 3.12.4, PostgreSQL 18.6 in disposable containers, Node 26.10.0 and Chromium.
  - The registry first lacked field mappings. It now publishes independent versions for an exact profile.
    Two concurrent publications produced one version and one success audit. The second writer received 412.
    Migration 0010 retained existing claims. The schema comparison and fresh downgrade passed.
  - Both stores preserved references for a file collection, its Icechunk equivalent, a calibrated derivative and an Iceberg summary.
    Renaming a field and replacing a mapping preserved the original assertion, author, evidence and concept references.
    Revocation at either endpoint hid the assertion. A waiting write failed after catalog deletion without a success audit.
  - Independent review found a hidden mapping's 404 disclosed the schema ID. Hidden and missing mappings now return identical errors.
    Both stores reject null characters in metadata keys or values and preserve literal escape text.
  - All 12 selected metadata, adoption and schema pin tests passed. The contract suite passed 158 tests.
    Semantic search skipped without `pgvector`. All 40 integration tests passed.
    The final `make gate` passed 1,227 tests with 98.17% coverage. All 66 changed Python source files reached 100%.
    Both radon checks were silent. Documentation, writing, link and whitespace checks passed.
  - OpenAPI, snapshot, web client generation, lint and build passed. Web checks reported no errors or warnings.
    Vitest passed 1,832 tests. The optional live session test skipped without a disposable Valkey URL.
    Chromium passed 267 tests on the first attempt and one organization switcher test on retry after `ERR_NETWORK_CHANGED`.
    Three optional tests skipped for temporary storage, rolling restarts and management page captures.
    Catalog Activity fit all three widths in light, dark and forced colors. The offline setup lacks the Svelte autofixer.
    Live Ossie interchange and remote visibility checks remain separate.
- Independent review on 2026-12-19 confirmed the final gate results and full coverage of all 66 changed Python source files.
  The reviewer repeated 269 HTTP checks against the memory store after both fixes.
  The checks covered two catalogs within one organization and across two organizations.
  Revoking access to either catalog hid the relationship and its evidence.
  Recreating a collection or restoring a namespace link did not restore access to the earlier assertion.
  The API preserved original concept references after a field rename and distinguished null characters from literal escape text.

### Milestone 14 — Polaris integration

#### M14.1 Provision isolated service identities

- Dependencies: M13.2. Record the selected database and realm topology in §12.
- Scope: Add an opt-in deployment and disposable integration fixture. Pin the companion Polaris build and record the supported Icechunk endpoints.
  Use separate migration and runtime credentials. Configure storage, extensions and startup independently of filesystem-only deployments.
- Acceptance: Both services create and read their records after restart. Deny cross-schema reads and writes, runtime DDL and public schema creation.
  For a shared database, restore into a fresh database. Compare migration versions, identities, counts, owners, extension ownership and grants.
  Check that writes reach only the restored database.
- Verification: Add and run `uv run pytest tests/integration/test_polaris_persistence.py` with the isolated services.
  Record images, privileges, restart and restore results. Run §10 deployment checks.
- Status: complete
- Execution on 2026-12-19 used `develop` at `d63d6582` with M12 and M13 in the working tree.
  Tests used Linux, Python 3.12.4, Compose 2.29.2, PostgreSQL 18.6 and PostgreSQL 18.7 client tools.
  - The optional [deployment and image pins](deploy/polaris/README.md) use PostgreSQL `8bca9649e52d`,
    Polaris `3618400cc312` and the bootstrap tool `5e0278173a36`. The fixture checks the full local image IDs.
    The companion uses the HURON realm, JDBC schema version 6 and a disposable FILE warehouse.
    The Huron migration head is `0010_asset_metadata`. The Huron owner installed `pg_trgm` in its own schema.
  - The first privilege test found that the runtime could change immutable records.
    The fixture now grants each role only the operations listed for its tables.
    It checks cross-schema reads and writes, public schema creation and runtime DDL before and after restoration.
    The Huron runtime cannot change published schemas, mappings, asset descriptions, relationships or audit history.
  - `HURON_TEST_POLARIS=1 uv run pytest tests/integration/test_polaris_persistence.py` passed.
    Without the switch the test skipped. The regular stacks remain independent.
    Both applications read their original records after restart. The internal catalog advertised all five repository operations.
    The restore retained cluster roles and warehouse storage. Only the restored database received the two new records.
    This test exercised registration and metadata persistence. Engine initialization, data access and remote authorization remain separate.
  - All three Compose configurations and `make check-deployments` passed.
    `make gate` passed 1,227 tests at 98.17% coverage with 100% on all 66 changed Python source files.
    Both radon checks were silent. The schema comparison and fresh downgrade passed.
    The contract suite passed 158 tests. Semantic search skipped because the image lacks `pgvector`.
    All 41 integration tests passed with the companion enabled.
    The final persistence test also compared the two archive tables and denied runtime reads from the archive.
    Documentation, writing, link and whitespace checks passed.
- Independent review on 2026-12-19 confirmed the gate results and repeated the restore in a separate Compose project.
  Row counts and owners matched for 20 Huron tables, eight Polaris tables and two archive tables.
  The restore preserved identities, grants and effective privileges. PostgreSQL denied all 48 unauthorized operations across both databases.
  A reader found the original collection after restart and restore. Only the restored database received the new collection and Polaris namespace.
  Cleanup removed the project containers, volumes, network and private files.

#### M14.2 Read Icechunk and Iceberg metadata

- Dependencies: M14.1. Apply the visibility and continuity policy from §12.
- Scope: Add typed metadata ports, a server-side Polaris client and bounded list and detail routes.
  Use the fork's repository interface for Icechunk and the table interface for Iceberg.
  Keep provisioning and data delegation credentials unavailable to the browser and metadata reader.
- Acceptance: Test namespace listing separately from object detail. Restrict hidden names, counts and pages before exposure.
  Reject reused cursors, delayed responses after revocation or relinking, and same-name replacements.
  Cover reserved characters, identifiers above 2^53, empty pages with continuations, timeouts and malformed responses.
  Return a clear unavailable state for the affected backend while filesystem operations still work.
- Verification: Add and run `uv run pytest tests/integration/test_polaris_metadata.py`.
  Exercise two organizations and both formats. Demonstrate denied vending, refresh, mutation and access to unauthorized siblings.
- Status: complete
- Execution on 2026-12-19 used the working tree on `develop` at `b30ea4a8` with Python 3.12.4.
  The pinned [companion images](deploy/polaris/README.md) ran the restricted live checks on PostgreSQL 18.6.
  Both organizations used separate roles. Neither reader could vend, refresh, mutate, grant or read unauthorized objects.
  The tests replaced registrations in both formats and a nested namespace. No replacement appeared in the API.
  The API tests covered expired, consumed and changed cursors, revocation and relinking during a read.
  The client tests covered reserved characters, large IDs, continuation through empty pages, deadlines and malformed responses.
  - `make gate` passed 1,318 tests at 98.34% coverage. All 13 changed Python source files reached 100% line coverage.
  - The contract suite passed 160 tests and the integration suite passed 44, including persistence and live metadata.
    The three metadata tests passed again with the separate child roles. Schema comparison and downgrade passed.
  - The API snapshot and generated web types matched. Web checks reported no warnings. All 1,833 web unit tests passed.
    Chromium passed 269 tests including rolling restarts with Valkey. The optional Raw and visual checks did not run.
    Only generated web types changed. Documentation, writing and link checks passed.
  - [Performance measurements](scripts/performance/README.md) used PostgreSQL 18.7, `pg_trgm` 1.6, pgvector 1.0.0 and Valkey 8.1.13.
    Image IDs were `40af0f43561f` for `pgvector/pgvector:pg18` and `9691d2ab6f43` for `valkey/valkey:8-alpine`.
    Two series per revision each took 60 warm samples on 10,000 synthetic records with 384 dimensions.
    Materializing distances and limiting the ranked set removed 1,690 temporary block writes with 4 MiB of work memory.
    Administrator median times fell from 47.0–51.4 to 31.7–35.6 ms. Reader medians fell from 28.4–31.7 to 24.0–24.9 ms.
    All visible paths matched. Sixteen concurrent reads of one cache key used one Valkey GET.
    Median batch times fell from 0.820–0.939 to 0.130–0.134 ms. Single reads took 0.055–0.056 ms after the change.
    These measurements apply to this local fixture. They do not establish deployment capacity.
- Independent review on 2026-12-19 confirmed the gate, integration and web results and repeated all 79 reader and API tests.
  The reviewer checked identifier validation, the separate role for nested namespaces and the final permission and binding checks.
  Repeated trials confirmed that overlapping reads share one Valkey request and that pgvector preserves the authorized order.

#### M14.3 Manage remote hierarchy operations

- Dependencies: M14.2. Use the adoption and provisioning policy from §12.
- Scope: Add a restricted worker, durable requests, status and retry operations for the approved hierarchy changes.
  Record desired and observed state. Keep adoption explicit. Use the dispatch rules in §6.2.
  Keep the provisioner unable to request or delegate data credentials.
- Acceptance: Interrupt before dispatch, after registration, on a lost response and before recording completion.
  Revoke before dispatch and after remote success but before local completion. Assert no call in the first case.
  In the second case, reconcile the result once without replay or disclosure to the former caller.
  Recover a proven registration once. Block ambiguous identity or conflicting state. Preserve data through unlinking, disablement and restart.
  An Icechunk registration alone cannot establish that an engine initialized the repository.
- Verification: Add and run `uv run pytest tests/integration/test_polaris_provisioning.py` with a restricted principal.
  Use a separate fixture identity to reproduce successful creation followed by failed vending.
  Assert no duplicate, accidental adoption or destructive retry.
- Status: complete
- Execution on 2026-12-19 used the working tree on `develop` at `b30ea4a8` and Python 3.12.4.
  Migration `0011_provision_requests` preserves the requesting actor, original link, private receipt and observation.
  PostgreSQL restricts runtime updates to state and observation. Downgrade refuses to discard any request.
  - `make gate` passed 1,412 tests at 98.41% coverage. All 32 changed Python source files reached 100% line coverage.
  - The contract suite passed 217 tests on PostgreSQL 18.7 with `pg_trgm` 1.6 and pgvector 1.0.0.
    The integration suite passed all 47 tests with the [pinned companion](deploy/polaris/README.md) on PostgreSQL 18.6.
    The performance service images matched M14.2. The schema comparison and empty downgrade passed.
  - Memory and PostgreSQL tests covered competing workers, interruption before and after creation, stale links and revocation.
    A preliminary outage left the request pending. A revocation during inspection prevented creation.
    A conflict blocked adoption even with a matching marker. Inspection after dispatch could never repeat creation.
    The worker recorded a successful result once after revocation. The former caller lost access to it.
  - The live fixture denied delegation, refresh, deletion, grants and changes to siblings.
    A disabled worker preserved the request. A separate process created the approved child namespace.
    A lost Icechunk response and failed inspection required recovery after restart. Polaris received one create request.
    After relinking, a new request could not adopt the same registration. The original data stayed in place.
    A separate fixture identity received HTTP 400 for vending after a successful registration on a loopback S3 endpoint.
    The FILE warehouse had live tests. This trial did not issue cloud credentials or initialize an engine repository.
  - The API snapshot and generated types matched. All 65 previous paths and 73 schemas remained unchanged.
    The API added five paths. A combined deployment test read files despite a 503 from the metadata path.
    Both Compose checks, deployment rendering and documentation checks passed.
  - Web checks reported no errors or warnings. All 1,840 web unit tests passed.
    Chromium passed 269 tests including the Valkey restart scenario. Of these, 267 passed on the first run.
    The catalog schema and sign-in tests passed on retry after `net::ERR_NETWORK_CHANGED` errors.
    All affected browser tests passed again in a serial run without retries.
    The run skipped the optional Raw and visual checks. The separate Raw check passed.
    The Activity review inspected 13 captures at 390, 816 and 1440 pixels, including light, dark and forced colors.
    Long subjects and IDs wrapped. The current tab, focus ring and last row remained visible.
    The offline Svelte autofixer was unavailable. No Svelte component changed.
- Independent review on 2026-12-19 confirmed the final gate, coverage, schema comparison, downgrade and browser results.
  The reviewer repeated 97 provisioning tests, including three with the restricted Polaris service.
  A retry could not adopt an existing registration. A delayed match could not override conflicting evidence.

### Milestone 15 — Tools, clients and discovery

#### M15.1 Authorize direct tool access

- Dependencies: M14.2 and the identity and expiry decisions in §12. Use operator-prepared fixtures independently of M14.3.
- Scope: Map approved user and workload identities to Polaris privileges. Test initial issue, renewal and expiry on the intended provider.
  Keep the tool-to-storage path direct and the controller's metadata principal separate.
- Acceptance: Prove a native Iceberg commit and an Icechunk snapshot with authorized tools.
  A reader cannot write. Neither principal can access unauthorized siblings of either format.
  Check identity on issue and renewal, even when the caller retains its privileges.
  Recreate each target under the same name at the same location and at a different prefix. Exercise the original refresh URL.
  Block access through the old binding unless trusted evidence proves continuity. Disable access if reuse cannot be detected or prevented.
  Measure grant propagation and outstanding credential lifetime together. Meet the approved revocation bound.
  Handle disabled vending, empty credentials and failures without fallback to a broader principal.
- Verification: Add and run `uv run pytest tests/integration/test_polaris_access.py`. Record timings without credentials.
  Include both existing and fresh sessions, wrong scopes and revoked grants.
- Status: complete
- Verification (2026-12-19, working tree from `4c53dcf4` on `develop`).
  - The new broker import first failed. Direct role changes now block existing sessions and new requests.
    An independent review found that a waiting provisioner could block the catalog owner's revocation.
    PostgreSQL reproduced the deadlock. Taking the catalog lock first let the owner revoke access before dispatch.
  - A user and a workload used separate exact registration grants. The writer committed an Iceberg property through the native REST interface.
    Icechunk 2.2.2 and Zarr 3.4.0 wrote and read a snapshot with scoped storage credentials.
    Readers could not write. Neither principal could access adjacent targets.
    After each replacement, old and fresh sessions received 403 at the original refresh path.
    Tests covered the original prefix and a new prefix, disabled vending, empty credentials and upstream failures.
  - The three direct access checks passed on the M14 companion images with RustFS `df6c9c7205c6`.
    The broker denied renewal and fresh issue in 0.022 seconds. Storage denied Icechunk after 10.661 seconds and Iceberg after 11.724 seconds.
    Both times include the Huron grant change. Fresh authorized reads still succeeded.
    The 15-second bound applies only to this isolated provider and its 12-second lease policy.
  - PostgreSQL 18.7 with pgvector 1.0.0 and Valkey 8.1.13 passed 218 contract and 50 integration tests.
    The gate passed 1,467 tests at 98.45% line coverage. All changed source files had full line coverage.
    Compose, deployment, documentation, link and whitespace checks passed. No optional feature was skipped in the selected suites.

#### M15.2 Expose the hierarchy in the CLI and web

- Dependencies: M13.3 and M14.3. Direct tool credentials are independent of browsing.
- Scope: Update API contracts, CLI commands and help, generated web types, server actions, navigation, detail views and accessible error states.
  Respect the existing web session boundary. Reflect deployment capabilities, caller permissions and backend status separately.
- Acceptance: In all three deployments, browse and manage permitted records through the same API.
  Preserve deep links, original tags, conflict drafts, keyboard navigation and no-script paths.
  Check unbound, disabled, empty, pending, blocked and unavailable states. No browser request carries Polaris credentials.
- Verification: Run `uv run pytest tests/unit/cli tests/unit/api`, the generated contract checks and the full web gate in §10.
  Include role changes during navigation and cross-organization denial.
- Status: complete
- Verification (2026-12-19, M15.1 working tree from `4c53dcf4`).
  - The hierarchy endpoint first returned 404. The generated clients now show deployment features, caller authority and link status separately.
    A namespace lists local descriptions without contacting Polaris. A relationship requires two visible endpoints.
    PostgreSQL 18.7 and memory tests checked scope changes, hidden rows, original tags, page boundaries and empty results.
  - Independent review exposed missing CLI response tags, ambiguous backend selection on repeated creation, malformed paths and rounded asset metadata.
    Regression tests cover all four cases. The exact integer check used 9007199254740995.
    The CLI and API run passed 456 tests before the additional CLI checks. The final CLI run passed 204 tests.
  - The Python gate passed 1,494 tests at 98.96% line coverage. Changed source files had full line coverage.
    PostgreSQL with pgvector and Valkey passed 220 contract and 50 integration tests.
    The generated OpenAPI, web types, CLI reference, documentation and links passed their checks.
  - The web gate passed with zero diagnostics, 1,871 unit tests and 272 successful browser tests, including shared Valkey sessions.
    The sign-in trace showed a network change. Separate runs passed seeded sign-in and the optional Raw scenario without retries.
    The on-demand visual suite stayed off. Independent review covered 12 states at three widths, both themes and forced colors.
    It used local records, simulated remote metadata and a blocked conflict. The offline Svelte autofixer was unavailable.

#### M15.3 Keep discovery consistent with permissions

- Dependencies: M13.3 and M14.2.
- Scope: Extend the PostgreSQL discovery queries, indexing worker and results in both clients.
  Keep the authoritative query available when a projection lacks the revisions necessary to answer a request.
- Acceptance: Use the four records from M13.3 and a draft. Revoke access to the summary and draft while the index lags.
  A two-result page still fills from visible hits. Reject the old cursor and suppress hidden suggestions, edges and facet counts.
  Change a matching field away and back. Detect newly missing matches and compare both rebuilds against the authorized result.
- Verification: Extend and run `uv run pytest tests/contract/test_indexing.py tests/contract/test_search_upgrade.py tests/unit/api/test_management.py`.
  Check rebuilds and fallback without Solr. Include the web gate when clients change.
- Status: complete
- Verification (2026-12-19, M15.2 working tree from `4c53dcf4`).
  - The discovery tests first missed assets. The four descriptions and draft now exercise indexing lag, missing matches, access loss and a change away and back.
    Independent review verified full pages, hidden edges and suggestions, facet counts and cursor rejection against the same authority.
    Both rebuild paths agreed with the authorized results. PostgreSQL remains authoritative. No Solr service ran.
  - Review reproduced four deadlocks during a schema update. Repair, completion and both rebuilds now lock catalogs first.
    All four interleavings passed. The required discovery selection passed 35 tests.
    On 20,000 synthetic rows, median execution for a rare word fell from 11.705 to 0.646 ms over seven local trials.
    Median planning time changed from 5.587 to 6.653 ms. These are PostgreSQL measurements for one fixture.
  - PostgreSQL 18.7 with pgvector 1.0.0 passed the gate (1,518 tests, 99.37% coverage), 231 contract tests and 50 integration tests.
    Changed Python source files had full line coverage. The API snapshot, generated clients, documentation and link checks passed.
    Review corrected the index upgrade sequence and worker grants in the operator guidance.
  - With shared Valkey sessions, the web gate passed with zero diagnostics, 1,875 unit tests and 273 successful Chromium cases.
    Two network changes required retries. Both cases passed separately without retries. The two on-demand cases stayed off.
    Independent review checked search and quick matches at three widths in both themes and in forced colors.
    The offline Svelte autofixer remained unavailable.

### Milestone 16 — Release readiness

#### M16.1 Check the three deployments

- Dependencies: M15.1, M15.2 and M15.3 for the full controller release. Keep independent deployment profiles usable throughout.
- Scope: Align CI, configuration examples, release checks, rollback instructions and the operator and user guides.
  Preserve existing deployment and OpenShift capacity requirements. Check the previous M10.4–M10.7 coverage against current behavior.
- Acceptance: Run a clean startup, a populated application-schema upgrade, an application restart and a reversible configuration change per profile.
  Check readiness, degraded behavior, identity continuity, grant revocation, audit and secret handling.
  CI runs the complete gate and a nonempty integration suite. Replace the unused nightly unit marker with the actual unit test selection.
- Verification: Run §10 for all areas. Record evidence per profile, remaining deployment conditions and the tested recovery path in §13.
- Status: complete
- Verification (2026-12-19, M15.3 working tree from `4c53dcf4`).
  - Initial checks found that CI accepted an empty integration selection and the nightly job selected an unused marker.
    CI now runs the gate and integration checks with PostgreSQL 18, pgvector and a disposable Valkey primary.
    Both radon checks propagate command failures. The nightly job runs the unit tier.
  - Helm initially rejected the documented Polaris reader and accepted an inline credential.
    Independent review also reproduced four module overrides through the environment.
    The corrected chart rejects these overrides and keeps required reader Secret references in the API.
    The combined Podman and Swarm checks verified the same isolation.
  - Historical M10.4 coverage includes declaration reconciliation, stale startup, grant preservation and rollback.
    Explicit backend selection and server-side directory checks supersede the CLI mount logic in M10.5.
    Both Compose configurations and the Helm and Kustomize examples passed M10.6 configuration checks.
    The updated clients and guides cover M10.7 with current storage and asset actions.
  - Independent review verified the corrected configuration, test selections and [deployment evidence](#deployment-evidence-2026-12-19).
    The remaining site checks apply to the selected deployments.

### Local rollout baseline (2026-12-20)

These observations describe the last local inspection. Recheck them in M17 before changing the installation.

| Area | Recorded state | Remaining work |
| --- | --- | --- |
| Application | API and web images use revision `2fbff8c4`. The web entry point is `http://localhost:3000`. | Record immutable image IDs and repeat readiness checks. |
| Identity | Keycloak persists its state in PostgreSQL. Huron authenticates against `company` and uses `oidc_groups`. | Verify the intended user's company account and Huron identity. |
| Account issue | The last failed sign-in used a `karl` account in `master`. The company realm then had no users. | Recheck the current accounts before creating anything. |
| Local hierarchy | The Huron database contains the Constellation Insights organization. | Select and map the existing native catalogs explicitly. |
| Polaris | `polaris_enabled` is true. Readers and native bindings are absent. | Connect independently approved readers and bindings. |
| Storage | Existing Polaris registrations and RustFS storage remain in the earlier Kubernetes stack. | Verify compatibility, identity continuity and storage permissions. |
| Operations | The local Compose files are under ignored `.local/datalake/`. The original web deployment remains available. | Produce a versioned, secret-free procedure and check recovery. |
| Tools | The private broker requires direct grants. The installation has no provisioning worker or Polaris authorizer that consults Huron. | Qualify registration in M19 and group-based tool access in M20 independently. |

Keep the existing topology for this rollout. Database consolidation, NFS, Solr, Ossie and Airflow changes are outside its scope.
Use the [Polaris guide](deploy/polaris/README.md) for reader and worker grants. Its direct-account checks cover the M15.1 broker.
Use the [operator guide](docs/operator.md#promote-a-release) for release and recovery procedures.

**Release order.** Complete M17.1, M17.2 and the M18.1 pilot in order.
After the pilot, M18.2, M19.1 and M20.1 can proceed independently. Accept discovery with the M21.1 checks first.
M20 can use an operator-prepared disposable registration. Require M19.1 only if Huron creates it.
Repeat M21.1 when enabling registration or either data format. Keep any unqualified capability disabled.

### Milestone 17 — Establish the local baseline

#### M17.1 Inventory the target and verify recovery

- Dependencies: M16.1.
- Scope:
  - Identify the instance, Compose project, cluster, context and namespace. Compare the live inventory with the local baseline.
  - Record image IDs, database versions, owners, extensions, schema revisions, persistent volumes and the current authorization revision.
  - Inventory the actual Polaris realm, catalogs, ordered namespace components, registrations and Iceberg UUIDs.
  - Distinguish an Icechunk registration from an initialized repository. Record existing writers and who can transfer native grants.
  - Select the initial catalog and namespace subset for Constellation Insights. Reserve separate trial resources and storage prefixes.
  - Check the installed Polaris build, authentication mode, authorizer, Icechunk routes and RustFS credential settings.
    Identify current callers and service identities before proposing a change to Polaris.
  - Check connectivity from the API and future worker processes. Use HTTPS or a reviewed loopback route under the existing endpoint rules.
  - Save private backups of Huron, Keycloak and Polaris state, including roles and grants. Coordinate the storage recovery point.
  - Restore the backups in isolation. Preserve the existing services and volumes.
- Deliverables: Start `docs/deployment/local-polaris.md` with the inventory, selected scope, secret references and recovery evidence.
  Record the actual cluster and context. Keep credentials, database dumps and private locations outside version control.
- Acceptance: The selected native objects match the inventory. Restored accounts, grants, IDs and records match their source.
  The intended processes can reach the approved endpoints. The inventory identifies each unresolved compatibility or ownership condition.
- Verification: Compare inventories before and after inspection. Require HTTP 200 from `/readyz` and check capabilities after sign-in.
  Record exact versions, restored identities, application reconnects and a disposable write on the restored copy.
- Status: in progress.
- Execution (2026-12-21, `2fbff8c4`): Datalake runs in the `datalake-local` Compose project. Polaris runs in the `kind-lakehouse` cluster.
  The existing company account has the administrator groups. The API container cannot reach Polaris on its own loopback address.
  Keep registration and tool access off. See the [checkpoint record](docs/deployment/local-polaris.md).

#### M17.2 Verify company sign-in and application roles

- Dependencies: M17.1.
- Scope:
  - Verify the intended account in Keycloak `company`. Preserve the separate `master` administrator.
  - Create a missing company account only after checking the existing users. Complete the account's password and required actions.
  - Check the issuer, audience, allowed clients and `groups_pointer` in the existing `oidc_groups` configuration.
  - Check browser and CLI sign-in. Match the Huron account UUID to the verified company issuer and subject.
    The [exchange](src/huron/core/security/broker/exchange.py) uses a username in the Huron token's `sub` field.
  - Check the platform administrator, organization Reader and a user without grants. Preserve the current group assignments.
- Acceptance: The intended administrator can manage Constellation Insights. A reader cannot administer it.
  A user without grants can sign in but cannot discover protected records. Sign-out and a fresh sign-in work.
  An empty group array supplies no roles. Missing or malformed group evidence prevents sign-in.
  A restart preserves the intended account identity. Ubuntu account federation is not required.
- Verification: Record the browser and CLI outcomes without tokens or passwords. Recheck changed group membership after a fresh sign-in.
- Status: in progress (isolated work only).
- Execution (2026-12-21, working tree from `2fbff8c4`): The existing company account needs no new membership. An isolated Keycloak trial verified three distinct roles, account UUIDs, sign-in and sign-out. Live role-separated sessions remain unverified.

### Milestone 18 — Connect existing Polaris metadata

#### M18.1 Adopt one catalog through a restricted reader

- Dependencies: M17.1 and M17.2.
- First check: Reproduce the [current reservation behavior](tests/unit/api/test_provisioning.py) with Polaris enabled and the worker stopped.
  Change the test to require rejection by default for an authorized administrator with a current binding tag.
- Scope:
  - Add `polaris_provisioning_enabled` to [API settings](src/huron/applications/api/settings.py) and the backend configuration.
    Read `HURON_POLARIS_PROVISIONING_ENABLED` in the [worker](src/huron/applications/polaris/worker.py). Apply both switches on each process.
  - Enforce the switch in [provisioning](src/huron/core/lake/provision/operations.py). Preserve claims, pending work and the current authority checks.
    Return 409 for an otherwise valid create, retry or cancellation while disabled. Keep authorized list and status reads available.
  - Update the [hierarchy response](src/huron/applications/api/routes/v1/endpoints/bindings.py), CLI, web, configuration examples and deployment templates.
    Keep enabled features distinct from user privileges. Require explicit opt-in in fixtures that exercise registration.
  - Stop old workers and drain older API replicas before relying on the switch. Keep worker credentials outside the API.
  - Create only the missing local catalog and namespaces. Select `polaris` explicitly where creation must skip filesystem work.
  - Link the catalog before its namespaces. Read each child tag after linking its parent. Preserve ordered native components.
    Skip exact matches on repeated setup. Stop on a changed ID, parent, target or revision.
  - Approve native identities independently of those claims. Preserve individual Iceberg UUIDs and Icechunk grant continuity.
  - Create one metadata principal per approved catalog. Add a separate detail role for each nested namespace.
  - Grant reads on individual registrations. Keep creation, deletion, data access, credential vending and delegation outside the reader.
  - Configure `polaris_readers` with reviewed local IDs and secret references. Keep the reader secret on the API server.
- Acceptance: The API, CLI and web show the approved native namespace and details with provisioning off.
  Rejected requests create no reservation or success audit. A disabled worker makes no remote call, including for earlier requests.
  Unapproved siblings and inaccessible details remain hidden. Responses and browser traffic contain no native credentials or storage locations.
  Existing registrations and stored objects remain unchanged. A remote failure leaves local metadata available.
- Verification: Test both switches in all four combinations, including omitted provisioning settings on upgrade.
  Check [worker behavior](tests/contract/test_polaris_worker.py), [client controls](web/src/lib/server/hierarchy.test.ts) and [deployment overrides](scripts/check_deployments.py).
  Run the disposable [metadata checks](tests/integration/test_polaris_metadata.py) before the target smoke checks.
  Test stale bindings and replacement objects on disposable registrations. Require a new approval after replacement.
  Apply the M17.2 role checks to the pilot before expanding the scope or starting optional work.
- Status: in progress (isolated work only).
- Execution (2026-12-21, working tree from `2fbff8c4`): An administrator previously received 202 with discovery alone. The API now returns 409 in that case. The worker, CLI, web and deployment templates use the separate switch. Independent review found no remaining switch issue. Live reader approval and routing remain open.

#### M18.2 Complete the selected discovery scope

- Dependencies: M18.1.
- Scope:
  - Repeat the reviewed mapping for the selected catalogs and namespaces. Record excluded objects and the reason for each exclusion.
  - Add local asset descriptions where useful. Use explicit schema versions, opaque references and the current namespace binding revision.
  - Keep native objects, local descriptions and scientific relationships distinct. An asset description does not grant data access.
  - Compare the [reader limits](deploy/polaris/README.md#native-metadata) with the inventory. Include unapproved siblings in the native scan budget.
    Check single-use cursors, expiry and process restart. Record exclusions when the service cannot complete a listing.
- Acceptance: Approved Icechunk repositories and available Iceberg tables appear consistently in both clients.
  Local asset search follows current Huron permissions. Hidden objects do not contribute names, details or counts.
  Empty, disabled, unlinked and unavailable states remain distinct. The selected objects retain their original native identities.
- Verification: Compare the selected inventory with API, CLI and browser results for all three account roles from M17.2.
  Run the M21.1 recovery checks for the read-only stage before declaring it operational.
- Status: in progress (isolated work only).
- Execution (2026-12-21, working tree from `2fbff8c4`): The disposable pilot showed approved Icechunk and Iceberg objects in both clients. It hid unapproved siblings. The 22 live registrations remain outside the trial.

### Milestone 19 — Enable controlled registration

#### M19.1 Check current authority and operate the provisioning worker

- Dependencies: M18.1. This capability is separate from adoption and read-only discovery.
- First check: Pause a pending group request during remote inspection. Advance the clock to its deadline with all grants unchanged.
  Require cancellation before dispatch and zero remote creates.
- Scope:
  - Carry verified `claims.exp` from [authentication](src/huron/applications/api/authorization/actors.py) into the durable group request.
    Refuse client-supplied deadlines. Keep tokens out of storage, responses and logs.
  - Add a migration from the actual head, the [intent field](src/huron/core/lake/provision/models.py) and [both store adapters](src/huron/core/metastore/provision/store.py).
    Preserve historical rows and receipts. Leave unknown deadlines absent. Stop older workers before upgrade or rollback.
  - In the [worker](src/huron/core/lake/provision/worker.py), apply §6.2 before inspection and at the final dispatch decision.
    Recheck the original actor, current grants, active policy, target, revisions and evidence deadline under the existing locks.
    Keep external I/O outside the transaction. Never extend a deadline on restart or retry.
  - Reserve an exclusive native subtree for new resources. Check which other principals can mutate it.
  - Prepare a separate worker principal and process using the [provisioning procedure](deploy/polaris/README.md#hierarchy-requests).
  - Record each exact parent ID, binding fingerprint, kind, name and required storage location in a private operator approval.
  - Review outstanding requests. Enable provisioning explicitly on the API and worker for the trial.
    Submit one namespace request and one Icechunk registration request on disposable resources.
  - Inspect the durable result before independently approving its binding and reader access.
  - Document the command for one request, worker restart and uncertain-result recovery. Keep worker credentials outside the API and web.
- Acceptance: The worker creates only the approved child. Revocation before dispatch or missing or expired group evidence cancels pending work.
  After committed dispatch, preserve receipt-based inspection even if authority expires. Hide results from callers who lose access.
  A lost response requires inspection of the original operation. Recovery never repeats creation. Keep uncertain reservations.
  The result identifies a registration only. It does not claim that an Icechunk engine initialized the repository.
- Verification: Extend [store tests](tests/contract/test_provision_store.py) and [dispatch tests](tests/contract/test_provision.py).
  Cover populated upgrades, missing deadlines, equality, lock waits, restart and revocation on both sides of dispatch.
  Check `directory` and `internal` compatibility. Run [provisioning checks](tests/integration/test_polaris_provisioning.py) in isolation.
  Check both disposable target requests, suspension, restart and unchanged preexisting registrations on the local installation.
- Status: in progress (isolated work only).
- Execution (2026-12-21, working tree from `2fbff8c4`): Migration `0013_provision_group_deadline` preserves existing work. The worker now rolls back a late dispatch and its audit event together. Review reproduced waits on the request and audit tables. Both cases and a competing dispatch now pass. Live registration stays off.

### Milestone 20 — Authorize Polaris tools through Huron

#### M20.1 Define the authorization contract and implement the role checks

- Dependencies: M17.2 and M18.1. Keep `oidc_groups` and existing group assignments throughout.
- First check: Use the same authenticated Reader for discovery and a native read. A write must fail.
  Remove the last applicable Huron grant. Repeat both reads with the original token.
- Scope:
  - Map verified group claims to current [Huron privileges](src/huron/core/security/rbac/authorize.py) for the operations in §3.
    Review which groups gain access to data in existing and future catalogs. Keep inactive grants inactive.
  - Define a private, versioned decision contract with an authenticated Polaris service and independently verifiable caller evidence.
    Specify issuer, audience, allowed clients, subject, expiry, group deadline, policy, transport and key rotation.
  - Bind each request to its action, service deployment, realm, catalog, ordered namespace components and resolved resource identity.
    Include the format, registration name and access mode where applicable. Map service identity to deployment on the server.
  - Add a reverse lookup to the [binding port](src/huron/core/lake/bindings/models.py) and [both stores](src/huron/core/metastore/bindings/store.py).
    Resolve one current Huron resource. Compare the reviewed registration, binding and parent revisions with the current mapping.
    Keep registration evidence separate from user assignments. Reject ambiguity, missing evidence and replacements.
  - Prove how to enroll and check the original Icechunk identity. Pin each Iceberg table UUID. Require an exclusive storage prefix.
    A matching name, path or location cannot prove identity. Leave unsupported formats disabled.
- Acceptance: Reader access covers discovery and reads. Contributor adds writes. Preserve administrator inheritance within scope.
  Missing or malformed group claims fail authentication. Empty membership gives no role. A direct grant alone gives no access here.
  Removing one of several grants preserves other valid authority. Removing the last one denies the next decision.
- Verification: Add domain tests and shared memory and PostgreSQL contracts for the lookup and role matrix.
  Exercise two catalogs in one organization, a second organization, stale policy, relinking, replacement and revocation.
  Record the private contract and test cases for both implementations. Require evidence from the actual fork before choosing an identity field.
- Status: in progress (isolated work only).
- Execution (2026-12-21, working tree from `2fbff8c4`): The [decision contract](deploy/polaris/decisions.md) uses current Huron roles and ordered binding lookup in both stores. Review identified a repeated exchange and a database isolation default that could extend access. Both regression checks now pass.

#### M20.2 Connect the Polaris authorizer to Huron

- Dependencies: M20.1. Use isolated services and explicitly selected disposable registrations. Keep normal issuance off.
- First check: With an authenticated tool and a valid registration, interrupt the Huron decision service.
  Require Polaris to withhold credentials on initial issue and renewal.
- Scope:
  - Implement the private Huron endpoint and a `PolarisAuthorizer` adapter in the Polaris fork.
    Check service identity and original caller evidence for every request. Never accept caller-supplied roles or group headers as proof.
  - Use the M20.1 contract and fresh authorization for every native operation. Deny unknown actions and unexpected targets.
    Keep the decision local to Huron's store. Return only the decision and safe correlation information.
  - Preserve the restricted M18 reader, M19 worker and unrelated callers when selecting the service-wide authorizer.
    Test the installed realm's authentication settings. Keep user requests separate from service principal privileges.
  - Check the original resolved registration before vending and again before credential delivery.
    Extend both issue and refresh paths where the authorizer runs only before generation.
    Validate the prefix, operation, lifetime and current Huron decision. Discard a result if authority or identity changed.
  - Keep the private endpoint outside the browser and public metadata routes. Never send Huron storage credentials.
    Audit actor ID, action, scope, outcome and correlation ID without tokens, raw claims or private locations.
  - Document the service configuration, rollout, suspension and rollback in both repositories.
- Acceptance: A Keycloak-authenticated tool obtains only the requested permitted access. A Reader never receives write credentials.
  Deny stale or expired evidence, wrong audiences, disallowed clients and substitutions of caller or resource.
  A timeout, malformed answer or outage prevents issue and renewal. No cached or broader fallback can grant access.
  Revocation during credential generation prevents delivery. Exact service restrictions survive the authorizer change.
- Verification: Add authenticated integration tests in `tests/integration/test_polaris_authorization.py` and corresponding tests in the fork.
  Exercise real sign-in, callbacks, denied calls, key rotation, concurrent revocation and service restart.
  Run §10 and the fork's applicable checks. Record both source revisions and image IDs.
  A test that constructs an actor directly cannot prove authentication.
- Status: in progress (isolated work only).
- Execution (2026-12-21, working tree from `2fbff8c4`): The private Huron listener and opt-in Icechunk adapter passed an isolated Keycloak trial. Huron outages prevented issue and renewal. The installed Polaris service has not changed.

#### M20.3 Qualify native data access and credential renewal

- Dependencies: M20.2. Include M19.1 when Huron creates the trial registration.
- First check: Establish whether the installed Icechunk and Zarr runtime can replace credentials during an operation.
  Use a separate engine environment and exclusive disposable objects on the target provider.
- Scope:
  - Inspect existing repositories first. Initialize only a new trial prefix with an authorized writer.
    Write a deterministic array across multiple chunks and commit a snapshot.
    Compare values and snapshot ID from a fresh Reader process.
  - Exercise at least two renewals during one operation. Check expiry during I/O, denial of reader writes and isolation from adjacent prefixes.
    Replace disposable registrations at the same and a different prefix. Deny old approvals on issue and renewal.
  - Remove the last effective Huron group grant immediately after renewal. Measure the full interval to storage denial.
    Record last success, first denial and a working control read on the same object. Test LDAP membership removal separately.
  - For selected Iceberg access, check reads, refresh paths and a native commit on a disposable table.
    Check the original UUID and write locations. Require current Huron authority for the commit.
  - After qualification, pause writes, dispatch and issuance. Reconcile pending work. Check for drift since rehearsal.
    Deploy the tested authorizer and Huron service with the existing group policy. Activate only qualified formats and scopes.
    Repeat sign-in, metadata, service isolation, native operations and denied cases before reopening writes.
- Acceptance: Array values and snapshot identity persist. Renewal preserves the authenticated account and exact registration.
  Each lease lasts at most 12 seconds. Storage denies access within 15 seconds of committed Huron revocation, including propagation.
  Fresh claims reflect membership changes. Expired evidence cannot authorize renewal. Report remaining lease time separately.
  Keep issuance disabled if renewal, isolation, identity or the measured bound fails.
  After activation failure, stop issuance, drain leases and restore the last verified configuration. Retest discovery and any enabled registration.
- Verification: Extend the [engine helper](tests/support/polaris_icechunk.py) and run the authenticated M20.2 tests against the installed versions.
  Run the [broker regression checks](tests/integration/test_polaris_access.py) separately with the required optional services.
  Neither broker results nor skipped tests establish acceptance for the new path. Record timings without credential material.
- Status: in progress (isolated work only).
- Execution (2026-12-21, working tree from `2fbff8c4`): The [provider trial](tests/integration/test_polaris_adapter.py) used tokens from an isolated Keycloak `company` realm. Separate clients handled metadata and tool access. The trial verified an array snapshot through three renewals. Keep both formats disabled on the installed service.

### Milestone 21 — Verify operation and recovery

#### M21.1 Publish and exercise the deployment procedure

- Dependencies: M18.2 for the read-only checkpoint. Include M19.1 and M20.3 when enabling those capabilities.
  M18.2 uses this task's checks without depending on its final completion.
- Scope:
  - Maintain the versioned `docs/deployment/local-polaris.md` started in M17.1.
  - Add reusable, secret-free deployment inputs and checked commands. Keep machine-specific inventory and private files clearly identified.
  - Check that repeated setup preserves identities and produces no duplicate hierarchy, bindings or grants.
  - Recreate application containers with the same persistent volumes. Repeat sign-in, approved reads and enabled tool operations.
  - Test reader interruption, module disablement and recovery. Preserve local metadata and native claims throughout.
  - Suspend provisioning independently. Check that no request dispatches. Recover earlier dispatches by inspection.
    When tool access is active, interrupt Huron authorization. Require denial of new leases and renewals until recovery.
  - Capture a new inventory and coordinated private backups for each checkpoint. Restore in isolation.
    Compare accounts, grants, bindings, deadlines, receipts, revisions and audit history with that checkpoint.
  - Compare native registrations, Iceberg UUIDs, Icechunk snapshot IDs and representative stored values before and after recovery.
    Use a storage owner for checks outside Huron's enabled scope. Keep storage privileges out of the metadata reader.
  - State whether recovery retains the original warehouse. Storage-loss recovery requires a separate warehouse backup and restore trial.
  - Check the existing web-selector rollback. Document that it changes the entry point but does not undo metadata or native writes.
  - Before any recovery switch, stop writes, worker dispatch and issuance. Drain leases and reconcile pending requests and later revocations.
- Acceptance: Another operator can repeat the documented deployment from its recorded inputs.
  Restart and recovery preserve the reviewed identities, permissions and checked native data within the recorded recovery boundary.
  Replacement secrets never appear in repository evidence.
  Each capability has its own result: read-only discovery, registration, Icechunk data access and selected Iceberg tool access.
  A deferred capability remains explicitly disabled. Its absence cannot count as a successful test.
- Verification: Run the applicable §10 checks and target smoke checks. Record image IDs, commands, results, skips and recovery limits in §13.
  Require independent review of the final evidence. Repeat this checkpoint after each later capability becomes active.
- Status: in progress (isolated work only).
- Execution (2026-12-21, working tree from `2fbff8c4`): The [site procedure](docs/deployment/local-polaris.md) records the isolated logical restores. Coordinated warehouse checks, application reconnection and the live selector exercise remain open.

### Historical milestones M0–M10

These entries preserve the earlier implementation record. No step here is eligible for execution.
The four unfinished entries retain their recorded status. Their current disposition is as follows.

| Earlier task | Disposition |
| --- | --- |
| M10.4 | Keep existing declarations and grants. M12.3 covers stale startup and rollback. |
| M10.5 | Retire CLI root selection and mount checks. M13.1 covers explicit filesystem dispatch. |
| M10.6 | Keep the existing configuration and deployment assets. M11.2 and M16.1 check the current platforms. |
| M10.7 | Retire legacy CLI mount hints. M15.2 and M16.1 cover current clients and documentation. |

<details>
<summary>Original milestone specifications and recorded statuses</summary>

| Milestone | Delivers | Depends on |
| --- | --- | --- |
| M0 Repository | Branch, scaffold, tooling, gate, CI, agent instructions | — |
| M1 Foundations | `huron.pkg`, `huron.schema` | M0 |
| M2 Security | RBAC model, Huron tokens, company-token exchange, fakes | M1 |
| M3 Domain | `core.lake` over in-memory stores, store contract suite | M2 |
| M4 PostgreSQL | Migration `0001_huron`, asyncpg adapters, contract suite on Postgres | M3 |
| M5 API | FastAPI service, every route in section 8, dev stack, integration tier | M4 |
| M6 CLI foundation | Login, state, output, client, browsing and administration verbs (no disk) | M5 |
| M7 Storage | `core.storage`, root marker, directory creation and ACLs from the CLI | M6 |
| M8 Collections in the CLI | Walkthrough, create and activate, checkout, stage, push, metadata publish, delete | M7 |
| M9 Check and ACL repair | `huron check`, `huron acl apply` | M8 |
| M10 Release | Deployment manifests, operator and user docs, end-to-end test, merge; declared organizations with per-organization roots, the configuration file and the Helm chart (amendment 2026-10-31) | M9 |

### Milestone 0 — Repository

#### M0.1 Branch, wipe and scaffold

- Intent: start from an empty tree on branch `fresh-start`, keeping only the agent tooling, and lay down
  the Python project.
- Create:
  - Branch `fresh-start` from `main`. Remove every tracked path except `.agents/`, `.claude/`,
    `.opencode/`, `skills-lock.json`, `opencode.json`, `.gitignore`, `.pre-commit-config.yaml`,
    `.python-version`.
  - `pyproject.toml`: project `huron` 1.0.0a0, Python `>=3.12`, hatchling, `packages = ["src/huron"]`,
    console script `huron = "huron.applications.cli.main:main"`. Runtime dependencies: `fastapi`,
    `uvicorn[standard]`, `pydantic>=2`, `pydantic-settings>=2`, `sqlalchemy>=2`, `asyncpg`, `alembic`,
    `httpx`, `pyjwt[crypto]`, `jsonschema[format-nongpl]`, `google-re2`, `rfc8785`, `structlog`,
    `typer`, `rich`, `questionary`, `pyyaml`, `uuid-utils`. Dev group: `ruff`, `mypy`, `ty`,
    `import-linter`, `pytest`, `pytest-asyncio`, `pytest-cov`, `hypothesis`, `testcontainers[postgres]`,
    `respx`, `radon`, `complexipy`, `types-jsonschema`, `types-pyyaml`. Tool configuration: ruff
    (line length 100; select `E F I N UP B SIM TCH RUF FAST`), mypy strict with `plugins =
    ["pydantic.mypy"]`, ty, pytest (`asyncio_mode = "auto"`, markers `contract`, `integration`, `acl`), coverage (`fail_under = 90`, source `src/huron`), import-linter (`root_package = "huron"`,
    contracts added by M1 onward).
  - `uv.lock` from `uv lock`.
  - `src/huron/__init__.py` with `__version__`.
  - `README.md`: what Huron is in three paragraphs, the quick start (`uv sync`, `make up`,
    `make migrate`, `make api`, `huron login`), and links to `docs/`.
  - `Makefile` targets: `help`, `up`, `down`, `migrate`, `api`, `test`, `test-contract`,
    `test-integration`, `lint`, `gate` (section 10 in order), `openapi`, `docs-check`.
  - `.github/workflows/ci.yml`: job `gate` (ubuntu, `uv sync`, `make gate`), job `contract`
    (`uv run pytest -m contract` with Docker), job `integration` (`uv run pytest -m integration`).
  - `tests/__init__.py`, `tests/conftest.py`, `tests/unit/__init__.py`, `tests/support/__init__.py`,
    and `tests/unit/test_version.py` asserting `huron.__version__` matches `pyproject.toml`, so the gate
    has one test to run from the start.
- Acceptance: `uv sync` succeeds; `uv run python -c "import huron"` prints nothing; `make gate` passes on
  the scaffold.
- Verification: `make gate`; `git status --porcelain` is empty after the commit; `git ls-files | wc -l`
  is below 400 (the skills dominate).
- Dependencies: none.
- Recorded status: complete

#### M0.2 Conventions test and agent instructions

- Intent: make D-24 and D-25 mechanical, and point the agent tooling at this plan.
- Create:
  - `tests/unit/test_conventions.py`: walks `src/` and `tests/`; fails on directories containing `_`
    (except `__pycache__`), on directories named `_impl`, `internal`, `private`; parses every `.py` with
    `ast` and fails when a top-level `FunctionDef`, `AsyncFunctionDef` or `ClassDef` whose name starts
    with `_` precedes one that does not. Dunder names (`__all__`, `__version__`) are ignored.
  - `AGENTS.md`: the layout (section 4.2), the dependency graph (4.3), the code conventions (4.4), the
    gate (10), the testing standard, and "the implementation plan is `IMPLEMENTATION_PLAN.md`; its
    sections 3–9 are binding".
  - `CLAUDE.md`: a short pointer to `AGENTS.md` and to the skills in `.claude/skills/` by area
    (`fastapi` for `applications/api`, `oop-design` for `core`, `postgresql-table-design` for
    `core/metastore` and `migrations`).
  - Update the gate list inside `.claude/commands/implement-markdown.md` and
    `.opencode/commands/implement-markdown.md` to section 10's commands, replacing references to scripts
    that do not exist in this repository.
  - `IMPLEMENTATION_PLAN.md`: this document, committed at the repository root.
- Acceptance: the conventions test passes on the scaffold and fails on a fixture tree (tested with
  `tmp_path`) containing `a_b/` and a module with a private function before a public one.
- Verification: `make gate`.
- Dependencies: M0.1.
- Recorded status: complete

#### M0.3 Development stack

- Intent: a local PostgreSQL and a local OIDC provider for `make up`, validated without starting them.
- Create:
  - `docker-compose.yml`: `postgres` (`postgres:18`, database `huron`, healthcheck), `keycloak`
    (`quay.io/keycloak/keycloak`, `start-dev --import-realm`, realm file mounted), both with named
    volumes. The `api` and `groups` services arrive in M5.5 behind the `app` profile.
  - `scripts/keycloak/company-realm.json`: realm `company`, public client `huron-cli` with the device
    grant and `http://127.0.0.1:*` loopback redirects enabled, users `alice` (platform admin), `bob`
    (org admin), `carol` (catalog admin), `dave` (contributor), `erin` (reader), password `password`.
  - `dev.env`: `HURON_DATABASE_URL`, `HURON_ISSUER`, `HURON_COMPANY_ISSUER`, `HURON_COMPANY_AUDIENCE`,
    `HURON_GROUP_DIRECTORY_URL`, `HURON_PLATFORM_ADMIN_GROUP=huron-platform-admins`,
    `HURON_INSTANCE_ID` (a fixed UUID), `HURON_API_URL=http://127.0.0.1:8080`.
  - `scripts/check-stack.sh`: probes Postgres and the Keycloak realm; `make up` runs it.
  - `alembic.ini` pointing at `migrations/` with `sqlalchemy.url` read from `HURON_DATABASE_URL`.
- Acceptance: `docker compose config --quiet` passes; `bash -n scripts/check-stack.sh` passes.
- Verification: `make gate`; the two commands above.
- Dependencies: M0.1.
- Recorded status: complete

### Milestone 1 — Foundations

#### M1.1 `huron.pkg`: errors, paging, canonical, identifiers, clock, hashing

- Intent: the generic pieces every other package uses, with no Huron vocabulary in them.
- Create:
  - `src/huron/pkg/errors.py`: `ErrorCode(code, status, title)` frozen value; `ErrorCodes` registry
    (`register(code)` refuses duplicates, `all()` sorted); `HuronError(code, message, context)` with
    `problem(instance)` rendering the RFC 9457 document; `Forbidden`, `NotFound`, `Conflict`,
    `Invalid`, `Unavailable` base classes bound to the generic codes `FORBIDDEN`, `NOT_FOUND`,
    `STATE_CONFLICT`, `REQUEST_INVALID`, `DEPENDENCY_UNAVAILABLE`.
  - `src/huron/pkg/paging.py`: `Cursor` (opaque, base64url of a JSON tuple with a version byte),
    `Page[T](items, next_cursor)`, `clamp_limit(value, default=100, maximum=500)`, `InvalidCursor`
    (`INVALID_CURSOR`, 400).
  - `src/huron/pkg/canonical.py`: `canonical_bytes(document)`, `document_sha256`. RFC 8785 bytes, except
    that integers past the I-JSON range (2^53) are written with their exact digits rather than refused
    (jsonb answers a float such as `-1e31` as an integer); strings and floats go through `rfc8785`.
    NaN, infinity, non-string keys and lone surrogates raise `NotCanonicalizable`, which metadata and
    schema checks report as 422 `METADATA_INVALID` / `SCHEMA_INVALID` with rule `json`.
  - `src/huron/pkg/identifiers.py`: `new_id()` UUIDv7 as `uuid.UUID`, `parse_id(text)`.
  - `src/huron/pkg/clock.py`: `Clock` protocol (`now() -> datetime` aware UTC), `SystemClock`,
    `FrozenClock(at)` with `advance`.
  - `src/huron/pkg/hashing.py`: `sha256_copy(src: BinaryIO, dst: BinaryIO, chunk=8 MiB) ->
    (size, hexdigest)`, `sha256_file(path)`.
  - Tests under `tests/unit/pkg/` for each module, including Hypothesis round trips for cursors.
  - import-linter contract 1 (section 4.3).
- Acceptance: `canonical_bytes` is byte-identical under key reordering; a cursor from a newer version byte
  raises `InvalidCursor`; `sha256_copy` on an empty stream returns `(0, <sha256 of empty>)`.
- Verification: `make gate`; `uv run lint-imports` reports 1 contract kept.
- Dependencies: M0.2.
- Recorded status: complete

#### M1.2 `huron.pkg.fs`: POSIX operations and ACLs

- Intent: the only place that touches the filesystem or runs `setfacl`, so storage code above it is
  testable with a fake.
- Create:
  - `src/huron/pkg/fs/posix.py`: `make_dir(path, mode)` (idempotent, applies `chmod` when the mode
    differs, never follows symlinks), `atomic_copy(src, dest, *, part_suffix) -> (size, sha256)`
    (section 6.3 steps 3–4), `remove_file`, `remove_empty_dir`, `walk(path) -> Iterator[Entry]` with
    `Entry(rel_path, kind, size, mtime_ns, is_symlink)` sorted by name, `stat(path) -> Stamp(size,
    mtime_ns)`, `is_mount_or_dir(path)`.
  - `src/huron/pkg/fs/acl.py`: `AclEntry(tag: 'user'|'group'|'other'|'mask', qualifier: str | None,
    perms: str)` and `Acl(access: frozenset[AclEntry], default: frozenset[AclEntry])`; `read_acl(path)`
    parsing `getfacl -pE` output; `write_acl(path, acl)` running `setfacl --set-file=-` with the entries
    rendered in getfacl syntax, including the base `user::`, `group::` and `other::` entries derived from
    the directory mode, so one call replaces the whole access and default ACL deterministically; `acl_supported(path)` →
    bool by probing `getfacl`; `AclError` (`ACL_FAILED`, 500) carrying the command's stderr. Commands run
    through an injectable `Runner` protocol (`run(argv, input) -> (returncode, stdout, stderr)`), default
    `subprocess.run`.
  - Tests: `tests/unit/pkg/test_posix.py` on `tmp_path` (atomic copy leaves no part file on failure,
    skips when sizes and hash match, preserves an existing file on a failed copy); `tests/unit/pkg/
    test_acl.py` parses recorded `getfacl` output and renders `setfacl` input through a `FakeRunner`;
    `tests/acl/test_acl_real.py` marked `acl`, skipped unless `acl_supported(tmp_path)`, applies a plan
    and reads it back.
- Acceptance: `read_acl(write_acl(x))` round-trips entries ignoring the mask; a `Runner` returning
  non-zero raises `AclError` with the stderr text.
- Verification: `make gate`; `uv run pytest -m acl` on Linux with `acl` installed passes or is skipped
  with the reason printed.
- Dependencies: M1.1.
- Recorded status: complete

#### M1.3 `huron.schema.naming`

- Intent: one implementation of D-4 and the relative-path rule, proven by properties.
- Create:
  - `src/huron/schema/naming.py`: `check_segment`, `parse_identifier`, `Identifier(catalog,
    namespace_path: tuple[str, ...], name: str | None)` with `str()` rendering and `parent`,
    `check_rel_path`, `rel_path_key`, `part_name`, `NamingError(rule, value)` (`NAME_INVALID`, 422),
    `RelPathError(rule, value)` (`REQUEST_INVALID`, 422), constants `SEGMENT_MAX_BYTES = 63`,
    `IDENTIFIER_MAX_BYTES = 255`, `REL_PATH_MAX_BYTES = 1024`, `REL_PATH_SEGMENT_MAX_BYTES = 255`,
    `RESERVED_SEGMENTS`.
  - `tests/unit/schema/test_naming.py` with Hypothesis strategies in `tests/support/naming.py`: valid
    segments round-trip; every mutation (upper case, leading hyphen, 64 bytes, a dot, NFD form, a
    reserved word) is refused with the expected rule; `rel_path_key` is case-insensitive and
    NFC-stable; `metadata.json` at the root is reserved but `sub/metadata.json` is not.
  - import-linter contract 2.
- Verification: `make gate`.
- Dependencies: M1.1.
- Recorded status: complete

#### M1.4 `huron.schema`: documents, validator and composition

- Intent: the metadata schema machinery of section 5.5 without any persistence.
- Create:
  - `src/huron/schema/documents/schema-document-v1.json`: the allowed JSON Schema subset, itself a JSON
    Schema.
  - `src/huron/schema/documents/huron-base-v1.json`: the platform base schema of section 5.5.
  - `src/huron/schema/documents/commit-request-v1.json`: the commit body of section 5.4.
  - `src/huron/schema/loader.py`: `load_document(name)` cached; `DOCUMENTS` registry.
  - `src/huron/schema/validator.py`: `Validator.for_document(document)` compiling a 2020-12 validator
    with an RE2 `pattern` checker and the four formats; `validate(instance) -> list[Problem]` with
    `Problem(path, message, rule)`; `check_schema_document(document)` validating against
    `schema-document-v1.json` and additionally compiling every `pattern` with RE2 (`SchemaInvalid`,
    `SCHEMA_INVALID`, 422).
  - `src/huron/schema/composition.py`: `compose(parent, child) -> document` (D-13; `SchemaIncompatible`,
    `SCHEMA_INCOMPATIBLE`, 422), `resolve_chain(documents: Sequence[document])`.
  - Tests: `tests/unit/schema/test_validator.py` (each allowed keyword accepted, each disallowed one
    refused, a catastrophic regex compiles under RE2 and validates in bounded time),
    `tests/unit/schema/test_composition.py` (Hypothesis: composing with an empty child is identity;
    `required` grows monotonically; changing a required property's type is refused),
    `tests/unit/schema/test_documents.py` (every document in `documents/` passes `check_schema`).
- Verification: `make gate`.
- Dependencies: M1.3.
- Recorded status: complete

### Milestone 2 — Security

#### M2.1 RBAC: roles, privileges, grants and the authorizer

- Intent: section 5.2 as pure code over a grants port.
- Create:
  - `src/huron/core/security/rbac/privileges.py`: `Privilege` enum with every name in section 5.2.
  - `src/huron/core/security/rbac/roles.py`: `Role` enum (`platform_admin`, `org_admin`,
    `catalog_admin`, `contributor`, `reader`), `ROLE_PRIVILEGES: Mapping[Role, frozenset[Privilege]]`,
    `scope_type_of(role)` (since 2026-10-31 `scope_types_of(role)`, a set: the catalog roles also
    hold at organization scope, D-28).
  - `src/huron/core/security/rbac/grants.py`: `Scope(type, id | None)` with `PLATFORM`, `organization(id)`,
    `catalog(id)` constructors; `Grant(scope, role, ldap_group)`; `check_grant(grant)` refusing a
    role at the wrong scope type (`GrantInvalid`, `REQUEST_INVALID`).
  - `src/huron/core/security/rbac/ports.py`: `GrantReader` protocol (`roles_for_groups(groups) ->
    Sequence[(Scope, Role)]`, `groups_for_scope(scope) -> Mapping[Role, Sequence[str]]`,
    `enclosing(scope) -> Sequence[Scope]` resolved by the adapter from catalog → organization).
  - `src/huron/core/security/rbac/actor.py`: `Actor(subject, display_name, groups: frozenset[str])`.
  - `src/huron/core/security/rbac/authorize.py`: `Authorizer(grants)` with `roles_for(actor)`,
    `holds(actor, privilege, scope)`, `require(actor, privilege, scope)` raising `Forbidden`,
    `can_see_organization`, `can_see_catalog`, `effective_groups(catalog_scope)` returning the section
    6.2 mapping with platform and organization groups included.
  - `src/huron/core/security/rbac/__init__.py` exporting the above.
  - `tests/unit/security/test_rbac.py` over an in-test `FakeGrantReader`: the privilege table is exactly
    section 5.2 (a parametrized test per cell); a contributor on catalog A holds nothing on catalog B;
    org admin encloses catalogs; platform encloses everything; unknown groups grant nothing; a stale
    role in a token grants nothing because roles come only from grants.
  - import-linter contract 3.
- Verification: `make gate`.
- Dependencies: M1.4.
- Recorded status: complete

#### M2.2 Huron tokens: key ring, issuer, verifier, JWKS and discovery

- Intent: the Huron-signed JWT and what other systems need to verify it.
- Create:
  - `src/huron/core/security/broker/keys.py`: `SigningKey(kid, private_pem, public_jwk, created_at,
    retired_at)`, `generate_key(clock)` (ES256, `kid` = first 16 hex of the public JWK thumbprint),
    `KeyRing(keys)` with `current`, `verification_keys` (current plus retired keys younger than
    `overlap`), `jwks()`.
  - `src/huron/core/security/broker/tokens.py`: `HuronClaims(sub, name, groups, iss, aud, iat, exp,
    jti)`, `TokenIssuer(ring, clock, issuer, audience, ttl)` → compact JWT, `TokenVerifier(ring, issuer,
    audience, clock)` → `HuronClaims` or `TokenInvalid` (`TOKEN_INVALID`, 401) for every failure
    (signature, `exp`, `iss`, `aud`, missing claims, unknown `kid`, `alg` other than ES256).
  - `src/huron/core/security/broker/discovery.py`: `discovery_document(issuer)` with `issuer`,
    `jwks_uri`, `id_token_signing_alg_values_supported: ["ES256"]`.
  - Tests: `tests/unit/security/test_tokens.py` including a golden token signed with a fixed test key
    verified without the issuer's help; rotation keeps verifying a token signed by the retired key within
    `overlap` and refuses it after.
- Verification: `make gate`.
- Dependencies: M2.1.
- Recorded status: complete

#### M2.3 Company token verification, group directory and the exchange

- Intent: D-12's exchange over HTTP boundaries that tests can fake.
- Create:
  - `src/huron/core/security/broker/company.py`: `CompanyTokenVerifier(http, issuer, audience, clock)`:
    fetches `<issuer>/.well-known/openid-configuration` then its JWKS (cached, refreshed on an unknown
    `kid` at most once per minute), verifies RS256 or ES256 ID tokens, returns `CompanyIdentity(subject,
    username, display_name)` where `username` is `preferred_username` falling back to `sub`.
  - `src/huron/core/security/broker/groups.py`: `GroupDirectory` protocol (`groups_for(username) ->
    frozenset[str]`), `HttpGroupDirectory(http, base_url)` for `GET <base>/users/{username}/groups` →
    `{"groups": [...]}`; 404 → empty set; any other failure → `GroupDirectoryUnavailable`
    (`GROUP_DIRECTORY_UNAVAILABLE`, 503).
  - `src/huron/core/security/broker/exchange.py`: `TokenExchange(company, groups, issuer)` with
    `exchange(company_token) -> ExchangeResult(token, claims)`; logs `broker.exchange` with subject and
    group count, never the token.
  - `tests/fakes/issuer.py`: `FakeIssuer` holding an RSA key, producing discovery and JWKS documents and
    signing ID tokens for a username with chosen claims; `httpx.MockTransport` handler for its URLs.
  - `tests/fakes/groups.py`: `FakeGroups(mapping)` as a `GroupDirectory`, plus `groups_transport(mapping)`
    for the HTTP adapter and `main()` serving it with `http.server` for the development stack.
  - Tests: `tests/unit/security/test_company.py`, `test_groups.py`, `test_exchange.py` (expired company
    token → `TOKEN_INVALID`; wrong audience → `TOKEN_INVALID`; directory 503 → 503 and no Huron token;
    the Huron token carries exactly the directory's groups).
- Verification: `make gate`.
- Dependencies: M2.2.
- Recorded status: complete

### Milestone 3 — Domain over in-memory stores

Every operation in this milestone is built and tested over the in-memory store; M4 adds PostgreSQL behind
the same ports. The store contract suite (`tests/contract/suite.py`) is written here and runs against the
memory store in the unit tier.

#### M3.1 Audit, the memory root and the `Store` shape

- Intent: the transaction and audit plumbing every other area uses.
- Create:
  - `src/huron/core/lake/audit/models.py`: `Action` enum (section 5.6), `AuditEntry`.
  - `src/huron/core/lake/audit/ports.py`: `AuditWriter` (`write(entry)`), `AuditReader`
    (`for_object(object_id, cursor, limit)`, `for_catalog(catalog_id, cursor, limit)`).
  - `src/huron/core/lake/audit/writer.py`: `audit(tx, actor, action, object, detail)` helper building
    an entry with the transaction's clock.
  - `src/huron/core/metastore/memory.py`: `MemoryRoot` holding one dict per table, `MemoryTransaction`
    with copy-on-write snapshots, commit and rollback.
  - `src/huron/core/metastore/store.py`: `Store` protocol (`transaction() -> AsyncContextManager[
    Transaction]`), `Transaction` protocol with one attribute per area (added as areas arrive) and
    `clock`.
  - `src/huron/core/metastore/audit/memory.py`: `MemoryAudit` implementing both audit ports.
  - `tests/unit/metastore/test_memory.py`: a rolled-back transaction leaves the root unchanged; two
    transactions do not see each other's uncommitted writes.
  - import-linter contracts 4 and 5.
- Verification: `make gate`.
- Dependencies: M2.3.
- Recorded status: complete

#### M3.2 Organizations and grants

- Intent: the top of the hierarchy and the grants that drive every authorization check.
- Create:
  - `src/huron/core/lake/organizations/models.py`: `Organization(id, name, display_name, description,
    version, created_at, created_by)`; `OrganizationView` with `catalog_count`.
  - `.../organizations/ports.py`: `OrganizationStore` (`insert`, `get_by_name`, `get`, `list_visible(
    ids | all)`, `delete`, `catalog_count`).
  - `.../organizations/errors.py`: `OrganizationNotEmpty` (`ORGANIZATION_NOT_EMPTY`, 409).
  - `.../organizations/operations.py`: `Organizations(store, authorizer, clock)` with `create`, `get`,
    `list`, `delete` per section 8, each writing its audit entry.
  - `src/huron/core/metastore/grants/memory.py`: `MemoryGrants` implementing `GrantReader` plus a
    `GrantWriter` port (`replace(scope, role, groups) -> (added, removed)`) declared in
    `core/security/rbac/ports.py`.
  - `src/huron/core/lake/organizations/grants.py`: `GrantAdministration(store, authorizer)` with
    `set_platform_admins`, `set_org_admins` (since 2026-10-31 `set_organization_role`, for all four
    organization-scope roles, D-28), `set_catalog_role` enforcing the privilege per role, the
    protected configured group, and `check_grant`; audit `organization.grant`/`revoke`,
    `catalog.grant`/`revoke` per group added or removed.
  - `src/huron/core/metastore/organizations/memory.py`.
  - Tests: `tests/unit/lake/test_organizations.py`, `test_grants.py` (removing the configured platform
    group is refused with 422 `REQUEST_INVALID`; a catalog admin cannot change `catalog_admin` groups; a
    reader sees only organizations containing a catalog they are granted).
  - `tests/contract/suite.py`: `StoreContract` abstract test class parametrized by a `store_factory`
    fixture, with the organizations and grants scenarios; `tests/unit/metastore/test_memory_contract.py`
    binds it to the memory store.
- Verification: `make gate`.
- Dependencies: M3.1.
- Recorded status: complete

#### M3.3 Schema registry

- Intent: section 5.5's registry, resolution and seeding; assignment follows in M3.4.
- Create:
  - `src/huron/core/lake/schemas/models.py`: `SchemaEntry`, `SchemaRef(id, name, version)`.
  - `.../schemas/ports.py`: `SchemaStore` (`insert`, `get`, `next_version(scope, name)`, `list_for_org`,
    `latest(scope, name)`).
  - `.../schemas/errors.py`: `SchemaScope` (`SCHEMA_SCOPE`, 422).
  - `.../schemas/registry.py`: `SchemaRegistry(store, authorizer, clock)` with `publish(actor, org |
    None, name, extends_id, document)` (checks the document, composes against the parent to prove
    compatibility, requires that the chain reaches `huron-base`, writes `schema.publish`), `get`,
    `resolve(entry_id) -> document` with an LRU cache keyed by entry id, `list_for_org`.
  - `src/huron/core/metastore/schemas/memory.py`.
  - Tests: `tests/unit/lake/test_schema_registry.py` (versions increment per name and scope; an org
    schema cannot extend another org's entry; a chain not rooted at `huron-base` is refused with
    `SCHEMA_INCOMPATIBLE`; resolve returns the composed document and is cached).
  - Contract scenarios for schemas in `tests/contract/suite.py`.
- Verification: `make gate`.
- Dependencies: M3.2.
- Recorded status: complete

#### M3.4 Catalogs and namespaces

- Intent: catalogs with their schema assignment and effective groups, and the recursive namespace tree.
- Create:
  - `src/huron/core/lake/catalogs/models.py`: `Catalog(id, organization_id, name, display_name,
    description, schema_id, version, …)`, `CatalogView` with `schema: SchemaRef`, counts and
    `effective_groups`.
  - `.../catalogs/ports.py`: `CatalogStore` (`insert`, `get`, `get_by_name`, `list_visible`,
    `set_schema`, `delete`, `namespace_count`).
  - `.../catalogs/errors.py`: `CatalogNotEmpty` (`CATALOG_NOT_EMPTY`, 409).
  - `.../catalogs/operations.py`: `Catalogs(store, organizations, registry, grants, authorizer, clock)`
    with `create` (default schema: latest `huron-base`), `get`, `list`, `delete`, `assign_schema`
    (scope check, then `set_schema`, then `completeness.recompute` injected as a callable so M3.5 can
    supply it), `effective_groups`, `resolved_schema`.
  - `src/huron/core/lake/namespaces/models.py`: `Namespace(id, catalog_id, parent_id, name, path,
    collections_allowed, version, …)`.
  - `.../namespaces/ports.py`: `NamespaceStore` (`insert`, `get_by_path`, `children`, `child_counts`,
    `set_collections_allowed`, `delete`, `sibling_collection_exists(parent, name)`).
  - `.../namespaces/errors.py`: `NamespaceNotEmpty` (`NAMESPACE_NOT_EMPTY`, 409).
  - `.../namespaces/operations.py`: `Namespaces(store, catalogs, authorizer, clock)` with `create(actor,
    catalog, parent_path, name, collections_allowed)` (parent must exist; sibling exclusion against
    namespaces and collections; `NAME_TAKEN`), `get`, `children`, `configure`, `delete`.
  - `src/huron/core/metastore/catalogs/memory.py`, `.../namespaces/memory.py` (the memory store enforces
    sibling exclusion so the contract suite can test it on both adapters).
  - Tests: `tests/unit/lake/test_catalogs.py`, `test_namespaces.py` (a namespace named like a sibling
    collection is `NAME_TAKEN`; deleting a namespace with a child namespace or any collection, draft
    included, is `NAMESPACE_NOT_EMPTY`; `configure(false)` with collections present is
    `NAMESPACE_NOT_EMPTY`; depth 12 works; a catalog name taken in another organization is
    `NAME_TAKEN`).
  - Contract scenarios for catalogs and namespaces.
- Verification: `make gate`.
- Dependencies: M3.3.
- Recorded status: complete

#### M3.5 Collections: lifecycle, metadata, overrides and completeness

- Intent: section 5.3 and the parts of 5.5 that touch collections.
- Create:
  - `src/huron/core/lake/collections/models.py`: `Collection`, `CollectionView` (the section 8 body,
    with `path` rendered as `<org>/<catalog>/<namespace segments>/<name>` for settled collections),
    `State` enum, `MetadataPatch`.
  - `.../collections/ports.py`: `CollectionStore` (`insert`, `get`, `get_by_identifier`, `lock`,
    `update`, `delete`, `list_in_namespace`, `list_in_catalog(states)`, `search(catalog, q, labels,
    state, cursor, limit)`, `sibling_namespace_exists`).
  - `.../collections/errors.py`: `MetadataInvalid` (`METADATA_INVALID`, 422, `context.problems`),
    `CollectionNotEmpty` (`COLLECTION_NOT_EMPTY`, 409), `CollectionsNotAllowed`
    (`COLLECTIONS_NOT_ALLOWED`, 409), `VersionConflict` (`VERSION_CONFLICT`, 412, `context.
    current_version`).
  - `.../collections/metadata.py`: `merge_patch(document, patch)` (RFC 7396), `render_sidecar(view,
    schema_ref) -> bytes` canonical JSON with `huron`, `identifier`, `schema`, `metadata`, `version`.
  - `.../collections/lifecycle.py`: `Collections(store, namespaces, catalogs, registry, files_count,
    authorizer, clock)` with `create`, `get`, `get_by_identifier`, `list`, `search`, `update`,
    `activate`, `delete`, `resolved_schema`, each exactly as section 5.3 and the route table state;
    `expected_version` mismatches raise `VersionConflict`.
  - `src/huron/core/lake/schemas/completeness.py`: `Completeness(collections_store, registry)` with
    `recompute(tx, actor, catalog) -> (incomplete, active)` writing `collection.mark_incomplete` /
    `mark_active` and bumping versions only for collections whose state changed.
  - `src/huron/core/metastore/collections/memory.py` with search implemented over the dicts.
  - Tests: `tests/unit/lake/test_collections.py` (draft accepts invalid metadata and reports problems;
    activation refuses them; an active collection refuses an invalid patch; the override and metadata
    validate together; `delete` by a different contributor is 403 and by the creator or a catalog admin
    succeeds; a stale `expected_version` is 412 with `current_version`), `test_completeness.py` (assigning
    a schema that adds a required field turns conforming collections `incomplete` with `version + 1`;
    assigning one that removes it turns them `active` again; untouched collections keep their version),
    `test_sidecar.py` (byte-identical under key order; drafts have no sidecar).
  - Contract scenarios for collections, including search by label and `q`.
- Verification: `make gate`.
- Dependencies: M3.4.
- Recorded status: complete

#### M3.6 Files and commits

- Intent: section 5.4.
- Create:
  - `src/huron/core/lake/files/models.py`: `FileRecord`, `FileAdd`, `CommitRequest(base_version, adds,
    removes, host, message)`, `CommitResult(version, file_count, commit_id)`, `Commit` row model.
  - `.../files/ports.py`: `FileStore` (`upsert_many`, `delete_many`, `exists_many(keys)`, `list(cursor,
    limit)`, `count`), `CommitStore` (`insert`, `list(collection, cursor, limit)`).
  - `.../files/errors.py`: `CommitInvalid` (`COMMIT_INVALID`, 422), `FileNotRecorded`
    (`FILE_NOT_RECORDED`, 422), `CommitTooLarge` (`COMMIT_TOO_LARGE`, 413), `BaseVersionConflict`
    (`BASE_VERSION_CONFLICT`, 409, `context.current_version`).
  - `.../files/commits.py`: `parse_commit_request(body) -> CommitRequest` validating against
    `commit-request-v1.json` and the naming rules; `Commits(files, commits, collections, authorizer,
    clock)` with `commit(actor, collection_id, request)` implementing steps 1–5 of section 5.4, and
    `list_files`, `list_commits`.
  - `src/huron/core/metastore/files/memory.py`.
  - Tests: `tests/unit/lake/test_commits.py` for every refusal in section 5.4, for an add that replaces a
    recorded path (file_count unchanged, row replaced), for a removes-only commit, for 10,001 entries,
    and for the audit detail `{adds, removes, host, message}`.
  - Contract scenarios: concurrent commits with the same base version (the memory store simulates
    interleaving through the transaction snapshot; PostgreSQL tests the real race in M4.3).
- Verification: `make gate`.
- Dependencies: M3.5.
- Recorded status: complete

#### M3.7 Bootstrap and the composed domain

- Intent: one function that assembles the domain over a store, and the startup seeds.
- Create:
  - `src/huron/core/lake/bootstrap.py`: `Lake` dataclass holding every operations object;
    `build_lake(store, clock, settings)`; `bootstrap(tx, settings)` ensuring the `huron-base` entry, the
    platform admin grant for `settings.platform_admin_group`, and a current signing key (through a
    `KeyStore` port in `core/security/broker/keys.py`, memory adapter in `core/metastore/keys/
    memory.py`). Idempotent: a second run changes nothing and writes no audit entry.
  - `tests/unit/lake/test_bootstrap.py`; `tests/support/lake.py` with `make_lake()` and actor fixtures
    (`platform_admin`, `org_admin`, `catalog_admin`, `contributor`, `reader`, `stranger`) used by every
    later test.
- Verification: `make gate`; `uv run pytest tests/unit/metastore/test_memory_contract.py` runs every
  contract scenario green.
- Dependencies: M3.6.
- Recorded status: complete

### Milestone 4 — PostgreSQL

#### M4.1 Migration `0001_huron` and the schema map

- Intent: section 7 as Core tables and one Alembic revision, with drift detection.
- Create:
  - `src/huron/core/metastore/<area>/tables.py` for every area, sharing `MetaData(schema="huron")` from
    `src/huron/core/metastore/tables.py`.
  - `migrations/env.py` (async engine, `target_metadata`), `migrations/versions/0001_huron.py` creating
    the schema, tables, indexes, checks and the `sibling_exclusion` trigger function and triggers.
  - `scripts/check_schema_map.py` uses the PostgreSQL 18 test server from section 10.
    It runs `alembic upgrade head` and compares the live schema with the Core metadata through
    `alembic.autogenerate.compare_metadata`. It exits 1 on any difference.
    It also runs `downgrade base` and checks that the schema is empty.
  - `tests/support/postgres.py`: session-scoped container fixture, `migrated_dsn`, per-test truncation.
  - `tests/contract/test_migration.py` marked `contract`: upgrade, compare, downgrade.
- Verification: `make gate`; `uv run python scripts/check_schema_map.py`; `uv run pytest -m contract
  tests/contract/test_migration.py`.
- Dependencies: M3.7.
- Recorded status: complete

#### M4.2 PostgreSQL adapters: pool, organizations, grants, schemas, audit, keys

- Intent: the first half of the asyncpg store, with the transaction and locking primitives.
- Create:
  - `src/huron/core/metastore/postgres.py`: `PostgresStore(dsn, clock)` with `connect()`/`close()`
    (`asyncpg.create_pool`, `min_size=1`, `max_size=settings.pool_size`), `transaction()` yielding a
    `PostgresTransaction` on one connection in `BEGIN`/`COMMIT`, `advisory_lock(tx, key)`, `LockKeys`
    (`catalog(id)`), JSONB codecs set once per connection.
  - `.../organizations/postgres.py`, `.../grants/postgres.py`, `.../schemas/postgres.py`,
    `.../audit/postgres.py`, `.../keys/postgres.py`: hand-written SQL, `RETURNING` for inserts, cursor
    paging by `(sort key, id)`, unique violations translated to `NAME_TAKEN` or `REQUEST_INVALID`.
  - `tests/contract/test_postgres_contract.py` marked `contract`: binds `StoreContract` to the Postgres
    store for the areas delivered so far.
- Verification: `make gate`; `uv run pytest -m contract` green.
- Dependencies: M4.1.
- Recorded status: complete

#### M4.3 PostgreSQL adapters: catalogs, namespaces, collections, files, commits

- Intent: the rest of the store, with the real races the memory store can only simulate.
- Create:
  - `.../catalogs/postgres.py`, `.../namespaces/postgres.py` (path lookups by `(catalog_id, path)`;
    the trigger does sibling exclusion and its error maps to `NAME_TAKEN`), `.../collections/postgres.py`
    (`lock` is `SELECT … FOR UPDATE`; search uses `metadata @> jsonb` for labels and `ILIKE` on
    `identifier`, `metadata->>'title'`, `metadata->>'description'`), `.../files/postgres.py`
    (`upsert_many` with `INSERT … ON CONFLICT (collection_id, rel_path_key) DO UPDATE`, `unnest` for
    batches).
  - `tests/contract/test_postgres_races.py` marked `contract`: two commits with the same `base_version`
    on separate connections → exactly one `CommitResult`, one `BASE_VERSION_CONFLICT`; a namespace and a
    collection created concurrently with the same sibling name → exactly one succeeds; schema assignment
    racing a metadata update ends with a consistent state (the collection's state matches validation
    against the final assignment); deleting a namespace racing a collection creation under it never
    leaves an orphan collection.
  - The full `StoreContract` bound to Postgres.
- Verification: `make gate`; `uv run pytest -m contract` green twice in a row (races are treated as
  deterministic: an intermittent failure fails the task).
- Dependencies: M4.2.
- Recorded status: complete

### Milestone 5 — API

#### M5.1 Application skeleton, authentication and discovery

- Intent: a running service with health, discovery, the exchange and the actor dependency, over either
  store.
- Create:
  - `src/huron/applications/api/settings.py`: `Settings` (`database_url`, `instance_id`, `issuer`,
    `audience`, `token_ttl`, `key_overlap`, `company_issuer`, `company_audience`,
    `group_directory_url`, `platform_admin_group`, `pool_size`, `log_level`, `store: "postgres" |
    "memory"` for tests and demos), prefix `HURON_`.
  - `src/huron/applications/api/lifespan.py`: build the store, run `bootstrap`, load the key ring,
    construct `Lake`, `TokenExchange`, `TokenIssuer`, `TokenVerifier`; `readyz` state.
  - `src/huron/applications/api/problems.py`: handlers turning `HuronError` into `problem+json`,
    `RequestValidationError` into `REQUEST_INVALID`, unknown exceptions into 500 `INTERNAL` with a
    request id and a `structlog` error line.
  - `src/huron/applications/api/dependencies.py`, `authorization/actors.py` (`current_actor`: bearer →
    `TokenVerifier` → `Actor`; missing header → 401 `UNAUTHENTICATED`), `routes/health.py`,
    `routes/discovery.py`, `routes/v1/endpoints/auth.py` and `schema/auth.py` (`exchange`, `whoami`),
    `routes/v1/router.py`, `app.py` (`create_app`), `main.py`.
  - `tests/unit/api/conftest.py`: `app` over the memory store with `FakeIssuer` and `FakeGroups`,
    `client` (`httpx.AsyncClient` with ASGI transport), `token_for(user)` helper.
  - `tests/unit/api/test_auth.py`, `test_health.py`, `test_problems.py`.
  - import-linter contract 6. Contract 7 arrives with the CLI package in M6.1.
- Acceptance: `GET /healthz` reports the configured `instance_id`; `POST /auth/exchange` with a
  `FakeIssuer` token returns a Huron token whose `groups` equal the fake directory's; `GET
  /auth/whoami` without a token is 401 with `code: UNAUTHENTICATED`; an expired Huron token is 401
  `TOKEN_INVALID`.
- Verification: `make gate`; `uv run uvicorn huron.applications.api.main:app` starts with
  `HURON_STORE=memory` and answers `/healthz` (checked in the task with `curl`, then stopped).
- Dependencies: M4.3.
- Recorded status: complete

#### M5.2 Organizations, platform grants and schema routes

- Create: `routes/v1/endpoints/organizations.py`, `grants.py` (platform and organization halves),
  `schemas.py` with their `schema/` modules; `tests/unit/api/test_organizations.py`, `test_grants.py`,
  `test_schemas.py` covering every row of section 8 for these routes, including 404 for hidden
  organizations and the paged list with `next_cursor`.
- Verification: `make gate`.
- Dependencies: M5.1.
- Recorded status: complete

#### M5.3 Catalog, catalog grant, schema assignment and namespace routes

- Create: `routes/v1/endpoints/catalogs.py`, the catalog half of `grants.py`, `namespaces.py` with
  `schema/` modules; tests for every row including the effective groups body (platform and organization
  groups included), `PATCH collections_allowed`, `NAMESPACE_NOT_EMPTY`, dotted paths with twelve
  segments, and the `recompute` counts in the assignment response.
- Verification: `make gate`.
- Dependencies: M5.2.
- Recorded status: complete

#### M5.4 Collection, commit, file, search, log and admin routes

- Create: `routes/v1/endpoints/collections.py`, `commits.py`, `files.py`, `search.py`, `admin.py`,
  `routes/preconditions.py` (`If-Match` parsing: exactly one quoted integer, else 428 or 412),
  `routes/pagination.py`; tests for every row, for the `ETag` header on every collection response, for
  428 without `If-Match`, 412 with a stale one, 409 `BASE_VERSION_CONFLICT` on a stale commit, 413 on a large
  commit, draft hiding from readers in listings, `metadata.json` rendering equal to
  `render_sidecar`, and signing-key rotation observable in `/jwks.json`.
- Verification: `make gate`.
- Dependencies: M5.3.
- Recorded status: complete

#### M5.5 OpenAPI snapshot, error contract, image, dev stack and integration tier

- Create:
  - `docs/openapi.json` generated by `make openapi` (`python -m huron.applications.api.openapi`);
    `tests/unit/api/test_openapi_snapshot.py`.
  - `docs/api-errors.md` listing every error code with status and meaning;
    `tests/unit/test_error_contract.py` (every registered code appears in the document and every code
    raised in `src/` is registered; found by grepping `ErrorCode(` and `code="`).
  - `Containerfile`: `python:3.12-slim`, `uv sync --frozen --no-dev`, non-root user, `CMD uvicorn`.
  - `docker-compose.yml` additions behind profile `app`: `api` (built from the Containerfile, `env_file:
    dev.env`), `migrate` (same image, `alembic upgrade head`, run once), and `groups`
    (`python:3.12-slim` with `scripts/` mounted, running `scripts/devgroups.py`: a standard-library
    `http.server` answering `GET /users/{username}/groups` from `scripts/dev-groups.yaml`, which maps the
    Keycloak realm's five users to LDAP group names matching `dev.env`).
  - `tests/integration/test_api_postgres.py` marked `integration`: the app over PostgreSQL
    (testcontainers) with `FakeIssuer`; one scenario walking section 1 end to end through HTTP:
    organization, grants, catalog, namespace, collection, commit, search, log.
- Verification: `make gate`; `docker compose config --quiet`; `uv run pytest -m integration` green;
  `make openapi` leaves `docs/openapi.json` unchanged.
- Dependencies: M5.4.
- Recorded status: complete

### Milestone 6 — CLI foundation

#### M6.1 Package, root app, services, state and output

- Intent: the CLI's skeleton and the seams every verb uses; no network yet.
- Create:
  - `src/huron/applications/cli/main.py`: `main()` refuses `sys.platform == "win32"` with one line and
    exit 1; builds `Services` from the environment, the real clock, `httpx.Client`s and the real
    prompter inside an `ExitStack`; runs the Typer app.
  - `.../cli/app.py`: root `typer.Typer(no_args_is_help=True)`, global options (section 9), the error
    boundary mapping `CliError` to exit codes and `error: <message> [<code>]` plus `hint:` lines on
    stderr (`-o json|yaml` also writes the problem document), `KeyboardInterrupt` → 130, anything else →
    exit 1 with a hint to set `HURON_DEBUG=1` (which re-raises).
  - `.../cli/errors.py`: `ExitCode` enum (section 9), `CliError(message, exit_code, hint, problem)`,
    `UsageError`, `NotLoggedIn`, `ApiError.from_problem(document)` mapping codes to exit codes
    (`FORBIDDEN` 4, `NOT_FOUND` 5, `*_CONFLICT`/`*_NOT_EMPTY`/`NAME_TAKEN`/`COLLECTIONS_NOT_ALLOWED` 6,
    `*_INVALID`/`SCHEMA_*` 7), `StorageError` 8.
  - `.../cli/services.py`: `Services(config, state, api_http, idp_http, clock, prompter, storage |
    None, hostname, open_browser, stderr)`; nothing else reads the environment.
  - `.../cli/config.py`: `Config` loaded from `$XDG_CONFIG_HOME/huron/config.yaml` with environment
    overrides `HURON_API_URL`, `HURON_ISSUER`, `HURON_CLIENT_ID`, `HURON_MOUNT_PREFIX`; keys `api_url`,
    `issuer`, `client_id`, `mount_prefix` (default `/projects/huron`), `acl_backend` (`posix` | `none`,
    default `posix`), `current_catalog`, `current_collection`; `save()` writes atomically with `0600`.
  - `.../cli/state.py`: `StateDir` under `$XDG_STATE_HOME/huron` (created `0700`), `tokens.json` read and
    written at `0600` and refused when its mode or owner is wrong, `WorkingCopy` and `Stage` documents
    under `collections/<uuid>/`, a per-collection `flock` held during `push`.
  - `.../cli/output.py`: `render(items, columns, format)` for table (rich), json and yaml; `Column(name,
    getter, width)`; dates rendered in UTC ISO 8601.
  - `.../cli/commands/session.py`: `config show`, `config set`.
  - `tests/unit/cli/conftest.py`: `CliRunner` fixture with isolated XDG directories, a `FakeClock`, a
    `ScriptedPrompter` and `respx` for the API; `run(args) -> Result(exit_code, stdout, stderr)`.
  - `tests/unit/cli/test_app.py`, `test_config.py`, `test_state.py`, `test_output.py`.
  - import-linter contract 7.
- Verification: `make gate`; `uv run huron --help` lists the verb groups.
- Dependencies: M5.5.
- Recorded status: complete

#### M6.2 API client

- Create: `.../cli/client.py`: `ApiClient(http, base_url, token_provider)` with `get`, `post`, `patch`,
  `put`, `delete`, `pages(path, params) -> Iterator[dict]`; non-2xx `problem+json` → `ApiError`; a
  non-problem error body → `CliError` with the status; `ETag` capture and `If-Match` helper; connection
  errors retried twice with backoff for `GET` only; `User-Agent: huron-cli/<version>`; 401 →
  `NotLoggedIn` with the hint `run huron login`. Tests with `respx` for each mapping and for paging across
  three pages.
- Verification: `make gate`.
- Dependencies: M6.1.
- Recorded status: complete

#### M6.3 Login, logout and whoami

- Create:
  - `.../cli/login.py`: `Oidc(http, issuer, client_id)` with discovery (cached in the state dir for a
    day), `device_flow(prompter, open_browser)` (prints the verification URL and code, polls at the
    server's interval, honors `slow_down`), `loopback_flow(open_browser)` (PKCE S256, `http://127.0.0.1:
    <free port>/callback`, 120 s timeout), both returning the company tokens; `Session(api, oidc, state,
    clock)` with `login(mode)` (company flow → `POST /auth/exchange` → store `{huron_token, expires_at,
    company_refresh_token?}`), `token()` (re-exchanges with the refresh token when the Huron token is
    within five minutes of expiry; raises `NotLoggedIn` when it cannot), `logout()` (deletes
    `tokens.json`).
  - `.../cli/commands/session.py` additions: `login [--device|--browser]` (device by default when no
    `DISPLAY`/`BROWSER`, browser otherwise), `logout`, `whoami` (prints subject, groups and effective
    roles from `GET /auth/whoami`).
  - Tests with `respx` against `FakeIssuer` documents: device flow success, `authorization_pending`
    then success, `expired_token` → exit 3; loopback flow using a thread that performs the redirect;
    refresh within the window; `whoami` without tokens → exit 3.
- Verification: `make gate`.
- Dependencies: M6.2.
- Recorded status: complete

#### M6.4 Browsing and administration verbs without disk

- Create: `.../cli/commands/organizations.py` (`org list|describe|grants|grant|revoke`),
  `catalogs.py` (`catalog list|use|describe|grants|grant|revoke`), `schemas.py` (`schema
  list|show|publish|assign`), `namespaces.py` (`namespace list`), `collections.py` (`collection
  list|describe`, `files`, `log`, `search`); `.../cli/identifiers.py` resolving a relative identifier
  against `current_catalog` (`solar-wind.run-7` → `heliophysics.solar-wind.run-7`) and refusing when no
  catalog is current (exit 2 with the hint `huron catalog use <name>`). `grant`/`revoke` on catalog roles
  print `run: huron acl apply <catalog> --recursive` when the role affects directory plans.
  Tests per verb with `respx`, including `-o json` output equality with the API body and table output
  columns.
- Verification: `make gate`.
- Dependencies: M6.3.
- Recorded status: complete

### Milestone 7 — Storage

#### M7.1 `core.storage`: ports, layout, ACL plans, marker and the fake

- Create:
  - `src/huron/core/storage/layout.py`: `DirectoryKind` enum (`organization`, `catalog`, `namespace`,
    `namespace_with_collections`, `collection`), `path_for(prefix, organization, identifier) -> Path`,
    `identifier_for(prefix, path)`, `is_reserved_entry(name)` (`metadata.json`, names starting with
    `.huron`).
  - `src/huron/core/storage/aclplan.py`: `EffectiveGroups` (the five lists), `AclPlan(mode, access:
    frozenset[AclEntry], default: frozenset[AclEntry], owning_group)`, `plan(kind, groups) -> AclPlan`
    exactly as section 6.2, `diff(plan, actual: Acl) -> list[str]` ignoring the mask.
  - `src/huron/core/storage/marker.py`: `Marker(huron, api_url, instance_id)`, `read_marker(prefix)`,
    `verify_marker(prefix, instance_id)` raising `StorageError` (`STORAGE_FAILED`, 500) with the reason.
  - `src/huron/core/storage/ports.py`: `Storage` protocol: `ensure_directory(path, plan) -> bool`,
    `apply_plan(path, plan) -> bool`, `read_plan(path) -> Acl`, `copy_in(source, dest_dir, rel_path,
    expected=None) -> FileStamp`, `remove_file(path)`, `remove_directory(path)` (empty only), `walk(path)
    -> Iterator[Entry]`, `stamp(path) -> Stamp`, `write_bytes(path, data)` (atomic, for the sidecar),
    `owner_is_me(path) -> bool`.
  - `src/huron/core/storage/memory.py`: `MemoryStorage` with an in-memory tree, recorded ACLs and an
    injectable "current user" so permission refusals can be tested.
  - Tests: `tests/unit/storage/test_layout.py` (round trip through `path_for` and `identifier_for`
    with Hypothesis), `test_aclplan.py` (one test per row of section 6.2; `diff` is empty for a plan
    read back from itself), `test_marker.py`, `test_memory_storage.py`.
- Verification: `make gate`.
- Dependencies: M6.4.
- Recorded status: complete

#### M7.2 `PosixStorage`

- Create: `src/huron/core/storage/posix.py`: `PosixStorage(acl_backend: 'posix' | 'none', runner)` over
  `pkg.fs`: `ensure_directory` creates with the plan's mode, `chgrp` to the owning group when the caller
  belongs to it (otherwise warns), applies access and default ACLs when the backend is `posix`;
  `apply_plan` is idempotent and returns whether anything changed; `copy_in` is section 6.3 with
  `expected` short-circuit; `walk` skips `.huron-part` files only when asked. With `acl_backend: none`
  the ACL steps are skipped and `read_plan` returns the mode bits as entries. Tests on `tmp_path` with a
  `FakeRunner` for the ACL commands and, marked `acl`, with the real commands.
- Verification: `make gate`; `uv run pytest -m acl`.
- Dependencies: M7.1.
- Recorded status: complete

#### M7.3 Directory verbs: root, organizations, catalogs and namespaces

- Create:
  - `scripts/init-root.sh <prefix> <platform-admin-group> <api-url> <instance-id>`: `set -euo pipefail`;
    refuses when `<prefix>` is missing or not a directory; `chgrp`, `chmod 2771`, `setfacl -m
    g:<group>:rwx -d -m g:<group>:rwx`, writes `.huron` with `0644`; prints what it did. `bash -n` and a
    `tests/unit/test_init_root_script.py` running it against `tmp_path` with `acl_backend` detection.
  - `.../cli/mount.py`: `Mount(config, storage, api)` with `require()` → verifies the prefix exists,
    reads the marker, compares `instance_id` with `GET /healthz`, caches the result for the process;
    `StorageError` → exit 8 with the hint naming the designated machines.
  - `.../cli/commands/platform.py`: `platform verify-root`.
  - `.../cli/commands/organizations.py` additions: `org create <name> [--display-name] [--description]`
    (API, then `ensure_directory(kind=organization)`), `org delete <name>` (API first, then
    `remove_directory`).
  - `.../cli/commands/catalogs.py` additions: `catalog create <org> <name> [--schema id]`, `catalog
    delete <name>`.
  - `.../cli/commands/namespaces.py` additions: `namespace create <identifier> [--allow-collections]
    [--parents]` (resolves each missing ancestor, creating one at a time through the API and on disk),
    `namespace delete <identifier>`, `namespace configure <identifier> --allow-collections |
    --no-allow-collections` (API `PATCH`, then `apply_plan` with the new kind).
  - All directory verbs fetch `GET /catalogs/{catalog}/grants` (or the organization and platform grants
    for organization directories) to build the plan, print the directory created and whether ACLs were
    applied, and are idempotent: re-running a `create` whose row exists but whose directory is missing
    recreates the directory and exits 0.
  - Tests over `MemoryStorage` and `respx`: creation order (API before disk), idempotency, the
    `--parents` chain, a marker mismatch refusing before any API call, and the organization plan
    including only platform and org admin groups.
- Verification: `make gate`.
- Dependencies: M7.2.
- Recorded status: complete

### Milestone 8 — Collections in the CLI

#### M8.1 Prompter and the metadata walkthrough

- Create:
  - `.../cli/prompts.py`: `Prompter` protocol (`text`, `select`, `confirm`, `number`, `multi_text`),
    `QuestionaryPrompter`, and `ScriptedPrompter(answers)` in `tests/fakes/prompter.py`.
  - `.../cli/walkthrough.py`: `plan_prompts(resolved_schema, current: dict) -> list[Prompt]` (required
    properties first in schema order, then a `confirm` per optional group; string → `text` with
    `pattern`/length validation, `enum` → `select`, `integer`/`number` → `number` with bounds, `boolean`
    → `confirm`, `array` of strings → `multi_text`, `array` of objects → repeated sub-walkthroughs, nested
    `object` → dotted section; `format: date-time` validated on entry), `run(prompter, plan) -> dict`
    producing the metadata document, `review(document, schema)` showing the validator's problems and
    letting the user fix a field or accept.
  - `.../cli/commands/meta.py`: `meta show`, `meta init` (walkthrough on an empty document), `meta edit`
    (walkthrough pre-filled with the current metadata), `meta validate` (local draft against
    `GET /collections/{id}/schema`), all operating on `metadata.draft.json` in the working copy.
  - Tests: `tests/unit/cli/test_walkthrough.py` driving the `ScriptedPrompter` through `huron-base` and
    through a nested organization schema; a refused answer re-prompts; `meta validate` exit 7 on
    problems.
- Verification: `make gate`.
- Dependencies: M7.3.
- Recorded status: complete

#### M8.2 Create, activate, checkout, describe, delete

- Create, in `.../cli/commands/collections.py`:
  - `collection create <identifier> [--metadata file] [--draft]`: resolve the namespace (must allow
    collections), `POST` the draft, run the walkthrough unless `--metadata` or `--draft`, `PATCH` the
    metadata with `If-Match`, then unless `--draft`: `ensure_directory(kind=collection)`, `POST
    /activate`, `write_bytes(metadata.json)` from `GET /collections/{id}/metadata.json`, check the
    collection out and make it current.
  - `collection activate [identifier]`: the directory, activation and sidecar steps for an existing
    draft.
  - `checkout <identifier>`: writes `copy.json` (id, identifier, version, relative path), sets
    `current_collection`; a second `checkout` of another collection keeps the first working copy's stage.
  - `collection describe [identifier]`, `collection delete <identifier> [--yes]`: confirm (unless
    `--yes`), `GET /files` to list, `POST /commits` removing every recorded file, `unlink` each,
    `DELETE /collections/{id}` with `If-Match`, `remove_directory`; a non-empty directory after the
    unlinks (unrecorded files) stops before the `DELETE` with exit 6 listing up to 20 entries.
  - Tests over `MemoryStorage`, `respx` and the `ScriptedPrompter`: the full create path; `--draft` then
    `activate`; delete with unrecorded files refuses; delete by a non-creator contributor surfaces 403
    as exit 4.
- Verification: `make gate`.
- Dependencies: M8.1.
- Recorded status: complete

#### M8.3 Stage, status, pull and push

- Create, in `.../cli/commands/stage.py` and `.../cli/sync.py`:
  - `add <path>... [--as rel_path] [--recursive]`: files are staged as `{rel_path, source, size}`; a
    directory with `--recursive` stages every regular file with its relative layout; symlinks are
    refused; `rel_path` passes `check_rel_path`; a staged path already staged is replaced.
  - `rm <rel_path>...`: refuses a path that is neither recorded (per `GET /files`) nor staged; removes a
    staged add instead when one matches.
  - `status`: staged adds and removes, `base_version` versus `GET /collections/{id}` version (prints
    `behind: run huron pull` when they differ), and with the mount present the unrecorded files in the
    directory.
  - `pull`: refreshes `copy.json` from the API and drops staged removes of files no longer recorded with
    a warning per path.
  - `push [-m message]`: under the working copy's `flock`: refuse when `base_version` differs (exit 6,
    `run huron pull`); `Mount.require()`; for each staged add `copy_in(source, collection_dir,
    rel_path, expected=<the stamp recorded in stage.json by an earlier attempt, if any>)` with a per-file
    progress line (size, speed), recording each returned stamp in `stage.json` as it completes; build the
    commit request with the stamps, `host` and `message`; `POST /commits`; on 200 unlink each staged remove, clear the stage, update `copy.json`,
    print `version N → M, +a −r files`; on 409 keep the stage and exit 6; on a connection error after
    the request was sent, `GET /collections/{id}` and treat an advanced version whose file list includes
    every staged add as success (D-8). `-m` is recorded in the audit detail as `message`.
  - Tests: resume after an interrupted push (part file removed, present files skipped by stamp), the
    conflict path, the lost-response path, `rm` of a staged add, `--recursive` layout, refusal of
    symlinks and of `metadata.json` at the root.
- Verification: `make gate`.
- Dependencies: M8.2.
- Recorded status: complete

#### M8.4 Metadata publish and schema overrides

- Create, in `.../cli/commands/meta.py`: `meta publish [identifier]` (`PATCH` the local draft as a merge
  patch computed against the current metadata with `If-Match`; on success write the sidecar; 412 →
  exit 6 with `run huron pull`), `meta override set <file>` (validates the override document locally with
  `check_schema_document`, sends `{schema_override, metadata}` together), `meta override clear`. Tests
  for the merge-patch computation (removed keys become `null`), the sidecar bytes equal to the API's,
  and `override set` failing validation exits 7 before any request.
- Verification: `make gate`.
- Dependencies: M8.3.
- Recorded status: complete

#### M8.5 CLI end-to-end over the real service

- Create: `tests/integration/test_cli_end_to_end.py` marked `integration`: starts the API in a thread
  with uvicorn on a free port over the memory store with `FakeIssuer` and `FakeGroups`; writes
  `tokens.json` for each test user with a token minted by the service's issuer; uses `tmp_path` as the
  mount with a marker written by `scripts/init-root.sh` (ACL steps skipped when unsupported, `acl_backend:
  none`); walks section 1 as the five users: platform admin creates the organization and grants, org admin
  creates the catalog and grants, catalog admin creates namespaces and publishes a schema, contributor
  creates a collection through the scripted walkthrough, pushes three files, edits metadata, pushes again
  after a conflict, reader lists and searches and is refused a push (exit 4). Asserts the on-disk tree,
  the sidecar and `GET /files` agree.
- Verification: `make gate`; `uv run pytest -m integration` green.
- Dependencies: M8.4.
- Recorded status: complete

### Milestone 9 — Check and ACL repair

#### M9.1 `huron check`

- Create: `src/huron/core/storage/check.py`: `Finding(code, severity, identifier, path, detail)`,
  `check_catalog(api_listing, storage, prefix, groups, hash: bool) -> list[Finding]` implementing
  section 6.4 as a pure comparison of two trees (the API's namespaces, collections and files; the
  storage's walk and stamps); `.../cli/commands/check.py`: `check [--catalog name] [--hash]`, grouped
  output by severity, `-o json` emitting the findings, exit codes 0/1/2. Tests with `MemoryStorage`
  fixtures per finding code and a clean tree producing none.
- Verification: `make gate`.
- Dependencies: M8.5.
- Recorded status: complete

#### M9.2 `huron acl apply`

- Create: `.../cli/commands/acl.py`: `acl apply <identifier> [--recursive]`: resolves the identifier to
  a kind and path, fetches effective groups, applies the plan to the directory and, with `--recursive`,
  to every namespace and collection directory beneath it that the API knows; skips directories the
  caller does not own with a line per skipped path and exits 1 when any were skipped; prints
  `changed`/`unchanged` per directory. Tests over `MemoryStorage` with mixed ownership.
- Verification: `make gate`.
- Dependencies: M9.1.
- Recorded status: complete

### Milestone 10 — Release

#### M10.1 OpenShift manifests

- Create: `deploy/openshift/` as a Kustomize base: `deployment.yaml` (two replicas, non-root, read-only
  root filesystem, liveness `/healthz`, readiness `/readyz`, resources, `envFrom` the ConfigMap and the
  Secret), `service.yaml`, `route.yaml` (edge TLS, `haproxy.router.openshift.io/timeout: 60s`),
  `configmap.yaml` (every non-secret `HURON_*`), `secret.example.yaml` (`HURON_DATABASE_URL`),
  `migrate-job.yaml` (`alembic upgrade head`, `ttlSecondsAfterFinished`), `kustomization.yaml`;
  `deploy/README.md` with the rollout order (secret, migrate job, deployment) and the rotation runbook.
- Amended 2026-10-31 (M10.6): `configmap.yaml` is replaced by a `configMapGenerator` for
  `huron.yaml` (every non-secret setting and `organizations`), mounted at `/etc/huron` with
  `HURON_CONFIG_FILE`; the Deployment and the Job take only the Secret into their environment.
- Verification: `kubectl kustomize deploy/openshift` when `kubectl` is available, otherwise
  `python -c "import yaml,sys; [list(yaml.safe_load_all(open(p))) for p in sys.argv[1:]]"` over every
  file; `make gate`.
- Dependencies: M9.2.
- Recorded status: complete

#### M10.2 Documentation

- Create: `docs/architecture.md` (sections 4–6 of this plan rewritten as a description of what exists,
  with one diagram of the request path and one of the push path), `docs/operator.md` (prerequisites:
  LDAP groups per role, the NFS export, designated machines; `scripts/init-root.sh`; deploying; bootstrap
  settings; key rotation; backups; what `huron check` findings mean and how to act on them),
  `docs/user-guide.md` (login; finding a catalog; creating a collection; the walkthrough; staging and
  pushing; conflicts; editing metadata; deleting), `docs/adr/0001-nfs-only-storage.md`,
  `0002-polaris-shaped-roles.md`, `0003-schema-registry-with-overrides.md`,
  `0004-synchronous-commits-with-base-version.md`, `0005-contain-and-detect-enforcement.md`,
  `0006-no-moves-no-versioning.md`; `README.md` final text; `make docs-check` (a link checker over
  `docs/` and `README.md`).
- Verification: `make docs-check`; `make gate`.
- Dependencies: M10.1.
- Recorded status: complete
- **Note (2026-11-01, documentation website).** The documentation is also a website: an Astro
  Starlight site in `web/docs-site/` that the web serves at `/docs`, readable without signing in
  (docs/web-design.md §3.9). `docs/*.md` stay the only copy of the prose; the site's sync step
  generates its guides from them. The CLI reference is generated from the CLI by
  `scripts/cli_reference.py` and committed, and the gate checks it with `--check`. A change to
  `docs/*.md` or to a command reaches the site with the next `npm run docs:build` in `web/` or
  image build.

#### M10.3 Stack runbook and release

- Create: `scripts/e2e.sh`: starts `docker compose --profile app up --wait`, obtains a company token for
  `dave` from the Keycloak realm with the password grant (enabled on the dev realm only), exchanges it,
  runs the user-guide sequence against a temporary directory marked as the mount, and tears down;
  documented as the manual pre-release check in `docs/operator.md`. Set the version to `1.0.0`, write
  `CHANGELOG.md`, open the pull request `fresh-start` → `main` with CI green, merge, tag `v1.0.0`.
- Verification: `bash -n scripts/e2e.sh`; `make gate`; CI green on the pull request; the e2e script
  run once by the owner with its output pasted into the pull request.
- Dependencies: M10.2.
- Recorded status: complete

#### M10.4 Declared organizations in the service

- Intent: the section 3 amendment of 2026-10-31, service half (D-10 extended, D-28).
- Create or change:
  - `src/huron/applications/api/settings.py`: `HURON_CONFIG_FILE` through pydantic-settings' YAML
    source in a strict subclass (precedence environment, file, defaults; unknown top-level keys fail),
    `organizations` (entries `name`, `display_name`, `description`, `admin_groups` (since replaced by
    `groups`, the organization-wide role groups of the section 3 amendment), `root`, `export`; names checked with `huron.schema.naming`, duplicates fail, `root` absolute and
    normalized without `..`), `HURON_ORGANIZATIONS` as a JSON list replacing it; managed mode when the
    key is present, even empty.
  - `src/huron/core/lake/bootstrap.py`: the declared organizations through `LakeSettings`;
    reconciliation in the bootstrap transaction under `tx.lock_bootstrap()` (create, update through the
    new `OrganizationStore.update` port with `version` + 1 and audit `organization.update`, exact
    `org_admin` replacement with grant audit entries, a warning with `catalog_count` for each
    undeclared organization, no write at all when nothing differs). The lock port on the PostgreSQL and
    memory transactions; `organization.update` in `core.lake.audit.models.Action`.
  - Managed-mode guards as registered `ErrorCode`s: `ORGANIZATIONS_MANAGED` (409, `POST
    /organizations`) and `ORGANIZATION_DECLARED` (409, `DELETE` of a declared organization and `PUT`
    of its `org_admin` grants).
  - API views: `declared`, `root`, `path`, `export` on organizations; `share_root` on catalogs,
    namespaces and collections, from configuration (no migration). `make openapi`.
  - `docs/api-errors.md` lists both codes.
  - Tests: unit over the memory fakes and contract over PostgreSQL for the reconciliation (create,
    update, exact grant replacement and its audit, the undeclared warning, a second run writing
    nothing), concurrent bootstrap on PostgreSQL, settings precedence and strictness, the 409s and the
    new view fields.
- Verification: `make gate`; `uv run pytest -m contract`; `uv run pytest tests/unit/test_openapi_snapshot.py
  tests/unit/test_error_contract.py`.
- Dependencies: M10.3.
- Recorded status: pending

#### M10.5 Per-organization roots in the CLI

- Intent: section 6.1 as rewritten and the section 9 amendment of 2026-10-31.
- Create or change:
  - `src/huron/core/storage/marker.py`: `Marker` gains the optional `organization`; verification of a
    per-organization marker compares it.
  - `src/huron/applications/cli/mount.py`: absolute paths per organization (its `root`, cached per
    command, else `mount_prefix`); the marker check inside `path`, `ensure`, `apply` and `remove`.
    Every path derivation (directory verbs, `inventory` disk paths, `activate`, `apply-acl`, `check`,
    `tree`, `push` and sync) goes through it.
  - `huron adm provision-orgs [--org O] [--dry-run] [--emit-script]`; `adm verify-root` renamed
    `adm verify-mounts` with one row per organization; the `org_*` findings in `adm check`; the
    managed-mode hints of `create org`, `delete org` and `adm grant org_admin`; `delete org` never
    removing a rooted organization's directory; the `PATH` column of `get orgs` and `huron org`.
  - Tests in `tests/unit/cli` and `tests/unit/storage`.
- Verification: `make gate`.
- Dependencies: M10.4.
- Recorded status: pending

#### M10.6 The configuration file in the stacks, the Helm chart and kustomize

- Create or change:
  - `huron.dev.yaml` (section 3 amendment, Development). `docker-compose.app.yml` mounts it read-only
    at `/etc/huron/huron.yaml` with `HURON_CONFIG_FILE` and recreates the API when its content
    changes (verified by editing the file and re-running `make app`); `dev.env` sets
    `HURON_CONFIG_FILE=huron.dev.yaml` for `make api`.
  - `docker/seed/run.mjs`: in managed mode no organization and no `org_admin` grant, and no early
    return keyed on the first organization existing.
  - `scripts/e2e.sh`: `huron adm provision-orgs` instead of `create org`, with roots under a temporary
    directory through an override configuration.
  - `deploy/helm/huron`: `values.yaml` (image, replicas, `database.existingSecret` and key, `config`
    rendered verbatim as `huron.yaml` into a ConfigMap, `extraEnv`, an OpenShift Route and an ingress,
    each a toggle, resources, an optional web deployment, off by default), the migration Job as a
    `pre-install,pre-upgrade` hook needing only the database secret, a `checksum/config` annotation on
    the API pod template, `values.schema.json` (organization name pattern, `instance_id` required;
    unique names documented, not expressible), `NOTES.txt` reminding to run
    `huron adm provision-orgs`. The API pod mounts no share.
  - `deploy/openshift`: a `configMapGenerator` for `huron.yaml`, `HURON_CONFIG_FILE` and the volume.
  - `deploy/README.md` documents both paths.
- Verification: `make gate`; `helm lint --strict deploy/helm/huron -f
  deploy/helm/huron/ci/example-values.yaml` and `helm template huron deploy/helm/huron -f
  deploy/helm/huron/ci/example-values.yaml` when `helm` is available (`config.instance_id` has no
  default, so the chart's defaults alone do not lint); `kubectl kustomize deploy/openshift`; `docker compose -f docker-compose.app.yml
  config --quiet`; `bash -n scripts/e2e.sh`.
- Dependencies: M10.5.
- Recorded status: pending

#### M10.7 Share roots in the web and the documentation

- Create or change: the web shows `share_root` + `/` + the relative path wherever it showed
  `${mountPrefix}/${path}`, and the configured mount prefix only when `share_root` is `null`;
  `web/src/lib/api/openapi.ts` regenerated with `npm run generate:api`; a dated accepted amendment in
  `docs/web-design.md`. `docs/operator.md` (the runbook: declare the organization, `helm upgrade`,
  `huron adm provision-orgs`), `docs/user-guide.md`, `docs/architecture.md`, `README.md` (the
  development configuration file and `make app`), `docs/adr/0007-declared-organizations.md`.
- Verification: `make gate`; `make docs-check`; the web's `npm run check` and unit tests.
- Dependencies: M10.4.
- Recorded status: pending

</details>

## 12. Decisions, risks and deferred validation

### Decisions for completed implementation tasks

These choices explain the M11–M16 implementation evidence. The [local authorization amendment](#amendment-2026-12-21--huron-authorization-for-polaris) governs M17–M21.

| Before | Decision | Evidence and proposed starting point |
| --- | --- | --- |
| M13.2 | Link cardinality, namespace adoption and identity proof | [Explicit Polaris claims](#amendment-2026-12-19--explicit-polaris-claims) require a linked parent and independent proof before remote use. |
| M13.3 and M14.2 | Descriptive schemas and metadata visibility | [Local descriptive records](#amendment-2026-12-19--local-descriptive-records) use explicit profiles. Require separate proof for native reads. |
| M14.1 | Realm and database topology | [Isolated companion services](#amendment-2026-12-19--isolated-companion-services) use one realm and database with separate schema owners and runtimes. |
| M14.3 | Provisioning authority | [Restricted hierarchy requests](#amendment-2026-12-19--restricted-hierarchy-requests) require an exclusive parent and explicit approval. Keep initialization and writes with tools. |
| M15.1 | Direct identities and revocation delay | [Direct tool identities](#amendment-2026-12-19--direct-tool-identities) use an exclusive role and a measured provider limit. |
| M15.2 | Display terminology | [Hierarchy labels](#amendment-2026-12-19--hierarchy-labels) preserve existing names and distinguish local descriptions. |

### Local rollout decisions

Resolve these site and integration questions before enabling the affected capability.
Keep read-only discovery independent of the later tool decisions. The role mapping and dispatch deadline are settled in §3.

| Before | Decision | Proposed starting point |
| --- | --- | --- |
| M18.1 | Initial catalog scope, local mapping and service route | Use the existing Polaris realm and a small reviewed subset for Constellation Insights. Verify the route from the API process. |
| M18.1 | Registration continuity and replacement authority | Use exact object grants and isolated nested-namespace roles. Disable any scope where another actor can silently transfer these grants. |
| M19.1 | Exclusive subtree and worker ownership | Reserve new trial resources. Keep existing-object adoption separate from creation. |
| M20.1 | Original caller and native identity | Check issuer, audience, client and group evidence. Prove that the resolved identity distinguishes same-name replacements. Record group access across all enabled catalogs. |
| M20.2 | Polaris integration and service isolation | Agree on transport and key rotation. Identify both delivery checks in each format. Test coexistence with existing callers and denial during Huron outages. |
| M20.3 | Provider lifetime and engine renewal | Measure RustFS enforcement and engine renewal with the installed versions. Distinguish Huron grant removal from group evidence expiry. |
| M21.1 | Enabled capabilities and handoff scope | Accept browsing separately. Report registration and each format's tool access independently. |

### What the trials established

These observations guide implementation. They do not count as completed tasks.

- **Authorization.** On PostgreSQL 18.6 a waiting write survived an earlier revocation. A fresh check alone still left a gap.
  Ordering the operations blocked all four tested writes when revocation won. Platform and cross-organization contention need tests.
- **Identity.** Recreating a local catalog fooled a name and version check. An untagged assignment changed the replacement.
  Iceberg exposed a new table UUID. Recreating an Icechunk registration at the same name and location returned identical metadata.
- **Vending.** Revocation in Polaris blocked the next renewal. Existing credentials still worked until expiry.
  The trial did not measure propagation from Huron. A caller with unchanged privileges could refresh against a replacement.
  The short test lifetime was 12 seconds. The default trial advertised about an hour. Neither value sets the production policy.
- **Persistence.** A PostgreSQL 18.6 restore retained all 23 table owners and row counts for the two services.
  Preparing the schema and `pg_trgm` under the intended owner preserved extension ownership too.
  The trial retained cluster roles and object storage. It did not exercise a major upgrade.
- **Filesystem.** A second writer could replace a private file without reading it. A previously opened handle remained writable.
  Ensure the organization accepts the export-wide writer group before enabling direct writes.
- **Discovery.** Filtering a stale first page hid valid later hits. Revision checks alone missed newly matching records.
  Compare against PostgreSQL before claiming complete results.

### Deferred validation

These checks do not block the implementation queue or an unrelated deployment. Record results when the trigger applies.

| Trigger | Required evidence |
| --- | --- |
| Deploy the directory owner on a real NFS export | Use disposable storage and separate identities. Test mount loss and owner takeover on another host. Prove the old owner cannot write after takeover. Interrupt before and after the inode receipt. Preserve replacements and deletions, private files and nonempty directories. |
| Enable a live Solr projection | Compare visible pages, counts, facets, suggestions, edges and cursor rejection through lag, revocation and rebuild. PostgreSQL remains authoritative. |
| Connect a live Ossie consumer | Agree on a compatible specification version. Exchange versioned concept and relationship mappings. Preserve earlier schema references and enforce visibility. |
| Upgrade an existing PostgreSQL 16 cluster to 18 | Rehearse migration, restore and rollback on a copy first. Check ownership, extensions, roles, data, migration versions, reconnects and new writes. Fresh PostgreSQL 18 installs proceed independently. |

## 13. Definition of done

An individual task is complete when its acceptance checks and §10 pass with an independent verification note.
The implementation release requires M11–M16, their policy decisions and the recorded implementation evidence.
The local rollout requires M17, M18 and M21. Add M19 for registration and M20 for native tool access.
Mark each selected capability ready only after its target checks pass. Planning or enabling a switch does not satisfy them.
The historical backlog, experimental scripts and optional services are outside this completion count.

- Record revision, database version, image identifiers, enabled modules and executed test selections.
- Demonstrate deployment from the supported manifests, readiness, authorized end-to-end workflows, failure handling and recovery.
- Compare the generated API, CLI reference, web types and guides with the delivered behavior.
- Record unresolved deployment checks from §12 with their triggers. Do not claim readiness for a path that still needs validation.
- Keep prior release records intact. A verification note may link to reproducible evidence but must contain no credentials.

### Local rollout evidence

Record each M21.1 checkpoint here with the date, environment, image IDs, checks, reviewer and recovery boundary.
Use a separate result for each capability. Report deferred capabilities as disabled and describe any untested recovery scenario.

| Capability | Required evidence | Current result |
| --- | --- | --- |
| Discovery | M17 accounts and restore, M18 inventory, hidden siblings, provisioning off and reader recovery | Blocked on approved scope, route and coordinated recovery |
| Registration | M19 deadline and grant checks, both child types, suspension and recovery without replay | Deferred and disabled on site |
| Icechunk | M20 group decisions, array values, snapshots, renewals, revocation and isolation | Deferred and disabled on site |
| Iceberg | M20 group decisions, original UUID, native commit, renewal and isolation when selected | Deferred and disabled on site |

### Local rehearsal evidence (2026-12-21)

The [site procedure](docs/deployment/local-polaris.md) records the installed inventory, image identifiers, lease timings and recovery boundary.
The [implementation guide](roadmap/local-polaris-implementation.md#verification-commands-and-evidence) lists the repeatable commands.
These results cover the Huron working tree from `2fbff8c4` and the adjacent Polaris fork from `950625734`.
They do not constitute acceptance of a live release.

| Check | Result |
| --- | --- |
| Inventory and recovery | The two inventories matched for 22 registrations and one Iceberg UUID. The three PostgreSQL 18.6 logical restores matched after normalization. Role comparisons and disposable writes passed. |
| Identity and discovery | Keycloak 26.8.2, PostgreSQL, Polaris and Chromium ran on disposable services. Three accounts exercised the API, CLI and browser. The trial covered both formats, namespace detail, restart and reader interruption. |
| Registration | Disabled creation changed from 202 to 409 with zero reservations. Isolated trials verified lost-response recovery. The worker rolled back expired dispatches after catalog, request and audit waits. |
| Group decisions | The private listener checked signed claim expiry, key rotation, scoped grants, binding changes and concurrent revocation. Fresh claims and old evidence were checked separately at the 900-second limit. A shorter token lifetime now starts at original issue. |
| Provider | The opt-in fork required a fresh decision before release of each lease. A real Keycloak trial verified a Contributor write and a separate Reader process. Removal of the Reader grant blocked discovery, new credentials and renewal. The last run measured storage denial at 11.885 seconds with a successful control. |
| Huron gate | `make gate` passed 1,598 checks with PostgreSQL 18.7, pgvector and `pg_trgm` 1.6. `make test-contract` passed 276 tests. Both pgvector checks skipped on stock PostgreSQL 18.6 passed on the pgvector image. |
| Huron integration | All 71 cases passed across runs. The final `make test-integration` passed 59 cases with a dedicated Valkey endpoint after correcting its URL. The 12 optional Polaris cases passed in separate service runs. |
| Coverage | The gate reported 99% overall. Adding the native authorization and private listener tests gave 100% line coverage on all 22 changed Python files under `src/huron`. |
| Polaris build | JDK 21.0.8 and Gradle 9.7.1 passed `format compileAll :polaris-extensions-icechunk:check`. All 130 unit and 9 integration tests passed. The 11 reviewed files matched the built source. |
| Contracts and templates | OpenAPI and generated web types stayed unchanged. The snapshot, deployment renders, Compose configurations, CLI reference, documentation links and writing checks passed. |
| Web | Check, lint, build and all 1,879 unit tests passed. Chromium passed 274 cases including raw storage and Valkey replica checks. Only the optional management screenshots were skipped. Inspection covered 18 documentation captures. The offline Svelte autofixer was unavailable. No Svelte components changed. |

Independent review reproduced late expiry at two database writes, stale grants under a repeatable-read default and a repeated exchange that extended group authority.
The revised checks passed. The Polaris review required per-principal sessions, zero credential caching and removal of private location details from errors.
The follow-up review checked those changes and the opt-in registration header. The trial review added both replacement locations and independent storage reads.

The original warehouse remains in place. No coordinated warehouse restore, active-site route change or failover has occurred.
Obtain owner approval for the selected scope and verify the actual API and worker networks before the first site change.
Verify membership removal against the site's directory separately from grant removal. External Iceberg tool use stays disabled.

### Deployment evidence (2026-12-19)

This record covers the working tree on `develop` from `4c53dcf4` through M16.1.
The [release procedure](docs/operator.md#pre-release-check) lists the checks to repeat on a target.
The application schema is `0012_asset_search`. The local trials used Linux and Python 3.12.4.

#### Verification results

- `make gate` passed 1,518 tests at 99.37% line coverage. All 39 changed Python files in `src/huron` had full line coverage.
  Both radon checks printed nothing. Schema comparison and downgrade passed.
  `make test-contract` passed 231 tests. `make test-integration` passed 57 tests with all optional services enabled.
  The separate nightly selection passed 1,287 tests on Linux.
- The web gate passed with zero diagnostics, 1,875 unit tests and 273 Chromium tests without retries.
  The two on-demand tests ran separately. An unseeded documentation check failed and a network change interrupted the Raw check.
  With separate test fixtures, the documentation checks, Raw workflow and visual checks all passed without retries.
  Review covered the changed guides and CLI pages at 390, 816 and 1440 pixels in both themes, plus desktop forced colors.
  The Svelte autofixer was unavailable offline.
- Regenerating the OpenAPI document and web types produced identical files. The snapshot, CLI reference and link checks passed.
  The final writing, deployment, static and whitespace checks passed. Independent review confirmed all four module overrides fail at render time.

#### Profile checks

The [six profile cases](tests/integration/test_release_profiles.py) used a separate PostgreSQL 18.7 database per case.
Each profile started empty and separately upgraded from a populated `0008_authorization_config` database.
Before upgrade, liveness returned 200 and readiness returned 503. Readiness returned 200 after migration.
Each profile restarted, suspended both options and restored the original settings.
The original account, catalog ID, link tag, legacy record and existing grant survived.
A separate revocation denied access with old and fresh tokens. The audit history contained each change once.
The tests checked public headers, bodies and process logs for test secrets.

| Profile | Failure and recovery evidence |
| --- | --- |
| Filesystem | A pending directory blocked a child. Suspension returned 409 for the operation. Restoring the volume profile exposed the same pending ID. Separate owner tests completed work on a temporary directory. |
| Polaris | A simulated metadata failure returned 503. Suspension returned 409. Restoring the approved reader returned 200 and hid an unapproved child. Local reads continued. |
| Both | The same deployment preserved the directory request and native binding across the failure and restart. The separate backend checks verified directory reservations only on the filesystem path. |

The API cache test used two instances and one disposable Valkey primary. The second instance reused the first instance's schema.
After revocation neither instance consulted the cache for the former reader. An authorized administrator still received a cache hit.
The browser suite used a separate Valkey primary for session continuity.
The PostgreSQL image was `40af0f43561f` with `pg_trgm` 1.6 and pgvector 1.0.0.
Valkey 8.1.13 used `9691d2ab6f43`.

#### Runtime and recovery checks

- An isolated Compose 2.29.2 project used the application backend with PostgreSQL 18.6 (`8bca9649e52d`),
  Keycloak 26.0.8 (`e447933b6a50`) and the network container (`cd073f4c5f6a`).
  The cached API base (`5ffcb54bd836`) lacked Prometheus support.
  The trial mounted current sources, migrations, Alembic configuration, prometheus-client 0.26.0 and opentelemetry-api 1.45.1 read-only.
  It used isolated loopback ports and a temporary database. It did not build a release image.
- Five Keycloak users exercised managed organizations, grant changes, publication, search, history and deletion with the CLI.
  The populated database returned from 0012 to 0011 and then advanced to 0012 again.
  The restart retained account IDs, records, permissions, facets and audit history.
  Enabling Polaris and disabling it again retained the local hierarchy.
  Stopping PostgreSQL left liveness at 200 and changed readiness to 503. Restarting it restored readiness and access to the records.
- The separate [Polaris companion](deploy/polaris/README.md) used server `3618400cc312` and bootstrap tool `5e0278173a36`.
  With both optional Polaris switches enabled, the suite covered restart, database restore, metadata, provisioning and native tool access.
  The [storage trial](deploy/polaris/README.md#direct-tool-access) used RustFS `df6c9c7205c6`. See M15.1 for the measured expiry bound.
  The restore retained the cluster roles and storage. It did not simulate loss of the warehouse.

#### Conditions for deployment

- Build, scan and test the intended immutable images and run the hosted workflows before promotion.
  Local checks exercised the workflows' Make targets. The Linux runner and macOS schedule have not run here.
  Compose validation and Helm, Kustomize, Podman and Swarm rendering passed. Validate runtime behavior on the intended platform.
- Before claiming OpenShift capacity, run the [capacity checks](docs/proposals/performance-tests.md#openshift-validation) at 100 and then 500 active users.
- Keep native tool access off until the target passes M20. The earlier M15.1 broker trial covered a different authorization path.
  Use a dedicated reader role per approved catalog and separate provisioning credentials.
- Apply the [deferred checks](#deferred-validation) when introducing real NFS, Solr or an Ossie consumer, or moving an existing PostgreSQL 16 installation to 18.
  Use a verified backup for incompatible rollback. Reconcile external writes, changed grants and pending work before reopening traffic.

## 14. Execution notes (2026-10-29)

Implemented on branch `fresh-start`, one commit per milestone (M0–M10) rather than per task. The gate
(`make gate`) passes with 100 % line coverage, and `pytest -m integration` passes. Deviations from the
text above, all deliberate:

- **Gate includes the contract tier.** The PostgreSQL adapters are only exercised against a real
  database, so the gate's pytest run is `-m "not integration"` (unit, ACL and contract tiers). It uses
  `HURON_TEST_DATABASE_URL` when set, otherwise a `postgres:16` testcontainer. `make test` still runs
  the unit tier alone without a database.
- **Two version-conflict codes.** `VERSION_CONFLICT` (412) answers a stale `If-Match`;
  `BASE_VERSION_CONFLICT` (409) answers a stale commit. Two CLI-side codes were added:
  `STORAGE_FAILED` and `ACL_FAILED`.
- **The sidecar omits `version` and `file_count`**, so pushes do not make `metadata.json` stale; only
  metadata, override and schema changes do.
- **Audit actions `platform.grant` and `platform.revoke`** record changes to the Platform Admin groups.
- **Collection creation takes the catalog advisory lock**, closing the namespace-versus-collection
  sibling race that the database triggers alone cannot see.
- **The walkthrough asks optional fields alphabetically** (required ones in `required` order):
  PostgreSQL JSONB does not keep property order.
- **The root marker is read through the `Storage` port**, so the in-memory share can carry one.
- **Discovery's `token_endpoint`** is `/api/v1/auth/exchange`, where the exchange route lives.
- **The CLI end-to-end test** (`tests/integration/test_cli_end_to_end.py`) runs uvicorn over
  PostgreSQL with a real directory and `acl_backend: none`, because the LDAP group names do not exist
  on test machines; real ACL round trips are covered by `tests/acl` and the POSIX storage tests.
- **M10.3's pull request, merge and tag were not done**: the session that built this branch had no push
  access. `scripts/e2e.sh` has not yet been run against the compose stack.
