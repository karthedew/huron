# Architecture

The CLI and web app use the same API to read and change collection metadata.
PostgreSQL holds the catalog, schemas, accounts, grants, audit history and search index.
The API can serve ranked text searches without a separate search service.
Deployments can add shared web sessions, a cache and search by meaning independently.

[Explore the system maps](/docs/maps/), [follow a request](/docs/tour/), [estimate a rollout budget](/docs/scaling/) or [try a first contribution](contributing.md).

## Components

<figure class="architecture-components system-map">
  <a href="/docs/maps/">
    <img src="../web/docs-site/public/diagrams/archify-catalog.svg" width="1199" height="753" alt="The browser calls SvelteKit. The web server and CLI call FastAPI. Lake operations use the metastore to reach PostgreSQL. The directory owner creates paths on NFS. A separate reader opens files." />
  </a>
  <figcaption><a href="/docs/maps/">Explore the 18 components</a> and their source files. Follow the green arrows for catalog requests. Purple arrows show workers that poll PostgreSQL.</figcaption>
</figure>

The CLI and web sign in with the company OIDC provider. Each exchanges its company ID token at the
API for a Huron token. The API verifies the ID token. The deployment selects internal grants, a verified group claim or the directory.

| Part | Runs on | Does |
| --- | --- | --- |
| `huron-api` | One process per API pod | Exchanges tokens, checks grants and runs catalog operations through a connection pool. |
| PostgreSQL | OpenShift or a managed server | Stores records in the `huron` schema. Updates the search index when records change. |
| `datalake` CLI | A user's machine | Browses records, publishes metadata and administers grants and schemas. |
| `huron-web` | Node.js, next to the API | Manages sessions, calls the API and serves public documentation at `/docs`. |
| Shared sessions | Dedicated Valkey instance | Lets any web replica serve a signed-in user. |
| Optional API cache | Process memory or a separate Valkey instance | Reuses resolved schema versions and query vectors. |
| Indexer | Worker pod for hybrid search | Reads jobs from PostgreSQL and saves collection vectors. |
| Embedding service | Internal endpoint for hybrid search | Converts search text and selected collection fields to vectors for comparison. |
| Company OIDC provider | External | Issues the company ID token that the CLI and the web exchange. |
| Group directory | Optional external service | Answers `GET <group_directory_url>/users/{username}/groups` with `{"groups": [...]}`. |
| Directory owner | One Linux worker per profile | Creates directories and sets permissions on a writable NFS mount. |
| File reader | Private Linux service | Verifies directory identity and streams files from a read-only mount. |
| Raw storage | External | Holds data and enforces direct access through the writer group. |

## Managed NFS directories

