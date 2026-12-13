# Architecture

Huron manages collection metadata and controls access to that metadata. The CLI and web app
use the same API. PostgreSQL holds the catalog, schemas, accounts, grants and audit history.
An optional owner service prepares NFS directories. A separate read-only service streams authorized downloads.

## Components

<figure class="architecture-components">
  <picture>
    <source media="(max-width: 89.99rem)" srcset="/docs/diagrams/components-compact.svg" width="360" height="920" />
    <img src="/docs/diagrams/components.svg" width="720" height="584" alt="The CLI and web call the API. PostgreSQL holds catalog records. Contributors copy files over NFS." />
  </picture>
  <figcaption>Catalog requests, identity checks and file access follow separate paths.</figcaption>
</figure>

The CLI and web sign in with the company OIDC provider. Each exchanges its company ID token at the
API for a Huron token. The API verifies the ID token. The deployment selects internal grants, a verified group claim or the directory.

| Part | Runs on | Does |
| --- | --- | --- |
| `huron-api` | OpenShift, from the Helm chart or the kustomize base | Exchanges company ID tokens for Huron tokens. Records the catalog, schema registry, grants and audit log. |
| PostgreSQL | OpenShift or a managed server | Holds the schema `huron`, which is the catalog of record. |
| `huron` CLI | A user's machine | Browses records, publishes metadata and administers grants and schemas. |
| `huron-web` | A Node.js server, next to the API | Signs people in and submits authorized catalog changes. It also serves this documentation at `/docs`. |
| Company OIDC provider | External | Issues the company ID token that the CLI and the web exchange. |
| Group directory | External | Answers `GET <group_directory_url>/users/{username}/groups` with `{"groups": [...]}`. |
| Directory owner | One Linux worker per profile | Applies pending permissions on a dedicated NFS volume. |
| File reader | Private Linux service | Verifies directory identity and streams files from a read-only mount. |
| Raw storage | External | Holds data and enforces direct access through the writer group. |

## The service

`huron-api` is a FastAPI application (`src/huron/applications/api/`). Uvicorn starts it as
`huron.applications.api.main:app` on port 8080. The service is asynchronous: it uses asyncpg for
PostgreSQL and `httpx.AsyncClient` for the OIDC provider and the group directory.

The routes are these:

- `/api/v1/...`: the catalog, grants, schemas, search, audit and token exchange.
- `/healthz`: liveness. It reports `instance_id` and `organizations_managed`.
- `/readyz`: readiness. It answers 503 until the database and the signing keys are usable.
- `/.well-known/openid-configuration` and `/jwks.json`: discovery documents, so that other systems
  can check Huron tokens.

Every error leaves the service as an RFC 9457 problem document with a stable code.
[API error codes](api-errors.md) lists the codes.

At startup the service builds one runtime object (`runtime.py`). The runtime connects the store
and runs the bootstrap. It then composes the lake operations and makes the token checker and the
group directory client.

The bootstrap (`core/lake/bootstrap.py`) runs in one transaction under an advisory lock. Thus
replicas that start together run it one after the other. It does these steps:

