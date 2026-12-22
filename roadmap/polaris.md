# Design and local roadmap: datalake with Polaris

2026-12-18 · Proposed design, not an implementation contract.
This assignment records no dispatch profile or provider effort. Work is planning only.
Future product code and final qualification require the maximum Astra profile.

**Review on develop, 18 December 2026.** Use the [implementation plan review](implementation-plan-review.md) for current decisions and prototype results.
The [PostgreSQL 18 amendment](../IMPLEMENTATION_PLAN.md#amendment-2026-12-18--postgresql-18) sets the database version.
The controller owns the logical hierarchy. A deployment can enable the filesystem backend, Polaris or both.
The full internal rename remains a separate proposal. The access trials below now have [local evidence](implementation-plan-review.md#direct-access-and-replacement).
The [active milestones](../IMPLEMENTATION_PLAN.md#11-milestones) supersede the phase sequence below.

## Goal, scope and authority

Evolve the current Huron application into `datalake`, the main frontend for Raw collections, Iceberg tables and Icechunk repositories.
Keep mixed catalogs: one catalog can contain all three kinds, under one organization and its catalog grants.
Use `datalake` as the stable technical name. The deployment sets the presentation name, with `Datalake` as the default.
`Nebula` is one example value, not a package, command, environment prefix or fixed product name.
Use the fork in `../polaris`, with `../lakehouse` as a reference, not a component to copy wholesale.
Use one PostgreSQL **database**, with separate application schemas and roles.

The first release adds metadata reads through the Huron API and existing web session.
It does not add analytical writes, SQL execution, data previews, storage credentials, or direct analytical clients.
Raw collections retain their existing lifecycle, metadata schema and NFS behavior.
An Iceberg table or Icechunk repository is not a Raw collection.

Authority remains [AGENTS.md](../AGENTS.md), [IMPLEMENTATION_PLAN.md](../IMPLEMENTATION_PLAN.md) §§3–9, and the accepted amendments in [docs/web-design.md](../docs/web-design.md).
Polaris remains outside the current product scope. The design owner must approve dated amendments before implementation.
`CONTEXT.md` contains conflicting legacy vocabulary. Reconcile only the affected terms under a separate assignment.
The planning skill's `design/` and `docs/agents/domain.md` paths are absent.
This assignment changes only this file and creates no durable decision record.

## Verified current state

Evidence comes from local working trees, not deployed services. No application tests ran during this planning pass.
The initial pass recorded Huron HEAD `ca7cbf28`, Polaris HEAD `950625734`, and lakehouse HEAD `c650b13`.
This pass reconfirmed Huron HEAD. The fork and lakehouse evidence below remains from the initial pass, not a new verification.
Huron was clean before the initial planning pass. Polaris contains an untracked architecture document. Lakehouse contains modified and untracked reference work.
The earlier review fix started with only `roadmap/polaris.md` untracked in Huron.
This replacement planning pass found the same state: no tracked edits and only this untracked file.
The file contained the concurrency review corrections, but no `Nebula`, `nebula` or `datalake` naming edits.
There was no interrupted rename to revert. This pass preserves the earlier evidence and corrections.

Paths below are Huron-root-relative. Java paths use these prefixes:

- `IC`: `../polaris/extensions/icechunk/src/main/java/org/apache/polaris/service/catalog/icechunk/`
- `JDBC`: `../polaris/persistence/relational-jdbc/src/main/java/org/apache/polaris/persistence/relational/jdbc/`
- `SERVICE`: `../polaris/runtime/service/src/main/java/org/apache/polaris/service/`

| Claim and status | Code, test or command evidence |
| --- | --- |
| **Implemented:** a Huron catalog belongs to one organization. Its name is globally unique. No Polaris link exists. | `src/huron/core/lake/catalogs/models.py:17–29`, `core/metastore/catalogs/tables.py:11–25` under `src/huron/`. `tests/unit/lake/test_schemas_and_catalogs.py:87–123` covers ownership, uniqueness and visibility. |
| **Drift:** `Catalogs.assign_schema` reads the catalog before locking, then writes from that stale value. Concurrent assignments risk reused or reduced versions. Deletion also retains a pre-lock catalog. | `src/huron/core/lake/catalogs/operations.py:121–167`. `src/huron/core/metastore/catalogs/postgres.py:88–99` writes the supplied version without a version predicate. An advisory lock alone does not refresh an earlier read. |
| **Unverified:** existing tests do not prove serialization between catalog-row writers. The memory store hides the pre-lock read race. | `tests/contract/test_postgres_races.py:74–92` tests assignment versus collection metadata, not competing catalog-row writers. `src/huron/core/metastore/store.py:43–63` serializes whole memory transactions. PostgreSQL's catalog lock is in `src/huron/core/metastore/postgres.py:57–61`. |
| **Implemented:** Huron resolves current grants from token groups. Tokens contain no role claim. | `src/huron/core/security/broker/tokens.py:33–57`, `core/security/rbac/authorize.py:66–99` under `src/huron/`. `src/huron/applications/api/authorization/actors.py:16–23` extracts groups. `Catalogs.get/list` construct transaction-local authorizers. |
| **Implemented:** the web calls Huron through a server-held token and request-local client. | `web/src/lib/server/guard.ts:33–58`, `huron-api.ts:103–155` in the same directory. The latter caps responses at 64 MiB. |
| **Implemented:** Huron owns schema `huron`. Alembic compares only that schema and stores its version there. | `src/huron/core/metastore/tables.py:13–16`, `migrations/env.py:31–49`. |
| **Implemented in the fork:** JDBC selects its schema through the datasource. | `JDBC/QueryGenerator.java:40–46`. `AtomicMetastoreManagerWithJdbcBasePersistenceImplPostgresSchemaIT.java:64–85` in the corresponding `src/test/java` package creates a schema and sets `currentSchema`. This is not a shared-Huron-database test. |
| **Implemented in the fork:** Iceberg loads return table metadata. Delegated credentials are a separate option. | `SERVICE/catalog/iceberg/IcebergCatalogHandler.java:1166–1303`, especially the conditional credential fields at 1283–1299. |
| **Implemented in the fork:** Icechunk registration uses Generic Table format `icechunk`. Polaris does not inspect repository contents. | `IC/IcechunkRepositoryCatalog.java:53–60,92–121`. `IC/IcechunkRepositoryCatalogHandler.java:85–98,145–178` separates listing, metadata and credential operations. `IcechunkRepositoryCatalogHandlerAuthzTest.java:179–239` in the corresponding `src/test/java` package checks metadata-only versus data privileges. |
| **Implemented reference, not production proof:** lakehouse selects `polaris_schema` and enables Icechunk. Its explorer combines object kinds. | `../lakehouse/compose.yml:5–10,86–98`, `k8s/polaris-values.yaml:24–44`, `web/src/lib/server/polaris.ts:178–207` in that repository. Compose uses PostgreSQL 18.6 and the `postgres` account. Do not copy that account model. |
| **Implemented reference:** Icechunk history and arrays require storage access beyond Polaris metadata. | `../lakehouse/inspector/app.py:1–9,59–84,173–235`. The inspector explicitly has no authentication. It is not suitable for direct adoption. |
| **Drift:** glossary token roles and schema `lake` do not describe this checkout. **Planned:** Huron analytical integration. | Compare `CONTEXT.md:69–72,114–115` with the token and schema code above. Searches for `polaris\|icechunk` found no Python integration in `src/` or TypeScript integration in `web/src/`. |
| **Drift:** the planning workflow assumes ignored roadmap paths. This checkout does not ignore them. | `git check-ignore -v roadmap/polaris.md` exits 1. `git check-ignore -v --non-matching --no-index roadmap/polaris.md` prints `::`. `git ls-files roadmap` is empty. `.gitignore` has no roadmap rule. |
| **Implemented:** API settings use constructor arguments, environment, YAML, then defaults, in that order. No presentation-name field exists. | `src/huron/applications/api/settings.py:119–162`. `StrictYamlSource` at 195–245 rejects missing files, unknown keys and duplicate keys. `tests/unit/api/test_settings.py` covers precedence and strict YAML. This pass inspected tests without running them. |
| **Implemented:** the web reads environment settings only, lazily at first use. Empty strings count as unset. It has no presentation-name setting. | `web/src/lib/server/config.ts:26–93`, `config.test.ts:35–87,139–156`. The web does not read the API's YAML file. |
| **Implemented:** `/healthz` publishes instance identity, not a name. Web branding is literal text. | `src/huron/applications/api/routes/health.py:17–26`, `routes/v1/schema/common.py:12–22` in the same API tree. `web/src/lib/title.ts:1–4`, `web/src/routes/login/+page.svelte`, `routes/(app)/+layout.svelte` and `routes/+error.svelte` under `web/src/`. |
| **Implemented:** CLI configuration has its own keys and state paths. It has no presentation-name override. | `src/huron/applications/cli/config.py:17–37,86–91`, `state.py:191` in that directory. `pyproject.toml:5–6,32–36` declares distribution, command and package as `huron`. |
| **Implemented:** API configuration changes restart the API. Deployments do not propagate a name to the web. | `docker-compose.app.yml:98–116,146–165`, `deploy/helm/huron/templates/configmap.yaml:7–9`, `deployment.yaml:20–22,39–45` in that template directory. `web.yaml:32–58` there has separate environment settings. `deploy/openshift/kustomization.yaml:12–15` hashes the API ConfigMap. |
| **Implemented:** public documentation bypasses settings, sessions and API calls. Its title is build-time text. | `web/src/hooks.server.ts:29–34`, `web/docs-site/astro.config.mjs:9–25`. Binding exception: `docs/web-design.md` §3.9. |
| **Planned, not implemented:** `datalake` technical names, configurable presentation and mixed analytical browsing. | This roadmap only. Current paths, `HURON_*`, schema `huron`, the `huron` command and the cited source remain real current identifiers. |

## Target and alternatives

### Stable identity and deployment presentation

The 2026-12-18 clarification replaces a fixed Nebula rename with two independent concepts:

- **Technical identity:** `datalake`, fixed across deployments and future presentation changes.
- **Presentation:** an operator-configured label for the deployed application, such as `Nebula` or `Research Data`.

Neither concept replaces `instance_id`. That UUID still identifies the installation to clients and share markers.
Organization names, catalog names and their existing `display_name` fields keep their own meanings.
Polaris, Iceberg and Icechunk retain their upstream names. Never derive remote targets from the presentation label.

The table defines the proposed technical cutover, not changes already present in this checkout.
Later sections retain Huron terminology when naming the current application's responsibilities and inspected interfaces.
Implementation uses their `datalake` counterparts after phase N. Evidence paths and historical records are not search-and-replace targets.

| Boundary | Current identifier and evidence | Proposed target |
| --- | --- | --- |
| Distribution, imports and executable | `huron`, `src/huron/`, `huron.applications.cli.main:main` in `pyproject.toml` | `datalake`, `src/datalake/`, `datalake.applications.cli.main:main`. Update tooling, imports and entry points together. No `huron` or `nebula` executable/import alias. |
| API and client configuration | `HURON_*`, `HURON_CONFIG_FILE`, `/etc/huron/huron.yaml`, `huron.dev.yaml` | `DATALAKE_*`, `DATALAKE_CONFIG_FILE`, `/etc/datalake/datalake.yaml`, `datalake.dev.yaml`. Keep field names unless this design explicitly changes them. No old-prefix fallback. |
| Web configuration and transport | `HURON_API_URL`, `HURON_WEB_*`, `HuronApi`, `huron-api.ts`, `x-huron-fetch` | `DATALAKE_API_URL`, `DATALAKE_WEB_*`, `DatalakeApi`, `datalake-api.ts`, `x-datalake-fetch`. Standard `ORIGIN`, `HOST` and `PORT` remain unchanged. |
| Database ownership | Schema `huron`, `migrations/env.py:38–49`, SQL in `migrations/versions/0001_huron.py` | Schema `datalake`, still separate from `polaris_schema`. Preserve rows and migration history through the explicit cutover below. No presentation-named schema or database. |
| Authentication | Default audience `huron` in API settings, `huron_token` in the exchange response, configured clients `huron-cli` and `huron-web` | Default audience `datalake`, response field `datalake_token`, seeded clients `datalake-cli` and `datalake-web`. Coordinate IdP audience mappers and client consumers. Issuer URLs remain explicit configuration. |
| Browser state | `huron_session`, `huron_oidc_`, `huron_org`, and `huron-*` storage keys | Fixed `datalake` equivalents, preserving cookie security attributes and the HTTPS `__Host-` prefix. Never include the display name in a key. |
| CLI state and storage | XDG `huron/`, marker `.huron` with key `huron`, part suffix `.huron-part` | XDG `datalake/`, marker `.datalake` with key `datalake`, part suffix `.datalake-part`. Use an explicit offline conversion, not automatic dual reads. |
| Seeds and generated names | `huron-base`, `huron-bootstrap`, `huron` reserved segment, Helm chart `deploy/helm/huron/`, image/resource prefixes | Fixed `datalake` equivalents for owned seeds and new resources. Preserve schema IDs and audit history. Inventory collisions and externally managed names before cutover. |
| Paths and user data | Defaults `/projects/huron`, declared roots such as `/data1/huron`, organization/catalog identifiers and metadata | New default `/projects/datalake`. Preserve existing explicit roots, URLs, groups, object locations and user-authored text. Never move data or rename an external identity by string replacement. |

#### Configuration contract

The API owns the label. There is one deployment source, not separate API and web branding settings.
Add the following contract in phase N:

| Item | Required behavior |
| --- | --- |
| Setting | API `Settings.display_name: str`, YAML top-level `display_name`, environment `DATALAKE_DISPLAY_NAME`. Default: `Datalake`. |
| File selection | `DATALAKE_CONFIG_FILE` selects the strict YAML file. An unset or empty selector means no file, as with the current selector. |
| Precedence | Explicit constructor argument → `DATALAKE_DISPLAY_NAME` → YAML `display_name` → default. Constructor arguments remain the test/composition override, not an extra deployment source. |
| Type and bounds | A string of 1–64 Unicode code points, already NFC. Do not coerce a number, boolean, list or null to text. |
| Whitespace and controls | Reject leading/trailing whitespace and all whitespace except internal U+0020 spaces. Reject Unicode categories `Cc`, `Cf` and `Cs`. Reject line/paragraph separators. |
| Invalid input | An explicitly empty or invalid winning value fails API startup. Do not trim, truncate or silently use the default. Name `display_name` or its environment key without echoing the value. |
| YAML strictness | Retain the current unknown-key, duplicate-key, file-existence and mapping checks, even when environment overrides the label. Check the effective field after source precedence. |
| Scope and lifecycle | Installation-wide, operator-owned and public. Read once into API settings. A change requires API restart, not a database write, schema migration or catalog version change. |
| Non-features | No per-user or per-organization override, browser storage, query override, editable API route, custom logo, HTML or theme configuration. |

An example after the technical cutover:

```yaml
# /etc/datalake/datalake.yaml, selected by DATALAKE_CONFIG_FILE
display_name: Nebula
```

`DATALAKE_DISPLAY_NAME=Research Data` denotes a literal environment value here, not an unquoted shell command.
That value overrides the example file. Removing both values restores `Datalake` after restart.
`Nebula` is never the default or a reserved identifier.

Deployment propagation is explicit:

- Helm uses `config.display_name` in the existing API ConfigMap pipeline.
  API `extraEnv` can override it through `DATALAKE_DISPLAY_NAME`, under the same precedence rule.
  Keep the API checksum restart. Do not add `web.displayName` or a second name in `web.extraEnv`.
- Kustomize puts `display_name` in the renamed service YAML. Its hashed ConfigMap restarts the API.
- Local Compose mounts the renamed development YAML and retains the content-hash recreation mechanism.
  Wire an optional `DATALAKE_DISPLAY_NAME` override into the API container without turning an unset host variable into an empty value.
  A host variable does not enter a container automatically. Check unset and explicitly empty cases separately.
- The web keeps its separate environment-only connection/authentication settings. It learns the effective label from the API as described below.
  A label change needs no web rebuild, second configuration edit or IdP client rename.

#### Public propagation and failure behavior

Extend the API's existing public `GET /healthz` response with required `display_name`.
Retain `status`, `instance_id`, `version` and `organizations_managed`, with their current meanings.
Return only the declared `Health` fields, never serialized `Settings`, declarations, credentials or upstream configuration.
The label adds no database, IdP or Polaris call to liveness. Set `Cache-Control: no-store` on this response.
Regenerate `docs/openapi.json` and the web's generated types. FastAPI/OpenAPI titles remain the stable software name `Datalake`.

Proposed web responsibilities:

1. Add a server-only reader in proposed `web/src/lib/server/presentation.ts`, beside the current `config.ts` and `huron-api.ts`.
   It calls `/healthz` at the configured API origin with `globalThis.fetch`, no cookies, no bearer token and no redirects.
   This is an explicit public-read exception to `api(event)`, which requires a session. All domain reads still use `api(event)`.
2. Apply a 1,000 ms total deadline and a 4 KiB streamed response limit, including cancellation on either limit.
   Accept only HTTP 200 with valid JSON and a label that meets the configuration rules. Do not retry within a render.
3. Cache only checked public presentation data per API origin, for 60 seconds. Concurrent refreshes share one pending read.
   On failure, use the previous label until 300 seconds after its successful read, otherwise `Datalake`.
   Cache failure for 5 seconds before another attempt. These rules never cache authorization or user data.
4. A proposed root `web/src/routes/+layout.server.ts` returns only `presentation: { displayName: string }` for this purpose.
   Login and authenticated pages use this same value during SSR and hydration. Do not expose a client or configuration object.
   Track pathname and query dependencies so page navigation reruns this load rather than retaining the first label indefinitely.
   Pages and data responses carrying this value use `Cache-Control: no-store`. The reader owns the bounded application cache, not an HTTP cache.
5. Pass the label explicitly to title/copy helpers and shell components.
   Proposed title signature: `pageTitle(displayName: string, ...parts: readonly string[]): string`.
   Never derive identity, routes, commands, asset URLs or cache keys from this string.

After the API rollout completes, the next successful refresh uses its effective label. The previous successful read can remain fresh for 60 seconds.
An open page changes on its next eligible navigation or full reload, not through polling or a client-only effect.
The label does not enter session records. Changing it requires no sign-out.
An unrelated web restart still ends in-memory sessions under the existing deployment contract.
Missing or malformed `/healthz` branding is a bounded presentation failure, not successful metadata access or an authentication error.
Log a stable cause without response bodies. Do not weaken a failing domain request because branding succeeded or used a fallback.

| Surface | Presentation behavior |
| --- | --- |
| Login, shell and normal page titles | Render the effective label as text, including accessible names. `Sign in to Nebula` is example output. Keep product copy accurate for mixed data kinds. |
| Handled error pages and sign-in status | Use fixed error templates with the checked label, never API `detail` or query text. If root layout data is unavailable, use `Datalake`. |
| Static fatal error page | Use `Datalake` in `web/src/error.html`. It cannot depend on successful settings or API reads. Do not substitute arbitrary HTML at response time. |
| Public `/docs` | Use static `Datalake Docs` and stable `datalake` commands. Preserve the no-settings, no-session, no-API path and existing CSP hashes. Deployment branding of static docs is outside this release. |
| CLI | The command, help, errors and copied web hints use `datalake`/`Datalake`. `/healthz` supplies the public label to clients. CLI help and offline commands need no branding read. |
| Logs, OpenAPI, protocols and upstream names | Keep stable technical names and error codes. Do not interpolate the presentation label into event names, token claims, client IDs or Polaris/Iceberg/Icechunk terms. |

#### Technical cutover versus a later label change

Phase N is a coordinated, breaking Huron → `datalake` cutover. A later display-name change is configuration only.
The plan adds no compatibility package, executable, environment-prefix fallback or dual token/cookie protocol.
Preserving migration history and existing data is not a runtime compatibility alias.

Before cutover, inventory owned technical literals and every persisted or external reference.
Pin deployment images and prepare a tested backup and rollback procedure. Stop API writers and CLI pushes during conversion.
Do not rename the developer's repository directory, existing volumes, remote catalogs or operator-owned resources automatically.

- Database: convert `huron` to `datalake` without losing UUIDs, versions, rows, grants, keys or audit records.
  Preserve Alembic revision IDs, including `0001_huron`. Do not rewrite applied history as a fresh database.
  `migrations/env.py` currently creates the configured schema before reading its version table. A constant change alone can hide the existing history.
  The cutover must find the old version table before migration, refuse conflicting schemas, and put the history in the target schema.
  Recreate schema-qualified function bodies: the initial migration embeds `huron.*` inside PL/pgSQL text.
  Prove both an empty-database install and an existing-database upgrade. Exact sequencing remains a phase N prototype blocker.
- CLI/share state: use an explicit conversion with dry-run, backup and collision checks for XDG directories and marker files.
  Preserve staged work, collection UUIDs, paths, file bytes, marker `instance_id` and organization identity.
  Do not copy old login tokens into active state. Resolve partial pushes before adopting the new part suffix.
  Refuse an existing target marker or state directory with different contents. Never overwrite unknown data.
- Authentication: coordinate API audience, exchange field, clients, web and CLI in one maintenance cutover.
  Invalidate old sessions and require sign-in. Preserve configured issuer URLs unless the operator separately changes them.
  External LDAP group names are data, not rename targets. Seeded client defaults do not authorize changes to an existing IdP.
- Names and seeds: check `datalake`, `.datalake*` and `datalake-base` collisions before applying new reserved names.
  Preserve registered schema IDs and assignments when converting the owned base-schema name.
  Do not rewrite earlier audit actors or user schema documents. A conflict blocks cutover until the owner resolves it.
- Recovery: database, CLI state, share markers, client configuration and images need one tested rollback sequence.
  No runtime auto-migration, automatic reset, mixed-version service fleet or destructive retry is acceptable.

### Mixed catalogs, not catalog types

One organization-owned catalog is the authorization and navigation boundary for Raw, Iceberg and Icechunk data.
Do not introduce an exclusive `raw|iceberg|icechunk` catalog type or separate products for those formats.
The optional Polaris link adds capabilities to that same catalog. Raw data remains usable without a link or during a Polaris outage.
The first release keeps Raw and analytical namespaces as separate trees under one workspace, with explicit kind labels and typed detail pages.
Equal namespace or object text across sources never proves shared identity.

The overview can present all three kinds, but lists and continuations remain source-specific.
Raw metadata schema assignment and completeness apply only to collections, not Iceberg table schemas or Icechunk registrations.
Label counts by kind. Never present a Raw count as the total for a mixed catalog.
Keep Raw search explicit. A combined search or merged namespace listing needs a later pagination and failure contract.
This distinction preserves the mixed-catalog direction without pretending that the three storage models share one lifecycle.

### Ownership and mapping

Use one configured Polaris deployment and one shared **Polaris realm** for the Huron installation.
This is not the company IdP realm and is not a Huron organization.
Huron owns organizations, catalog links, user grants and link audit entries.
Polaris owns analytical namespaces, Iceberg tables and Icechunk registrations.
Icechunk owns repository branches, snapshots and array content in object storage.

Add `Catalog.polaris_catalog: str | None`, stored as nullable `datalake.catalogs.polaris_catalog` after phase N.
Give non-null values a unique constraint. Permit multiple null values and reject empty strings.
The configured deployment and realm define the uniqueness domain. Changing either requires an operator migration, not silent retargeting.
Never infer a link from equal names.

`Catalog.id` is the immutable Huron catalog identity. A deleted name can identify a different catalog after recreation.
Use `Catalog.version` as the **link version** in this design, not a separate counter.
Every catalog-row update increments the value read under the catalog lock, including schema assignment and link changes.
Unlinking advances the version and never resets it. Recreation starts a new version sequence under a new ID.
Schema assignment therefore also invalidates analytical cursors and pending responses. This conservative rule avoids a second version counter.

Example: organization `helio` owns Huron catalogs `sun` and `aurora`.
`sun` can link to Polaris catalog `solar-analysis`. `aurora` can remain unlinked.
Another Huron catalog, including one in `geo`, cannot claim `solar-analysis`.
Raw and analytical namespace trees remain separate even when their names match.

| Alternative | Decision |
| --- | --- |
| One Polaris catalog per Huron organization | Reject for the first release. It combines catalogs that have different grants and requires namespace-level ownership translation. |
| One Polaris realm per organization | Reject unless hard tenant isolation becomes a requirement. It adds realm provisioning and identity configuration without matching current catalog-level grants. |
| Implicit name matching or many-to-many links | Reject. Names do not prove ownership, and shared targets make authorization ambiguous. |
| Direct SQL reads of Polaris tables | Reject. Sharing a database does not share application contracts, transactions or table ownership. |
| Browser-to-Polaris calls or copying lakehouse login | Reject. Keep Huron login and the existing server-only token boundary. |
| Fixed Nebula internals or deriving identifiers from the display label | Reject. A deployment rename must not change imports, authentication, storage or commands. |
| Separate API and web display-name settings | Reject. They can disagree after an environment override. Publish the API's effective value instead. |
| Build-time application branding | Reject for dynamic pages. One web image must serve different deployment labels. Static technical docs retain their explicit exception. |
| An exclusive catalog type per storage format | Reject. One catalog can expose all three kinds without merging their identities or lifecycles. |

### Persistence and link lifecycle

After phase N, keep schemas `datalake` and `polaris_schema` inside the same database.
The inspected checkout still uses `huron`. The naming migration is separate from the Polaris link migration.
Use distinct schema owners, migration identities and runtime login roles for each application.
Runtime roles receive only their own schema usage and required table/sequence privileges.
They receive no cross-schema privileges, public-schema creation, superuser rights or runtime DDL rights.
Select `currentSchema=polaris_schema` for Polaris server and admin jobs.
Keep Alembic and Polaris schema lifecycle separate. Add no cross-schema foreign keys or shared ORM models.
The DBA owns role grants, connection budgets, backups and restore drills.
One database creates a shared failure domain. Its backup is not an atomic backup of object storage.

Proposed link operation:

```text
CatalogLinks.set(actor: Actor, catalog: str, expected_version: int,
                 target: str | None) -> CatalogView  # async
PUT /api/v1/catalogs/{catalog}/polaris-link
    If-Match: "<catalog version>"
    body: {polaris_catalog: string | null}
```

Introduce a platform-only `POLARIS_LINK_MANAGE` privilege. An organization administrator cannot claim arbitrary remote data.
The operator first provisions the remote catalog and its restricted metadata principal through Polaris administration.
The link operation first resolves the visible Huron catalog's immutable ID and checks `POLARIS_LINK_MANAGE`.
It checks target identity and suitability outside the database transaction.
It then follows the catalog write protocol below in a new transaction, using the original Huron ID.
It must not resolve a replacement catalog by name after the remote check.
Remote checks and local writes are not atomic. A failed local write leaves the remote catalog unchanged.
Duplicate links return 409. Stale versions return 412. Missing `If-Match` returns 428.
Unlinking never drops remote registrations or bytes. Require unlinking before deleting a linked Huron catalog.
Remote loss or replacement breaks the link visibly. Never attach a replacement by name without an explicit operator decision.
The identity check remains a prototype blocker because the management schema exposes no stable catalog UUID.

`LinkIdentity` means the configured deployment, realm, target name and approved evidence of the remote catalog's identity.
The identity prototype must define that evidence and its storage and checks.
Name, timestamps and `entityVersion` alone are not yet proof against replacement.
The alternative no-reuse operator invariant needs explicit approval and enforcement evidence.
Local ID/version checks cannot detect a remote replacement by themselves.

#### Catalog write protocol

Every writer of an existing catalog row must use the same protocol.
This includes schema assignment, deletion, link, unlink, relink and future catalog updates, not only `CatalogLinks.set`.

1. Use the name lookup only to identify the immutable `Catalog.id` and check initial visibility.
2. Acquire `tx.lock_catalog(id)`. Then reread the catalog through `tx.catalogs.get(id)` in that transaction.
   Reject a missing ID with 404, even if another catalog now has the same name.
3. Construct a fresh `Authorizer` after the lock wait. Recheck visibility and the operation's privilege against the reread catalog.
   Do not reuse cached authority from the initial lookup.
4. Check any required `expected_version`, current link state and deletion preconditions against the reread row.
   Deletion returns 409 while the current row has a link, even if the initial lookup had none.
5. Build an update from the reread row, preserving unrelated fields. Set its version to that locked version plus one.
   For deletion, delete only that same ID and its grants after all checks pass.
6. Commit the change and its audit entries in the same transaction. Schema assignment keeps recompute in that transaction.

Creation has no existing row to reread. It inserts a new ID, version 1 and a null link under the name uniqueness constraint.
Inventory all catalog-row writers and store callers in phase 1. No administrative or adapter path may bypass this protocol.
Keep the lock order catalog → collection → files. Never hold a database transaction or lock during Polaris I/O.

### API boundary and live authorization

```text
browser → SvelteKit api(event) → datalake API → Polaris REST
                                  ↓            ↓
                              PostgreSQL, one database
                              datalake | polaris_schema
```

Place domain reads and their port in proposed `core/lake/analytics/`.
Place the REST adapter in proposed `core/metastore/polaris/`, consistent with the current adapter boundary.
The API lifespan owns its bounded `httpx.AsyncClient` and closes it on shutdown.
Use frozen domain values, edge-only Pydantic models, and explicit constructor dependencies.

Proposed service signatures, all async:

```text
Analytics.namespaces(actor: Actor, catalog: str, parent: tuple[str, ...],
                     cursor: str | None, limit: int) -> Page[AnalyticalNamespace]
Analytics.objects(actor: Actor, catalog: str, namespace: tuple[str, ...],
                  kind: AnalyticalKind, cursor: str | None, limit: int) -> Page[AnalyticalObject]
Analytics.detail(actor: Actor, catalog: str, namespace: tuple[str, ...],
                 kind: AnalyticalKind, name: str) -> IcebergDetail | IcechunkRegistration
```

Expose corresponding GET routes under `/api/v1/catalogs/{catalog}/analytics/`: `namespaces`, `objects`, and `object`.
Use repeated query values for namespace levels and an explicit `iceberg|icechunk` kind.
Do not force Polaris names through Huron's dotted Raw identifier grammar.
The adapter alone translates namespace tuples to Polaris's unit-separator encoding.
Each object kind has its own cursor. Bind every analytical cursor to all of these values:

- Immutable Huron `Catalog.id`.
- Complete `LinkIdentity` and link version (`Catalog.version`).
- Listing operation, namespace tuple and object kind where applicable.
- Opaque upstream continuation.

After checking visibility, reject a mismatched cursor with 400 `INVALID_CURSOR` before any Polaris call.
Matching names or version numbers never make a cursor transferable between catalogs.
Unlink/relink and deletion/recreation invalidate old cursors, even when the target name returns to its earlier value.
Never treat a cursor as authorization or an upstream URL. These new routes need no legacy cursor compatibility.

Every request resolves the link and requires current `CATALOG_READ` through a fresh Huron authorizer.
Hidden catalogs answer 404 before any Polaris call. An unlinked visible catalog has no analytical capability.
Capture `(Catalog.id, LinkIdentity, Catalog.version)` before the upstream request.
Before returning its result, open a fresh transaction and lock the original Huron ID. Reread that ID and construct a new authorizer.
Recheck visibility and current `CATALOG_READ`. Compare the complete captured binding with the current link.
Never authorize an old result by resolving only the route name or comparing only versions.
Apply this check to list pages, their continuations and detail responses.

A missing or hidden original catalog returns 404. A changed link or version on a still-visible catalog returns 409 and requires a fresh read.
Discard the upstream result in both cases, even if a replacement has the same name and version.
A revocation committed before the final authorization check prevents the delayed response.
A link change committed before the final locked reread also prevents it.
These checks define local acceptance, not atomicity with Polaris or cancellation after the checks.
Requests after a committed grant revocation must fail with the same still-valid token.
Group membership remains a sign-in snapshot under existing D-10. Do not claim live LDAP revocation.

Use server-held Polaris service credentials with explicit metadata privileges on linked catalogs only.
They must have no root, grant-management, write, credential-vending or data-read privileges.
Huron catalog readers can see all analytical metadata in their linked catalog.
This is an explicit policy choice, not an intersection with individual Polaris user permissions.
Do not link a catalog that needs finer metadata isolation under this policy.
The adapter omits delegation headers and never calls credential endpoints.
Return allowlisted metadata fields, not upstream configuration, credentials, arbitrary properties or error bodies.

Iceberg details include schema, partition/sort definitions and bounded snapshot summaries from the table metadata response.
Represent 64-bit snapshot identifiers as strings before JSON reaches JavaScript.
Icechunk details include the registered name, location and approved properties only.
Do not label a registration as an initialized or readable repository.

Use bounded pages, deadlines, response bytes and field counts. Never drain every upstream page to populate one screen.
Keep the existing 64 MiB web ceiling and stricter metadata rendering bounds.
Prototypes must settle adapter limits and cancellation behavior before phase planning.
Use stable Huron errors: upstream outage/authentication failure → 503, invalid upstream payload → 502, absent object → 404.
Do not translate a service credential failure into a user 401 or silently return an empty list.
Render disabled Icechunk capability separately from an empty namespace. Do not silently fall back to Generic Table endpoints.
Keep authorization decisions uncached across requests and metadata private/no-store.
Record link changes transactionally. Correlate remote reads with Huron actor/request identifiers without logging tokens.

### Web and later access

Keep one shell, organization switcher and mixed-catalog workspace, with the configured presentation name.
Add an Analytical data area with separate Iceberg and Icechunk lists and detail pages.
Use `api(event)` for domain reads and generated `$api/types` aliases for API types. Return bounded, serializable page models.
The public presentation read is the explicit exception above, not another route to domain data.
Preserve text-only rendering, `resolve()` links, keyboard access and fixed error copy.
Do not merge analytical objects into Raw collection counts or existing Raw search results.

Later Icechunk inspection needs repository-scoped read credentials and a separately approved, authenticated service boundary.
Later direct clients need issuer/audience/JWKS checks, explicit grant translation, refresh behavior and a measured revocation bound.
The fork's `SERVICE/auth/external/mapping/DefaultPrincipalRolesMapper.java:38–44` maps identity roles, not Huron live grants.
Adding JWT role strings alone therefore does not meet the authorization requirement.
Already-vended storage credentials can remain valid until expiry, as the fork's `site/content/in-dev/unreleased/icechunk-repository.md:408–417` explains.

## Phase sequence

Run phases 0 → N → 1 → 2 → 3 in order. Optional phases 4 and 5 depend on phase 3, not on each other.
This roadmap proposes work and records no completed phases.
Phase N replaces owned Huron technical paths and their obsolete branding assertions, without compatibility aliases.
Keep historical evidence and migration revision IDs. Update behavioral tests rather than deleting them to accommodate the rename.
Phases 1–3 need no automatic Raw projection or further deletion of existing product paths.

| Phase | Likely ownership and coherent end state | Observable acceptance |
| --- | --- | --- |
| 0. Decisions and probes | This roadmap, separately authorized binding amendments, and isolated prototype evidence. | Approve naming, presentation scope, mixed catalogs, mapping and metadata policy. Resolve every phase N and phase 1–3 blocker below. Establish ignored prototype paths before any experiment. |
| N. Stable identity and presentation | Package/CLI rename, API settings and health schema, web presentation reader/layout/copy, deployment inputs, generated contracts, migration/conversion tooling and tests. | Install and run as `datalake` with no old aliases. Prove default, configured and overridden labels across one unchanged web image. Pass the migration and presentation cases below. Static docs remain public without an API. No data loss or display-name-dependent identity. |
| 1. Database and links | DBA provisioning, `docker-compose.app.yml`, `deploy/`, catalog models/operations/stores, `migrations/`, audit, API link route, and matching tests. | Both services use the same database with distinct schema roles. Wrong-schema access fails. Both survive restart. Two concurrent claims yield one link and one 409. Null links coexist. All catalog writers pass the PostgreSQL race cases below. Version conflicts and unlink/delete rules pass. |
| 2. Metadata API | Proposed analytics domain and Polaris adapter, API settings/lifespan/routes/schema, `docs/openapi.json`, and unit/contract/integration tests. | Seed two organizations with separate links and both object kinds. Prove paging, encoding, credential-free responses, same-token revocation, disabled feature, timeout and malformed-response behavior. Prove cursor and delayed-response isolation through the identity cases below. Raw routes work during a Polaris outage. |
| 3. Main frontend | `web/src/lib/api/`, server client/load models, catalog analytical routes, relevant design components, `web/e2e/`, and `docs/web-design.md`. | Browse Raw, Iceberg and Icechunk in one catalog through the existing login flow. Keep the configured label consistent. Test direct links, organization isolation, unlinked/empty/error states, exact identifiers, no-script behavior and safe serialization. No browser Polaris calls or credential exposure. |
| 4. Optional inspection | New design and prototype first. Do not import the lakehouse inspector unchanged. | Authenticated bounded reads of branches, snapshots and array metadata, with no unrestricted endpoint or location input. Data sampling requires a separate decision. |
| 5. Direct clients | Separate security and client phase after metadata delivery. | Iceberg and Icechunk clients prove least privilege, cross-catalog denial, credential refresh and the approved revocation bound. No release based only on JWT claims. |

### Required naming, presentation and migration tests

Phase N must extend existing behavior coverage, including API settings, OpenAPI snapshots, web configuration, title helpers and shell/login/error tests.
The final mixed-catalog cases below belong to phases 2–3, after analytical reads exist.
Use `tests/contract/test_migration.py` and the schema-map check as starting points for the database boundary, not proof of conversion today.
Add focused tests for the new public reader and conversion workflow. No tests for these new contracts ran in this planning pass.

- Configuration: cover default, file, environment and constructor precedence, including an environment override of the file's example name.
  Distinguish missing from explicit empty. Test null, numeric/boolean values, unknown/duplicate YAML keys, absent files and non-mapping input.
  Test 1, 64 and 65 code points, including non-BMP characters, NFC/non-NFC text, surrounding/internal whitespace, controls and format characters.
  Invalid effective values must refuse startup without printing the input. Neither old prefixes nor a web-only name may change the effective label.
- Health and propagation: assert the exact public field allowlist and unchanged instance UUID, version and managed-mode fields.
  Prove no authentication, database, IdP or Polaris dependency for the label read. No cookie or bearer credential may reach it.
  Test non-200 status, invalid JSON, missing/invalid label, redirect, timeout and the 4 KiB boundary.
  Prove stream cancellation, one pending refresh per origin and no per-render retry.
  Control the clock at the 60-second freshness, 300-second stale limit and 5-second failure-cache boundaries.
- UI: run one build with `Datalake`, `Nebula` and a different label with spaces and Unicode.
  Check login, shell, titles, accessible names, handled errors and SSR-to-hydration equality, with and without scripts.
  Test markup-looking text as literal text, not HTML. Check the 64-code-point label for wrapping and whole focus rings.
  A query, organization switch or local-storage value must not override the label.
  A label-only API restart must leave a signed-in web session usable and update its next eligible server load.
  Use persistent signing keys for this case, not a memory-store restart that discards the installation's state.
  An unavailable API must yield the specified stale/default label without hiding domain failures.
  An early layout/configuration failure and `error.html` use `Datalake`. `/docs` still works without settings, cookies or API calls.
- Identity isolation: compare two labels against the same configured instance.
  Package names, commands, paths, markers, cookies, token claims, URLs, grants, catalog IDs/versions and Polaris links must remain identical.
  Generated CLI hints must always invoke `datalake`, even when the page says `Nebula`.
  Replacing the label must not update domain rows, emit domain audit events or invalidate analytical cursors.
- Migration: test fresh installation and upgrade of a populated pre-cutover database, then restart and rerun the migration.
  Compare all object UUIDs, relationships, versions, grants, files, signing keys and audit history before and after conversion.
  Exercise both sibling-exclusion triggers and every schema-qualified query against `datalake` after conversion.
  A conflicting target schema, base-schema name, reserved segment, XDG directory or marker must stop without changing unknown data.
  Test dry-run, interrupted conversion, safe retry and rollback with staged work and a partial-push case.
  New clients reject old token/cookie formats. Reauthentication with the new audience/client setup must succeed.
- Deployment: render Helm and Kustomize and resolve Compose with the default, a file label and an environment override.
  Extend Helm's strict `values.schema.json` for `config.display_name` without permitting unrelated keys or secrets in that file.
  Check unset versus empty Compose input, API restart/hash behavior, and the absence of a second web branding value.
  Prove the web reads the API's effective value even when it differs from the YAML file.
- Mixed catalogs: seed one catalog with all three kinds and another without a Polaris link.
  Check kind-specific counts, independent namespace collisions, paging and Raw-only schema validation/search.
  A disabled extension or Polaris outage must not hide Raw data or appear as an empty successful analytical list.

### Required concurrency and identity tests

Phase 1 requires real PostgreSQL contract races, extending `tests/contract/test_postgres_races.py` or a focused sibling.
Use separate connections, explicit transaction barriers and bounded waits. Do not rely on sleeps or memory-store serialization.
Force the initial lookup before another writer commits, then release the waiting writer to acquire the lock and reread.
Assert committed rows, versions, audit entries and public outcomes, not only lock calls.

- Two schema assignments must advance the catalog version twice. Each audit entry must name the actual preceding schema.
- Race schema assignment with link, unlink and relink in both lock orders.
  Successful writes must preserve each other's fields and advance versions without reuse or regression.
  A link writer with a stale `If-Match` must return 412 without changes or audit entries.
- Race linking with deletion in both orders. A committed link prevents deletion with 409.
  A committed deletion makes the waiting link writer return 404 without an orphan link or success audit.
- Race schema assignment with deletion in both orders. If deletion commits first, assignment returns 404 without recompute or success audit.
  If assignment commits first, deletion checks its committed state before applying the deletion rules.
- Delete and recreate a catalog between a waiting writer's initial lookup and locked reread.
  Assignment, deletion and link operations must reject the missing original ID. They must not change or audit the replacement.
- Race two catalogs claiming the same target. The unique constraint must leave one link and one 409, with no partial audit.

Phase 2 requires cursor and delayed-read tests against the real PostgreSQL store, with a controlled Polaris network boundary.

- Reuse a cursor across two readable catalogs, including catalogs in different organizations, with matching numeric versions and namespace/kind values.
  Expect 400 before any upstream call, even when the actor can read both catalogs.
  Repeat after unlinking the source catalog and linking the same remote target to the other catalog.
- Reuse a cursor after unlink/relink to the same target and after Huron deletion/recreation with the same name and numeric version.
  Expect 400 for a visible replacement. Include namespace lists and both object kinds.
- Delay each list/detail response while committing a revocation, link change, unlink/relink, schema assignment or Huron deletion/recreation.
  Release the response only after the mutation commits. Use the same token, including a case that can read the replacement catalog.
  Expect the specified 404 or 409 and no old metadata or continuation.
- Exercise same-name remote recreation against the approved identity detector, or prove the approved no-reuse control refuses recreation.
  No unchanged local ID/version may make a remote replacement acceptable. Missing replacement evidence blocks phase 2.

### Validation and coordination

Applicable gates for phases N and 1–3:

- Huron Python changes: root `make gate` and `uv run pytest -m integration`.
  Set `HURON_TEST_DATABASE_URL` to a disposable PostgreSQL 18 server for the gate and integration tests.
  Preserve the 90% coverage floor, touched-line obligations, import contracts and complexity thresholds. Both radon commands must print nothing.
  Phase N must retarget package, coverage and import-linter paths to `src/datalake` without reducing checked source or adding exclusions.
  Retarget the test-database setting to `DATALAKE_TEST_DATABASE_URL` in both fixtures and operator instructions during that cutover.
- Web changes: from `web/`, `npm run check`, `npm test`, `npm run lint`, `npm run build`, and `npm run test:e2e`.
  Require zero check errors and warnings. Inspect captures at 390×844, 816×900 and 1440×900, in both themes.
  Include 1024-wide Explorer checks when affected, forced colors, keyboard focus, long content and overflow checks.
  Use the three local web skills before implementation. The unavailable Svelte autofixer remains reported as not run. Do not install it.
- Deployment changes: `docker compose -f docker-compose.app.yml config --quiet`, followed by isolated migration/restart/restore and privilege-denial probes.
  Phase N also requires `helm lint` and `helm template` for `deploy/helm/datalake` with its renamed example values.
  Run `kubectl kustomize deploy/openshift`. Keep rendered output in the phase's claimed ignored directory, not on a live cluster.
  Resolve exact deployment probe commands in the executable phase plan. Do not operate the developer's existing stacks.
- Every phase: root `git diff --check`, checks of new untracked text, and evidence against acceptance.
  Documentation changes use `make docs-check` and the applicable STE check.
  The workflow's `make docs` and `pytest -m unit` examples do not match this checkout's Makefile and markers.

Proposed coordination dictionary, subject to the parent's approval:

| Exact resource | Meaning |
| --- | --- |
| `plan:polaris` | `roadmap/polaris.md` only. |
| `prototype:polaris` | Proposed `roadmap/polaris-prototypes/`, including source copies, receipts and private state. Requires an ignore rule first. |
| `service:polaris-probe` | Proposed isolated compose project `huron-polaris-probe`. Loopback ports: PostgreSQL 15432, Polaris 18181/18182, object storage 19000/19001. No existing volumes or credentials. |
| `*` | Exclusive product work and shared validation outputs across all affected repositories, caches, services and browser sessions. |

Planning uses `implementation/planning`, writing `plan:polaris`. Subject review uses `verification/review` with the same resource read claim.
An isolated prototype writes both prototype resources and reads the plan. It cannot mutate live source or configuration.
Product work uses `implementation/code`, maximum profile, and `*:write`. It excludes all other work.
Baseline/review checks also claim `*:write` here because they mutate shared output and services.
The parent must approve narrower resources before allowing overlap. Claims coordinate work and are not a sandbox.
Sequence writer → terminal review → fix. Report progress at least every 15 minutes, including validation, and report blockers immediately.
The parent owns recovery. Reconcile active processes and claims before restart. Never resume manually, replay uncertain work or steal stale locks.
After tooling changes, stop dispatch and restart the host before checking its loaded schema.

## Prototype questions

All experiments are future, ignored, throwaway work. No prototype runs against existing Huron or lakehouse resources.
Put results under `roadmap/polaris-prototypes/<question>/`, with commands, versions, exits and redacted evidence.

| Question / prerequisite | Smallest experiment | Pass or stop condition |
| --- | --- | --- |
| Technical identity cutover / phase N | Use a disposable current-schema database and copied CLI/share state. Exercise Alembic version-table relocation, schema-qualified triggers, state/marker conversion and rollback. | Fresh install and populated upgrade preserve identity and data, with no dual runtime aliases. Refuse collisions without writes. Prove migration entry order before changing `SCHEMA`. A rename-only text patch is not evidence. |
| Public presentation / phase N | Test the proposed reader against a controlled health server with fake time. Trace root-layout, login and error rendering in an isolated copy. | Prove bounds, cache boundaries, SSR/hydration equality and fixed early-error fallback. Docs remain independent. Record any required binding amendment before executable phase planning. |
| Shared database / phase 1 | Run both migration owners and both restricted runtimes against one disposable PostgreSQL 18 database. | Restart, schema comparison and denied cross-schema operations all pass. No public objects, runtime DDL, or shared superuser. Otherwise revise provisioning. |
| Link identity / phase 1 | Inspect management responses and restricted-principal visibility. Drop/recreate a disposable catalog with the same name. Race two local link claims. | Define a trustworthy replacement detector or an explicitly approved no-reuse operator invariant. The management contract has name/timestamps/version, not UUID (`../polaris/spec/polaris-management-service.yml:864–910`). No silent replacement is acceptable. |
| Metadata-only privileges / phase 2 | Read one Iceberg table and one Icechunk registration as a metadata principal. Attempt writes and both credential APIs. Revoke access, change links and recreate the Huron catalog during delayed reads. | Metadata succeeds without delegated credentials. Every prohibited operation fails. Final checks reject revoked authority or changed catalog/link bindings. A readable same-name replacement cannot authorize an old response. No root fallback. |
| Encoding, paging and bounds / phases 2–3 | Include nested and unusual names, empty pages with continuation, multiple pages, large schemas and snapshot IDs above 2^53. Reuse cursors across catalogs, unlink/relink and Huron recreation. Disable Icechunk and inject timeouts. | Round-trip identities without collision or precision loss. Reject mismatched catalog IDs and link identities/versions before upstream calls. Bound requests, bytes and elapsed time. Preserve valid continuations and distinguish absence, disabled capability and failure. Record exact limits. |
| Direct-client authorization / phase 5 only | Use disposable identities to test external OIDC and live-policy options, grant changes, token expiry and storage refresh. | Demonstrate the approved revocation bound and denial across catalogs. If only stale claim mapping works, keep direct clients blocked. |

## Decisions and blockers

- **Design owner:** approve the `datalake` cutover, presentation scope, public health-read exception and mixed-catalog behavior.
  The user selected stable internals and configurable presentation. This roadmap proposes their precise contract, not a binding amendment.
  Approve shared realm, unique optional catalog link, platform-only linking and catalog-wide metadata visibility.
  Amend `IMPLEMENTATION_PLAN.md` §3 and the affected `docs/web-design.md` sections before code.
  Naming affects binding package, persistence, configuration and CLI sections. Presentation affects web §§3.1, 3.5–3.6, 3.9 and shell/login/error copy.
  Decide the durable record location and reconcile affected `CONTEXT.md` terms separately.
- **Repository owner:** authorize roadmap exclusion. This file is intentionally untracked and currently **not ignored**.
  No ignore file changes belong to this assignment. Prototype dispatch stays blocked until ignore rules cover its artifacts.
- **DBA and fork owner:** prove shared-database least privilege, runtime bootstrap permissions, supported PostgreSQL version and backup/recovery procedure.
  Pin a fork commit/image digest. Source presence does not prove an installed image contains the extension.
- **Release, storage and identity owners:** approve the phase N inventory, maintenance window, collision policy, migration entry order and rollback evidence.
  No existing-state reset or external resource rename follows merely from the word `datalake`.
- **Security owner:** approve metadata visibility and solve replacement detection before linking sensitive catalogs.
  Prove service credentials cannot vend data access. Decide direct-client authority and expiry limits only in the later phase.
- **Phase planner:** resolve exact paths, probe commands, output claims and accepted amendments from evidence.
  Include every catalog writer and the required PostgreSQL race and identity cases. A new link handler alone cannot establish version safety.
  Include the full phase N naming/configuration surface and generated consumers. Split implementation slices without introducing unsupported mixed-version operation.
  Do not adopt unavailable workflow commands or weaken gates. Missing infrastructure blocks qualification.

## Review and next step

### Design review corrections (2026-12-18)

The assignment supplied these review gaps. This edit fixes the proposed design, not the product code.

| Review gap | Correction and required evidence |
| --- | --- |
| The link design assumed a safe shared catalog version. Existing `Catalogs.assign_schema` uses a pre-lock read, and deletion does not reread after locking. | Require the common catalog write protocol for every existing-row writer. Preserve fresh fields, versions and audit state. Phase 1 must prove assignment/link/delete interleavings with real PostgreSQL. The existing code remains unchanged. |
| Cursor and delayed-read checks named a version but omitted immutable local identity and complete link identity. Equal versions and reused names can identify different catalogs. | Bind both checks to `Catalog.id`, `LinkIdentity` and `Catalog.version`. Phase 2 must reject cross-catalog reuse, unlink/relink and same-name recreation, even for an actor who can read both catalogs. |
| Memory tests cannot establish PostgreSQL locking behavior, and remote names do not prove identity. | Require deterministic real-database races and an approved remote replacement detector or enforced no-reuse invariant. Remote replacement safety still needs prototype evidence. |

### Worker self-check

This is a worker self-check, not independent review. No delegation or product implementation occurred.
Planning checks cover the template, cited source, ignore status, prose, links and whitespace only.
Application gates are not applicable to this roadmap-only edit. This plan claims no application pass.
This file is outside `make docs-check` input paths. Use the targeted link and STE checks below for this edit.

### Replacement planning check (2026-12-18)

This pass preserves the earlier concurrency corrections and adds the naming, presentation, cutover and mixed-catalog contracts above.
It makes no claim about the interrupted worker's completion beyond the inspected file state.
No dispatch profile or configured provider effort appears in this assignment. This remains planning, not maximum-profile product qualification.

Self-check commands run from the Huron root:

| Command | Outcome |
| --- | --- |
| `git diff --check` | Exit 0. |
| `git diff --no-index --check -- /dev/null roadmap/polaris.md` | Exit 1 for the new-file difference, with no whitespace diagnostics. |
| `python3 -B .claude/skills/asd-ste100/scripts/ste-lint.py roadmap/polaris.md` | Baseline and final: exit 0, zero findings, baseline allowance 0. No suppressions. |
| `python3 -B scripts/check_links.py roadmap/polaris.md` | Exit 0. |
| `git status --short --untracked-files=all` | At entry and after this edit: only `?? roadmap/polaris.md`. No product or reference worktree changes. |

Next: request design-owner review. Resolve roadmap exclusion before requesting `/prototype` for the phase N and phase 1–3 questions.
Use its measured results with `/implementation-plan` to produce executable phases N and 1–3.
Keep inspection and direct clients deferred. Unresolved blockers prevent implementation, not further planning.