A storage profile connects one organization to a dedicated NFS volume.
A Platform Admin [binds the profile](operator.md#optional-nfs-directories-and-downloads) before anyone creates a catalog.
The binding reserves the organization directory. Child resources inherit directory management from their immediate parent by default.
For a catalog or namespace, `backend: polaris` skips the directory request and its parent readiness check.
The API requires `polaris_enabled` for this choice. A local record alone establishes no native link.

1. **Reserve the path.** The API checks that the parent directory is ready.
   It saves the new resource and a pending directory request in the same PostgreSQL transaction.
2. **Create the directory.** One directory owner per profile polls PostgreSQL.
   It checks the parent path, creates the directory on its writable NFS mount and verifies ownership and permissions.
3. **Report the result.** The owner records **Ready** or **Blocked** in a new transaction.
   The API requires **Ready** before it reserves a child directory or activates a bound collection.

The [directory creation diagram](concepts/how-huron-works.md#where-metadata-and-files-live) shows how the API coordinates this work through PostgreSQL.
The directory owner is the only backend service that needs write access to NFS.
For a download, the API checks access and calls a private reader with a read-only mount.
[Direct file copies](user-guide.md#files-on-managed-storage) use the contributor's NFS permissions.

## Polaris metadata and registration

The API checks the caller's catalog access and the local link before contacting Polaris.
A dedicated metadata principal lists candidates. The API checks individual grants and identities before showing a name.
It checks current catalog access and the binding revision again before returning the result.
No PostgreSQL transaction stays open during a Polaris request.
An unavailable reader affects only that backend. A collection in the same catalog can still serve files.

A separate worker processes one approved hierarchy request at a time.
It can create a namespace or register an Icechunk repository under a linked namespace.
The worker commits its dispatch decision under the same locks as grant changes.
After a lost reply, it checks the original registration without repeating the create operation.
Neither process can issue storage credentials. Tools initialize repositories and write data separately.
See the [operator procedure](operator.md#optional-nfs-directories-and-downloads) for the independent switches and service identities.

## The service

`huron-api` is a FastAPI application (`src/huron/applications/api/`). Uvicorn starts it as
`huron.applications.api.main:app` on port 8080. The service is asynchronous: it uses asyncpg for
PostgreSQL and `httpx.AsyncClient` for the OIDC provider and the group directory.

The routes are these:

- `/api/v1/...`: the catalog, grants, schemas, search, audit and token exchange.
- `/healthz` reports liveness, version, `instance_id` and `organizations_managed`.
- `/readyz`: readiness. It answers 503 until the database and the signing keys are usable.
- `/metrics` provides [Prometheus metrics](#monitoring) when the operator sets a bearer token.
- `/.well-known/openid-configuration` and `/jwks.json`: discovery documents, so that other systems
  can check Huron tokens.

Every error leaves the service as an RFC 9457 problem document with a stable code.
[API error codes](api-errors.md) lists the codes.

At startup the service builds one runtime object (`runtime.py`). The runtime connects the store
and runs the bootstrap. It then composes the lake operations and makes the token checker and the
group directory client.

The bootstrap (`core/lake/bootstrap.py`) takes the bootstrap and platform locks in one transaction.
Replicas that start together take turns. The API refuses an older authorization revision.
It also refuses different authorization settings at the current revision.
For the first revision and each increase, the API does these steps:

1. It seeds the `huron-base` schema.
2. It records the revision, administrators, identity policy and declared names in `huron.authorization_config`.
   It replaces the previous startup grant and keeps independent grants.
3. It makes sure that a current signing key exists.
4. It reconciles the declared organizations (see [Configuration](#configuration)).

A second run with the same revision and authorization settings writes nothing.
Each increase adds an `authorization.change` audit entry. Failed reconciliation rolls back the entire transaction.
Running replicas resolve the configured account and check the identity policy in the same query as the grants.
An incompatible policy gives no roles. See [Authorization revisions](operator.md#authorization-revisions) for upgrades and rollback.

The service has three packages in `core`:

- `core.lake` is the domain. It has one package for each area: organizations, catalogs,
  namespaces, collections, schemas, discovery, storage and audit. Each operation takes the actor and checks the
  privilege of the actor in the same transaction as the change.
- `core.security` has two parts. `broker` checks company ID tokens, gets the groups of the user,
  and issues and checks Huron tokens. `rbac` holds the five roles, their privileges and the
  `Authorizer`, which resolves group and user grants at their scopes.
- `core.metastore` holds the adapters of the lake ports. `PostgresStore` uses asyncpg and
  hand-written SQL. `MemoryStore` keeps the same data in memory. The setting `store` (`postgres`
  or `memory`) selects one. The unit tests and the web's end-to-end stack use the memory store.

Every store passes the same contract test suite, against PostgreSQL and against the memory fake.

## Requests and authorization

Each request to `/api/v1` carries `Authorization: Bearer <Huron token>`, except the token
exchange. The service checks the token with its key ring. It then makes an actor from the
account ID, username, display name and groups. The lake operation checks the current grants for
that account and its groups.

These rules follow from that design:

- The next request cannot use a revoked grant.
- Group membership comes from the token. A membership change takes effect at the next token exchange.
- An object that the actor cannot see answers 404, not 403.

The service reloads the key ring at most every `key_cache_seconds` (60 by default). Thus a key
rotation reaches every replica within that time. [Who has access](user-guide.md#who-has-access)
describes the roles from the view of a user.

### Write authorization and lock order

Each write takes effect at commit. PostgreSQL holds all the locks below until commit or rollback.
The memory store serializes whole transactions. Lookups before a wait identify the original target and parents.
They cannot authorize the write. After waiting, the service checks the IDs, current grants and preconditions again.

1. Take the resource lock if the operation needs one. Startup takes the bootstrap lock.
   Organization edits, deletion, grants, catalog creation, storage binding and organization schema publication use the organization ID.
   Catalog edits, deletion, schema assignment, namespace changes and collection creation use the catalog ID.
2. Lock the applicable grant scopes in order from platform to organization to catalog.
   Each scope has a separate advisory key even when it has no grant rows.
   Ordinary writes take shared locks. Grant changes and scope deletions take an exclusive lock on the target and share its ancestors.
   Both group replacement and direct account changes follow this rule. Catalog grants need only the grant locks.
   Startup takes exclusive platform access for reconciliation. It needs no organization or catalog locks.
3. Take collection or directory row locks where needed. Check the current policy and revision before changing the record.
   Keep the change and its audit entries in the same transaction.

The first transaction to lock the conflicting grant scope decides the order.
If a revocation commits first, the waiting request must still have sufficient authority from another grant.
Otherwise the service returns 404 for a hidden target or 403 for insufficient privileges. It records no successful change.
If the write succeeds first, its audit entry precedes the revocation. Group replacement also checks the previous direct group set under the lock.

Organization creation, platform schema publication and signing key rotation share the platform grant lock.
Collection edits, activation, deletion and schema review use the collection's catalog and its ancestors.
Directory retries and file access audits use the recorded owner scopes. Filesystem work runs outside the database transaction.
The owner processes previously authorized reservations. Token exchange records the verified account without assigning roles.

## The CLI

The CLI (`src/huron/applications/cli/`) is a synchronous Typer application. It talks to the API
over HTTPS with `httpx`. It keeps its settings, tokens, selected collection and metadata drafts on
the user's machine. Every hierarchy or metadata change goes through the API.

## The web

`huron-web` (`web/`) is a SvelteKit application on Node.js (adapter-node), on port 3000. It is a
backend for the browser: the browser talks only to the SvelteKit server, and the server talks to
the API.

The browser holds an opaque session ID in an HttpOnly cookie. The Huron token stays on the server.
The server uses `GET /api/v1/context` to get the user's profile, roles and first page of organizations together.
Page components can reuse the same GET response within one request. A write clears those saved responses.

The web displays settings for the user's roles. Only platform administrators can open **Admin settings**.
Form actions check the origin and a session-bound token. The API checks current grants and edit preconditions before each change.
The web client never retries writes automatically.

### Web sessions

- **One replica.** By default, the process keeps sessions and the key for pending sign-ins in memory.
  A restart signs everyone out.
- **Multiple replicas.** With `HURON_WEB_SESSION_PROVIDER=valkey`, replicas share encrypted sessions in a dedicated Valkey instance.
  Every replica uses the same `HURON_WEB_SESSION_URL` and `HURON_WEB_SESSION_KEY`.
  Keep the store and key stable across upgrades so any replica can finish a sign-in or serve the next request.

Disable eviction on the session store. If the store fails, requests that need it return HTTP 503.
The web keeps the cookie for a retry. A separate, disposable API cache can evict entries safely.

[Deploying the web](operator.md#deploying-the-web) lists its settings. `docs/web-design.md` is the
binding design of the web.

## The docs site

The documentation site is a Starlight (Astro) site in `web/docs-site/`. The web image builds it and
the web serves it at `/docs`, without sign-in. These requests read static files before the web checks settings or sessions.
Pagefind searches the built pages in the browser. The docs need no API or database connection.
The site has three kinds of pages:

- The concepts and guides come from `docs/`. The script `web/docs-site/scripts/sync.mjs` generates their
  pages at each build and rewrites the links between them to `/docs/...` addresses.
- The CLI reference comes from the help of the real command tree. `scripts/cli_reference.py`
  generates it, and the gate fails when the committed pages are out of date.
- The start pages, [system maps](/docs/maps/), [architecture tour](/docs/tour/) and [scaling calculator](/docs/scaling/) live in the docs site.
  The tour reads an Archify diagram at build time.

## Dependency rules

The packages of `src/huron` are `pkg` (generic code), `schema` (JSON Schema documents, the
validator and the naming rules), `core` and `applications`. Import-linter contracts in
`pyproject.toml` enforce these rules, and `uv run lint-imports` in the gate checks them:

1. `huron.pkg` imports no other `huron` package.
2. `huron.schema` imports only `huron.pkg`.
3. `core.security` does not import `core.lake`, `core.metastore` or `applications`.
4. `core.lake` does not import `core.metastore` or `applications`.
5. Only `applications` import `core.metastore`.
6. The API does not import the CLI.
7. The CLI does not import the API, `core.metastore` or `core.security.broker`.
8. The `models` module of a lake area does not import the operation modules of any area.

<figure class="architecture-components flow">
  <img src="../web/docs-site/public/diagrams/imports.svg" width="448" height="440" alt="The API imports both the lake and the metastore. Adapters implement lake interfaces. The CLI uses shared schema code." />
  <figcaption>Selected Python imports. Each arrow points to the package that the caller imports.</figcaption>
</figure>

The CLI accesses the database only through the API.

### Dependencies in the codebase

<figure class="architecture-components system-map">
  <a href="/docs/maps/#code">
    <img loading="lazy" src="../web/docs-site/public/diagrams/atlas-python.png" width="1280" height="1280" alt="Python imports connect the lake to catalog operations. The API and store adapters both depend on the lake." />
  </a>
  <figcaption><a href="/docs/maps/#code">Compare the Python and web maps.</a> Outer arcs group modules. Curves show imports. Spikes represent function complexity.</figcaption>
</figure>

Find **lake** on the left. It owns the interfaces that the store adapters implement.
The large unit test group on the right imports many modules to exercise their behavior.
These are code dependencies. A request travels from the lake to an adapter through the interface.

For the other side of a request, see [the web dependencies](contributing.md#trace-a-collection-search).

## Where state lives

| State | Where | Notes |
| --- | --- | --- |
| The catalog, schemas, grants, accounts, audit log and signing keys | PostgreSQL, schema `huron` | The catalog of record. Back it up. |
| Raw bytes | External storage | The storage owner controls access. |
| The service configuration | The file that `HURON_CONFIG_FILE` names and `HURON_*` variables | See the operator guide. |
| The CLI configuration and the current organization, catalog and collection | `$XDG_CONFIG_HOME/huron/config.yaml` (mode 0600) | `datalake config` shows and sets the keys. `datalake org`, `datalake catalog` and `datalake checkout` set the current values. |
| Tokens and working copies | `$XDG_STATE_HOME/huron/` (mode 0700) | See below. |
| Web sessions | Web process memory or dedicated Valkey | Memory sessions end when the process stops. Shared sessions can survive a web rollout. |
| Search documents, revisions and embedding jobs | PostgreSQL | Triggers maintain the index and queue. The worker saves vectors with their source versions. |
| Resolved schemas and query vectors | Optional local cache or separate Valkey | The API can regenerate each entry. |

The default of `$XDG_CONFIG_HOME` is `~/.config`, and the default of `$XDG_STATE_HOME` is
`~/.local/state`. The state directory of the CLI holds these files:

- `tokens.json` (mode 0600): the Huron token, its expiry and the company refresh token.
- `collections/<collection id>/copy.json`: the working copy and the version that it holds.
- `collections/<collection id>/metadata.edit.json` holds the original document, base revision and local edit.

The CLI refuses to read `tokens.json` when another user owns it, or when its mode gives any access
to the group or to others.

## Sign-in and the token exchange

Huron is the authentication broker. A client gets a company ID token from the company OIDC
provider and exchanges it at `POST /api/v1/auth/exchange` for a Huron token. Clients then send
only the Huron token.

<figure class="architecture-components">
  <picture>
    <source media="(max-width: 89.99rem)" srcset="../web/docs-site/public/diagrams/sign-in-compact.svg" width="360" height="574" />
    <img src="../web/docs-site/public/diagrams/sign-in.svg" width="720" height="410" alt="The API verifies the company ID token and applies the configured assignment source. Clients use the resulting Huron token for catalog requests." />
  </picture>
  <figcaption>Token exchange establishes identity. The API checks current grants on each catalog request.</figcaption>
</figure>

The service does these steps in `TokenExchange` (`core/security/broker/exchange.py`):

1. It checks the signature of the ID token against the keys that the company issuer publishes.
   It also checks the issuer and the audience (`company_issuer`, `company_audience`).
2. It identifies the account by verified issuer and subject. Depending on the configuration, it uses a directory, a verified group claim or no groups.
3. It issues an ES256 token with the account ID, username, name and groups.
   The token is valid for `token_ttl_seconds` (8 hours by default).
4. It writes the `broker.exchange` log line.

The CLI gets the ID token with the device flow or with a loopback flow that sends PKCE (S256). It
stores the Huron token in `tokens.json`. When less than five minutes of the token remain, the CLI
uses the company refresh token. It gets a new ID token and exchanges it again.
[Logging in](user-guide.md#logging-in) shows the commands.

The web server uses the authorization code flow with PKCE (S256). It seals the sign-in in progress
into a short-lived cookie. After the callback, the server exchanges the ID token and keeps the
Huron token in a new session.

## Publishing metadata

The CLI reads the collection and sends a JSON merge patch with its version in `If-Match`. The API
checks authorization and locks the collection. It composes the effective schema, validates the
new values and writes the revision and audit events in one transaction.

See [Metadata and schemas](concepts/metadata-and-schemas.md) for pinning, overrides and validation.

## Search and caching

The default web search and `datalake find` send one ranked search request to `GET /api/v1/search`.
PostgreSQL checks all visible catalogs in the selected organization unless the user selects one catalog.
The API resolves grants and reads matches in the same database snapshot.
PostgreSQL applies scope, draft visibility and filters before it ranks matches.

| Request | Data and order |
| --- | --- |
| Ranked search | Catalogs, namespaces, collections, asset descriptions and schema versions. Exact paths rank first, followed by text matches. |
| Toolbar suggestions at `/api/v1/search/suggestions` | Up to five matches on visible paths, names and titles. Suggestions omit drafts, spelling corrections and semantic matches. |
| Exact collection search at `/api/v1/catalogs/{catalog}/search` | The API reads collection rows and sorts by identifier. `datalake search` uses this route. Only this web search mode sends a request per catalog for an organization. |

### How the index stays current

PostgreSQL triggers update `search_documents` and `search_revisions` in the transaction that changes the source record.
Independent invalidation records pending collection and asset IDs. Queries read their current source rows until projection succeeds.
The API checks original asset sources and current grants before ranking and counting. Each relationship requires two visible endpoints.
The default lexical search uses PostgreSQL text indexes. The `pg_trgm` extension supports spelling suggestions.
Readers can find a committed change by its words immediately. A change to visible records or grants can invalidate a search cursor.

### Optional hybrid search

<figure class="architecture-components">
  <picture>
    <source media="(max-width: 89.99rem)" srcset="../web/docs-site/public/diagrams/search-compact.svg" width="360" height="548" />
    <img src="../web/docs-site/public/diagrams/search.svg" width="720" height="304" alt="A metadata change updates the text index and queues an embedding job. The worker saves a collection vector. The API compares a query vector with visible, current collection vectors." />
  </picture>
  <figcaption>Text search updates at commit. The worker adds matches by meaning after it processes each change.</figcaption>
</figure>

Hybrid search combines text ranking with the similarity of numerical vectors called embeddings.
It requires the PostgreSQL `vector` extension, a worker and an internal embedding service.
The API and worker use the same model version and vector dimensions.

1. PostgreSQL keeps one `search_jobs` row per active or incomplete collection, even in lexical mode.
   A change invalidates the old vector. Deletion or a return to draft removes the job.
2. The worker claims a job and ends the transaction. It sends the identifier and selected metadata to the embedding service.
   It saves the vector only if the collection version, state and job lease still match.
3. For a nonempty search that can return collections, the API checks access before it requests a query vector.
   It releases the database connection during that lookup. It checks grants again in a fresh snapshot before ranking results.

Only current, compatible vectors from visible collections contribute to the ranking. Exact paths still rank first.
PostgreSQL retains distances for the closest 100 qualifying matches before assigning ranks.
The query breaks distance ties by path and ID.
If the embedding service fails or PostgreSQL lacks `vector`, the API uses text ranking.
See [How search works](concepts/search.md) for examples and [Indexed discovery](proposals/indexed-search.md) for setup and recovery.

### API cache

The API cache defaults to `disabled`. Choose `local` for one cache per process or `valkey` for a shared cache.
The API checks permissions before it reads a cached, immutable schema version.
For query vectors, the cache key includes the endpoint, model, dimensions and a digest of the input.
The cache excludes tokens, access decisions, suggestions and result pages.
Overlapping reads of the same immutable key can share a single Valkey request within one API process.
Invalidation separates later readers from an earlier read in progress.
If the cache times out, the API computes the value again.

## Configuration

The service reads its settings from `HURON_*` environment variables and from an optional YAML file
that `HURON_CONFIG_FILE` names (`applications/api/settings.py`). The order of precedence is this:

1. An environment variable.
2. The file.
3. The default.

The file has the same keys as the settings, in lower case without the prefix, plus
`organizations`. The service refuses to start for each of these errors:

- The file is missing.
- The file has an unknown key, or a key two times.
- The file has an `organizations` key without a list.

The service also refuses to start for two organizations with the same name.

Keep `HURON_DATABASE_URL` in the environment, from a Secret. `HURON_ORGANIZATIONS`, a JSON list,
replaces the list of the file.

An `organizations` key, also an empty list, puts the service in managed mode.
For each new authorization revision, the bootstrap makes the database agree with the list:

- It creates the declared organizations that are missing.
- It updates a changed `display_name` or `description`.
- It sets each active organization-wide role to the declared `groups`. It keeps inactive assignments.

The bootstrap never deletes an organization. An organization that the list no longer declares
stays in the database, and the service logs a warning. In managed mode, the API refuses to create
organizations, to delete a declared organization and to change its organization-wide role groups.
Without the key, the service is in unmanaged mode, and platform admins create organizations with
`datalake create org`. [Declared organizations](operator.md#declared-organizations) gives the fields
and the rules. ADR 0007 (`docs/adr/0007-declared-organizations.md`) records the decision.

The CLI configuration keys are `api_url`, `issuer` and `client_id`. The variables `HURON_API_URL`,
`HURON_ISSUER` and `HURON_CLIENT_ID` override the file. The web reads environment variables such
as `ORIGIN`, `HURON_API_URL` and `HURON_WEB_OIDC_ISSUER`.

## Database connections

Each API process owns an asyncpg pool. By default, it opens one connection at startup (`pool_min_size`)
and can use up to ten (`pool_size`). Each transaction borrows one connection and returns it to the pool.
The acquisition deadline (`pool_acquire_timeout_seconds`) defaults to 8 seconds. It covers the wait and connection setup.
If acquisition times out, the API returns HTTP 503 with `DEPENDENCY_UNAVAILABLE`.
This deadline does not limit a running query or transaction.

### Capacity during a rollout

Run one API process per pod. Web replicas call the API and use no PostgreSQL connections directly.
Each indexer process holds one connection. During a rollout, old pods can still serve requests while new pods start.
Helm allows for both sets of replicas and one extra pod per enabled service.

The scaled Helm example allows six API pods with eight connections each and one worker.
Its rollout budget is **118 of 120 connections**. [Try other pool sizes and replica counts](/docs/scaling/).

- **API pools.** Double the maximum API pod count and add one. Multiply by `pool_size`.
  In this example, (2 × 6 + 1) × 8 = **104**.
- **Workers.** Double the worker count and add one, or use zero if workers are disabled.
  Here, 2 × 1 + 1 = **3**.
- **Migration.** Allow **1** connection for the migration job.
- **Other clients.** The example reserves **10** connections. Include storage services, maintenance jobs and administrative access in your reserve.

Helm requires `database.maxConnections` for API autoscaling and checks the budget against that limit.
For Kustomize, check the same budget manually. Recalculate before changing pool sizes or replica limits.
The examples connect directly to PostgreSQL. The [deployment guide](../deploy/README.md#pgbouncer-evaluation) describes how to evaluate PgBouncer separately.

## Deployment

<figure class="architecture-components system-map">
  <a href="/docs/maps/#deployment">
    <img loading="lazy" src="../web/docs-site/public/diagrams/archify-deployment.svg" width="984" height="636" alt="Web replicas share sessions. API pods and workers use PostgreSQL. The Collector sends telemetry to GreptimeDB." />
  </a>
  <figcaption><a href="/docs/maps/#deployment">Explore the scaled deployment</a> with Full monitoring. The Collector scrapes metrics. The API sends logs and traces.</figcaption>
</figure>

Huron supports Helm and Kustomize on OpenShift. Both use the API image from `Containerfile`.
Each mounts a ConfigMap at `/etc/huron/huron.yaml`. For [managed directories](#managed-nfs-directories), mount NFS in the owner and reader pods.

| | Helm chart `deploy/helm/huron` | Kustomize base `deploy/openshift` |
| --- | --- | --- |
| Service configuration | The value `config`, rendered as `huron.yaml` | `huron.yaml`, through a `configMapGenerator` |
| Migrations | A Job that is a `pre-install,pre-upgrade` hook | The Job `huron-migrate`, which you apply and wait for |
| A changed configuration | A `checksum/config` annotation restarts the API pods | A new ConfigMap name restarts the API pods |
| Exposure | A Route or an Ingress | A Route |
| The web | Optional, off by default | The `scaled` and `hybrid` overlays add it. |

Both defaults run two API pods with lexical search. The web and worker are optional.
The web image comes from `web/Containerfile`, with `docs/` as the build context `docs`.

- **Helm.** The chart's `ci/example-values.yaml` adds a single web process.
  Layer `ci/scaled-values.yaml` over it for independent autoscaling, shared sessions, a separate cache and hybrid search.
  The example scales from two to six API pods and two to eight web pods.
- **Kustomize.** The `deploy/overlays/scaled` overlay adds autoscaling and shared web sessions with lexical search.
  The `deploy/overlays/hybrid` overlay also enables hybrid search and its worker.

These replica limits are examples. Test the intended workload on the target cluster before you set capacity targets.
See [Deploying](operator.md#deploying) and [Performance settings and monitoring](operator.md#performance-settings-and-monitoring).

### Database migrations

Both migration Jobs run `alembic upgrade head`. Apply the revisions in `migrations/versions/` before routing traffic.
Plan a maintenance window for the search backfill and index creation.

| Revision | Change |
| --- | --- |
| `0001_huron` | Creates the initial schema. |
| `0002_organization_catalog_roles` | Allows grants of the three catalog roles at organization scope. |
| `0003_metadata_catalog` | Archives the inventory and adds accounts, direct grants and collection schema pins. |
| `0004_catalog_membership` | Requires a namespace and its children to belong to the same catalog. |
| `0005_raw_directories` | Reserves raw directory paths for organizations with storage bindings. |
| `0006_indexed_discovery` | Installs `pg_trgm` and creates the search documents, revisions, triggers and job queue. It indexes existing records. |
| `0007_browse_indexes` | Adds indexes for namespace and collection lists and for collection identifiers within a catalog. |
| `0008_authorization_config` | Records the current authorization revision. Blocks downgrade after the first successful startup. |

### Local development

For development, the Makefile starts one of two Docker stacks. They use the same ports, so each
start stops the other stack first.

- `make up` (`docker-compose.yml`) starts PostgreSQL and Keycloak. Then `make migrate` applies the
  migrations, and `make api` runs the API on the host with `dev.env` and `huron.dev.yaml`.
- `make app` (`docker-compose.app.yml`) runs PostgreSQL, the migrations, Keycloak, the group
  directory, the API, a one-time seed and the web. All containers share one network namespace, and
  the ports are on 127.0.0.1 only. The web is at `http://localhost:3000`.

`make app` mounts `huron.dev.yaml` into the API and recreates the API when the file changes.
`make down` stops both stacks and keeps their data. `make app-reset` deletes the PostgreSQL 18 demo volume of `make app`.
The [development stacks](../README.md#development-database-volumes) preserve earlier PostgreSQL 16 volumes.

## Monitoring

The API and web expose `/healthz` for liveness. Use `/readyz` to check dependencies.
The API checks the database and signing keys. The web checks the session store.

Prometheus can read protected `/metrics` endpoints on each API, web and indexer pod.
The Grafana dashboards in `deploy/monitoring/` show service latency and search activity.

- **Connection pressure.** Compare pending acquisitions (`huron_pool_acquiring`) and failures (`huron_pool_acquire_failures_total`) with wait, hold and release times.
  Wait includes setup. Hold includes queries and application work during the transaction. Release includes the driver reset.
  Each p95 can describe a different checkout. Do not add those percentiles.
- **Search freshness.** The hybrid API reports the database queue depth and the age of the oldest pending job.
  If the age increases, check worker errors and embedding latency. Each API replica observes the same queue.
- **Sessions.** For shared Valkey sessions, use the maximum count across web replicas. A sum counts the same sessions several times.

The web forwards W3C trace context to the API. OpenTelemetry spans cover API requests and PostgreSQL transactions.
The API can send those spans and selected log events to an OTLP/HTTP JSON receiver.
Each signal has a bounded queue. Requests never wait for delivery.
The API uses the installed OpenTelemetry API and a tracer for these two operations.
An installation can supply its own provider instead by leaving built-in trace export off.

The [Full preset](deployment/presets.md#full-deployment) uses an independent Collector.
It scrapes the protected metrics endpoints and converts all three signals to OTLP/HTTP Protobuf for GreptimeDB.
The Collector owns its temporary queue. GreptimeDB owns telemetry retention.
PostgreSQL retains the audit history even when monitoring is off.
See [Collect metrics](operator.md#collect-metrics) and [the monitoring guide](../deploy/monitoring/README.md).

## Logging

The API writes one line per event to standard output through structlog (`applications/api/logs.py`).
`log_level` (`HURON_LOG_LEVEL`) sets the lowest level.
Console lines include the logger and event fields. JSON lines keep only approved fields and available trace identifiers.
In JSON mode the API suppresses Uvicorn access logs. Uvicorn still writes its own startup and error lines.

| Event | Level | When |
| --- | --- | --- |
| `bootstrap.organization_created` | INFO | The bootstrap created a declared organization. |
| `bootstrap.organization_updated` | INFO | The bootstrap changed a `display_name` or `description`. |
| `bootstrap.organization_regranted` | INFO | The bootstrap set the organization-wide role groups. |
| `bootstrap.organization_undeclared` | WARNING | The database holds an organization that the configuration does not declare. |
| `broker.exchange` | INFO | A token exchange succeeded. Console output includes the subject and group count. |
| `api.request_completed` | INFO | JSON mode reports the operation, duration and response code. It omits probes and scrapes. |
| `api.redacted` | Varies | JSON mode replaces an unrecognized event and omits its fields. |
| `api.unexpected_error` | ERROR | A request failed with an unexpected error. The `request_id` is also in the 500 response. |

[Logging](operator.md#logging) shows example lines.

## Binding design documents

These documents decide the design. When this page and one of them disagree, the document wins.

- `IMPLEMENTATION_PLAN.md`, sections 3 to 9, with their dated amendments: the decisions, the
  architecture, the domain model, the storage layout, the persistence, the API and the CLI.
- `docs/web-design.md`, with its dated amendments: the design of the web.
- `docs/adr/`: the architecture decision records, from NFS-only storage (0001) to declared
  organizations (0007).
- `AGENTS.md`: the package layout, the dependency rules, the code conventions and the gate.
- `docs/openapi.json`: the API contract. The web generates its API types from it.

## Related pages

- [User guide](user-guide.md)
- [Glossary](user-guide.md#glossary)
- [Configuration](operator.md#configuration)
- [Deploying](operator.md#deploying)
- [Deploying the web](operator.md#deploying-the-web)
- [API error codes](api-errors.md)
- [CLI reference](/docs/reference/cli/)
- [How Huron works](concepts/how-huron-works.md) and the other concept pages