1. It seeds the `huron-base` schema.
2. It seeds the configured Platform Admin group, if present.
3. It makes sure that a current signing key exists.
4. It reconciles the declared organizations (see [Configuration](#configuration)).

A second run with the same configuration writes nothing.

The service has three packages in `core`:

- `core.lake` is the domain. It has one package for each area: organizations, catalogs,
  namespaces, collections, schemas and audit. Each operation takes the actor and checks the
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
- A change to LDAP membership applies at the next sign-in, because the token carries the groups
  from the time of the exchange.
- An object that the actor cannot see answers 404, not 403.

The service reloads the key ring at most every `key_cache_seconds` (60 by default). Thus a key
rotation reaches every replica within that time. [Who has access](user-guide.md#who-has-access)
describes the roles from the view of a user.

## The CLI

The CLI (`src/huron/applications/cli/`) is a synchronous Typer application. It talks to the API
over HTTPS with `httpx`. It keeps its settings, tokens, selected collection and metadata drafts on
the user's machine. Every hierarchy or metadata change goes through the API.

## The web

`huron-web` (`web/`) is a SvelteKit application on Node.js (adapter-node), on port 3000. It is a
backend for the browser: the browser talks only to the SvelteKit server, and the server talks to
the API.

The server keeps each session in its own memory (`web/src/lib/server/sessions.ts`). The browser
holds only an opaque `huron_session` cookie (HttpOnly). The Huron token of the session stays on the
server and never reaches the browser. The server renders each page from its own API calls with the
token of the user. Thus the grants of the API, and its 404 for hidden objects, apply without
change.

The server sends typed reads and writes through one request client. Form actions check the origin and a session-bound token.
The API checks the current grants and edit preconditions before saving. The client never retries writes automatically.
The CLI uses the same operations. Both clients request files through the API.

One process holds every session, so these limits apply:

- The web runs as one replica, or behind sticky sessions.
- A restart or an out-of-memory kill signs out every user.
- The key that seals the sign-ins in progress is random for each process.

[Deploying the web](operator.md#deploying-the-web) lists its settings. `docs/web-design.md` is the
binding design of the web.

## The docs site

The documentation site is a Starlight (Astro) site in `web/docs-site/`. The web image builds it and
the web serves it at `/docs`, without sign-in. The site has three kinds of pages:

- The concepts and guides come from `docs/`. The script `web/docs-site/scripts/sync.mjs` generates their
  pages at each build and rewrites the links between them to `/docs/...` addresses.
- The CLI reference comes from the help of the real command tree. `scripts/cli_reference.py`
  generates it, and the gate fails when the committed pages are out of date.
- The start pages (`index.mdx` and `getting-started.md`) are hand-written.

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

```text
  applications.api ---> core.lake, core.security, core.metastore
  applications.cli ---> core.lake models, core.security.rbac

  core.metastore   ---> core.lake, core.security
  core.lake        ---> core.security.rbac
  core.security    ---> schema, pkg
  schema           ---> pkg
```

The CLI accesses the database only through the API.

## Where state lives

| State | Where | Notes |
| --- | --- | --- |
| The catalog, schemas, grants, accounts, audit log and signing keys | PostgreSQL, schema `huron` | The catalog of record. Back it up. |
| Raw bytes | External storage | The storage owner controls access. |
| The service configuration | The file that `HURON_CONFIG_FILE` names and `HURON_*` variables | See the operator guide. |
| The CLI configuration and the current organization, catalog and collection | `$XDG_CONFIG_HOME/huron/config.yaml` (mode 0600) | `huron config` shows and sets the keys. `huron org`, `huron catalog` and `huron checkout` set the current values. |
| Tokens and working copies | `$XDG_STATE_HOME/huron/` (mode 0700) | See below. |
| Web sessions | The memory of the web process | Lost on restart. |

The default of `$XDG_CONFIG_HOME` is `~/.config`, and the default of `$XDG_STATE_HOME` is
`~/.local/state`. The state directory of the CLI holds these files:

- `tokens.json` (mode 0600): the Huron token, its expiry and the company refresh token.
- `collections/<collection id>/copy.json`: the working copy and the version that it holds.
- `collections/<collection id>/metadata.draft.json`: the metadata draft, when there is one.

The CLI refuses to read `tokens.json` when another user owns it, or when its mode gives any access
to the group or to others.

## Sign-in and the token exchange

Huron is the authentication broker. A client gets a company ID token from the company OIDC
provider and exchanges it at `POST /api/v1/auth/exchange` for a Huron token. Clients then send
only the Huron token.

```text
  CLI or web server          huron-api                 external
  -----------------          ---------                 --------
  company ID token ----> 1. check the ID token ---> OIDC provider (JWKS)
                         2. get the groups ------> group directory
                         3. issue a Huron token
  Huron token <--------- 4. log broker.exchange
```

The service does these steps in `TokenExchange` (`core/security/broker/exchange.py`):

1. It checks the signature of the ID token against the keys that the company issuer publishes.
   It also checks the issuer and the audience (`company_issuer`, `company_audience`).
2. It identifies the account by verified issuer and subject. It gets the groups if a directory is configured.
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

An `organizations` key, also an empty list, puts the service in managed mode. At each start, the
bootstrap makes the database agree with the list:

- It creates the declared organizations that are missing.
- It updates a changed `display_name` or `description`.
- It sets the groups of the four organization-wide roles to exactly the declared `groups`.

The bootstrap never deletes an organization. An organization that the list no longer declares
stays in the database, and the service logs a warning. In managed mode, the API refuses to create
organizations, to delete a declared organization and to change its organization-wide role groups.
Without the key, the service is in unmanaged mode, and platform admins create organizations with
`huron create org`. [Declared organizations](operator.md#declared-organizations) gives the fields
and the rules. ADR 0007 (`docs/adr/0007-declared-organizations.md`) records the decision.

The CLI configuration keys are `api_url`, `issuer` and `client_id`. The variables `HURON_API_URL`,
`HURON_ISSUER` and `HURON_CLIENT_ID` override the file. The web reads environment variables such
as `ORIGIN`, `HURON_API_URL` and `HURON_WEB_OIDC_ISSUER`.

## Deployment

Huron supports two ways to deploy the service on OpenShift. Both use the API image from
`Containerfile`, both put the service configuration in a ConfigMap at `/etc/huron/huron.yaml`, and
in both the API pod mounts no share.

| | Helm chart `deploy/helm/huron` | Kustomize base `deploy/openshift` |
| --- | --- | --- |
| Service configuration | The value `config`, rendered as `huron.yaml` | `huron.yaml`, through a `configMapGenerator` |
| Migrations | A Job that is a `pre-install,pre-upgrade` hook | The Job `huron-migrate`, which you apply and wait for |
| A changed configuration | A `checksum/config` annotation restarts the API pods | A new ConfigMap name restarts the API pods |
| Exposure | A Route or an Ingress | A Route |
| The web | Optional, off by default | Not included |

Both migration Jobs run `alembic upgrade head`. The revisions are in `migrations/versions/`:
`0001_huron` is the first schema, and `0002_organization_catalog_roles` lets the three catalog
roles have grants at organization scope. `0003_metadata_catalog` archives the inventory and adds
accounts, direct grants and collection schema pins. The web image comes from `web/Containerfile`, with
`docs/` as the build context `docs`. [Deploying](operator.md#deploying) and
`deploy/README.md` give the steps.

For development, the Makefile starts one of two Docker stacks. They use the same ports, so each
start stops the other stack first.

- `make up` (`docker-compose.yml`) starts PostgreSQL and Keycloak. Then `make migrate` applies the
  migrations, and `make api` runs the API on the host with `dev.env` and `huron.dev.yaml`.
- `make app` (`docker-compose.app.yml`) runs PostgreSQL, the migrations, Keycloak, the group
  directory, the API, a one-time seed and the web. All containers share one network namespace, and
  the ports are on 127.0.0.1 only. The web is at `http://localhost:3000`.

`make app` mounts `huron.dev.yaml` into the API and recreates the API when the file changes.
`make down` stops both stacks and keeps their data. `make app-reset` deletes the data of `make app`.

## Logging

The service writes its log to standard output, one line for each event, through structlog
(`applications/api/logs.py`). Each line has a UTC timestamp, the level, the event name, the logger
and the fields. `log_level` (`HURON_LOG_LEVEL`) sets the lowest level. Uvicorn keeps its own access
and startup lines. The service writes these events:

| Event | Level | When |
| --- | --- | --- |
| `bootstrap.organization_created` | INFO | The bootstrap created a declared organization. |
| `bootstrap.organization_updated` | INFO | The bootstrap changed a `display_name` or `description`. |
| `bootstrap.organization_regranted` | INFO | The bootstrap set the organization-wide role groups. |
| `bootstrap.organization_undeclared` | WARNING | The database holds an organization that the configuration does not declare. |
| `broker.exchange` | INFO | A token exchange succeeded. The line has the subject and the group count. |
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
