# Operator guide

## Prerequisites

- **Identity.** Use a company OIDC provider. You can [select a group claim](#choose-one-assignment-source) or use direct grants.
  For directory mode with LDAP, configure a service that answers `GET /users/{username}/groups` with `{"groups": [...]}`.
- **A public OIDC client.** The CLI uses `huron-cli` by default.
  Enable the device grant and `http://127.0.0.1` loopback redirects. The loopback flow sends PKCE (S256).
  With Keycloak 26, do not set PKCE as required on this client. If you do, Keycloak requires PKCE at the device endpoint, and the device
  flow of the CLI does not send PKCE yet.
- **PostgreSQL 18** with `pg_trgm` for lexical search. [Rehearse a major upgrade](#upgrade-postgresql) before changing an existing cluster.

## Configuration

Compare the [deployment presets](deployment/presets.md) before you choose the services to run.
Start with [the site file](../deploy/huron.example.yaml).
The [site YAML reference](deployment/configuration.md) covers all settings, defaults and Secret keys.
Its `config` section becomes the API configuration below. Keep the full site file separate from the API file.
Set `datalake_name` to change the display name of the API and web. It defaults to `Datalake`.
Use 1 to 80 characters without angle brackets or control characters. Keep the same instance UUID when you change the name.

The service reads `HURON_*` environment variables (`src/huron/applications/api/settings.py`). When
`HURON_CONFIG_FILE` names a YAML file, the service also reads that file. Its top-level keys are the
same settings in lower case without the prefix, plus `organizations`. An environment variable wins
over the file, and the file wins over the defaults.

Keep `HURON_DATABASE_URL` in the environment (a Secret). The file accepts it, but the file is not a
secret store. Unknown top-level keys stop the service at startup, and so do two organizations with
the same name. Thus a typo such as `organisations:` cannot go unnoticed.

Use your site's URLs, account groups, client ID and instance UUID in place of the example values.

```yaml
instance_id: 0192b6a0-0000-7000-8000-000000000001
datalake_name: Datalake
issuer: https://huron.apps.example.org
company_issuer: https://login.example.org/realms/company
company_audience: huron-cli
group_directory_url: https://groups.example.org
authorization_revision: 1
platform_admin_group: huron-platform-admins
organizations:
  - name: helio
    display_name: Heliophysics
    groups:
      org_admin: [huron-helio-admins]
      catalog_admin: [huron-helio-catalog-admins]
      contributor: [huron-helio-contributors]
      reader: [huron-helio-readers]
  - name: geo
    display_name: Geoscience
    groups:
      org_admin: [huron-geo-admins]
      reader: [huron-geo-readers]
```

### Authorization revisions

The API stores the active revision and a fingerprint of its authorization settings in PostgreSQL.
Use `authorization_revision` in the API file or `config.authorization_revision` in the site file.
`HURON_AUTHORIZATION_REVISION` overrides the file. Use integers from 1 to 9007199254740991. The default is 1.
Restrict changes to authorized deployment operators. Keep the same revision and settings on all replicas.

Increase the revision in the same deployment as any of these changes.

- Change the platform administrator group or account, or switch `authorization_mode`.
- In `internal` or `oidc_groups` mode, change the company issuer, audience or allowed clients.
- In `oidc_groups` mode, change `groups_pointer`.
- Add or remove `organizations`, including a switch to or from an empty list.
- Change a declared organization's name, display name, description or role groups.

Replicas that start together take turns under a database lock.
Each increase adds an `authorization.change` entry to the audit history with the previous and new revisions.
If reconciliation fails, the transaction leaves the previous revision and grants in place.
Restarting with the same revision and authorization settings writes nothing.
An older revision stops startup. Reusing the current revision with different authorization settings also stops startup.

Directory mode keeps its existing token format.
Before changing the company sign-in settings or group directory in that mode, stop the previous replicas.
Allow for the lifetime of issued tokens. They keep the group membership from sign-in.
The API still checks current grants on each request.

#### Upgrade an existing installation

1. Back up the database and the current configuration. Record the platform administrator group and account.
2. Stop all API replicas that predate authorization revisions. Disable automatic restarts of those images.
3. Run `alembic upgrade head` with the new image, or use the deployment migration job.
   Check that the database includes `0008_authorization_config`.
4. Start the new API with revision 1 and the existing administrator settings.
   Keep the original administrator group for this first rollout so the API can identify its original grant.
5. Check `/readyz`. Sign in as the administrator and check access before rotating either setting.

#### Rotate administrators or roll back

Check the replacement group's membership. For account changes, ask the new administrator to run `datalake whoami`.
Change `platform_admin_group` or `platform_admin_user_id` and increase the revision, for example from 1 to 2.
Deploy the change. Running replicas read the active administrator from the database, even before they restart.
The API retires the previous platform group grant only if it created that grant during startup.
It preserves independent group and account grants. A mode switch keeps inactive assignments in the database.

Request `GET /api/v1/platform/grants` as the new administrator. Expect HTTP 200.
Repeat with the previous administrator. Expect HTTP 403 if no independent grant gives that administrator access.
Review the returned groups and `datalake get user-grants --platform` for additional administrators.

To roll back revision 2, review the settings from revision 1 and deploy them as revision 3.
Use an authorized deployment change. Check the audit history and test access again.
Never restart an older image that ignores revisions.

### Optional NFS directories and downloads

Leave `raw_profiles` empty for a metadata catalog. Migration `0005_raw_directories` creates an empty queue.
It changes no files. Unless you disable the filesystem, the API checks every saved binding at startup.
Keep the original profile name and volume identity.
Rollback stops if the queue has any entries, including completed operations.

Use `filesystem_enabled` and `polaris_enabled` independently. Their environment variables are
`HURON_FILESYSTEM_ENABLED` and `HURON_POLARIS_ENABLED`.
Omit the filesystem setting to keep the existing behavior. Setting it to `true` requires at least one Raw profile.
Polaris defaults to `false`. Enabling it permits local hierarchy creation for Polaris. It creates no native link or remote object.

For native reads, configure [approved metadata principals](../deploy/polaris/README.md#native-metadata).
Keep `polaris_provisioning_enabled` at its default of `false` for discovery.
The API and provisioning worker each require both switches to change requests.
Check `HURON_POLARIS_ENABLED` and `HURON_POLARIS_PROVISIONING_ENABLED` on each process.
For creation, review the [worker prerequisites and recovery procedure](../deploy/polaris/README.md#hierarchy-requests).
Keep the worker identity out of the API and web processes. Disabling Polaris preserves existing links and requests.
For direct storage access, follow the [tool identity and expiry checks](../deploy/polaris/README.md#direct-tool-access).

The optional `backend` field on catalog and namespace creation applies to that request.

| Value | Directory behavior |
| --- | --- |
| `inherit` or omitted | Reserve a directory if the immediate parent has one. Otherwise create only the metadata record. |
| `filesystem` | Require a bound parent with a ready directory on an approved volume. |
| `polaris` | Require `polaris_enabled: true`. Skip the filesystem parent check and directory request. |

Collections inherit the namespace binding. A bound draft needs an enabled filesystem and a verified directory for activation.
An unbound draft still needs valid metadata. The usual role checks apply in every case.

To suspend file operations, drain all API replicas and stop the directory owner and reader.
Set `filesystem_enabled: false` on each process. Restart the API. You can omit the profiles during suspension.
Pending requests, bindings and existing records stay in PostgreSQL. You can still edit metadata.
The API refuses new reservations under bound parents, retries, file requests and deletion of reserved records.
To resume, restore the original profiles and enable the filesystem. Restart the API, reader and owner.
The owner resumes pending work. Disabling the API feature leaves direct access to the export unchanged.

The API queues each directory request in PostgreSQL. The owner creates the directory on NFS and reports the result.
Use your site's profile name, volume, paths, service IDs and writer group in place of the examples.
Add the profile to the common configuration file for the API, owner and reader.
Give the owner and reader only their own profile and the required common identity settings.

```yaml
raw_profiles:
  helio-nfs:
    filesystem: helio-volume
    source: nfs.internal:/helio
    mount: /lake
    owner_uid: 2100
    reader_uid: 2101
    writer_group: helio-contributors
    writer_gid: 4201
    reader_url: https://reader-helio.internal
    reader_secret_env: HURON_READER_HELIO
```

1. Provide a dedicated NFS filesystem for each organization. Restrict the writable export to trusted clients.
   Verify the numeric group on the NFS server. Keep root squashing enabled.
2. Prepare the volume root with UID 2100, GID 4201 and mode `2750`.
   On the server, create the regular file `.huron-volume` there with UID 0 and mode `0444`.
   Use the filesystem name followed by one line feed as its entire content. Do not link this file.
3. Give both service accounts GID 4201. Run each in its own Linux pod without root privileges.
   Use the exact source and mount point from the configuration.
   Both mounts require `nodev,nosuid,noexec` and access to the process mount information in `/proc`.
4. Give the owner a writable mount and the database connection in `HURON_DATABASE_URL`.
   Run `python -m huron.applications.storage owner helio-nfs`.
   Use one owner per profile. Verify that the export supports the exclusive lock on `.huron-owner`.
   Stop the old owner and revoke its write access before failover.
5. Give the reader a read-only export and mount. Block its access to writable exports.
   Give it no database credentials. Run `python -m huron.applications.storage reader helio-nfs`.
   Proxy the private HTTPS address to `127.0.0.1:8091`. Allow only the API to reach this proxy.
   Disable proxy caching, compression and logging of credentials.
6. Set `HURON_READER_HELIO` on the reader and API only. Use a unique random secret of 32 to 256 base64url characters without padding.
   Set `HURON_CONFIG_FILE` for each Python service. Keep the NFS mounts on the owner and reader.
7. As a Platform Admin, open **Storage** on an empty organization and select **Bind profile**.
   The CLI equivalent is `datalake adm bind-storage helio helio-nfs`. This binding is permanent.
   Existing catalogs require a separate migration. Huron never adopts existing directories.

In group mode, grant the contributor role to `helio-contributors` in `helio`. In internal mode, assign Huron accounts separately.
The directory team controls writer membership in both cases.
Remove both grants and LDAP membership when access ends. Check cached credentials, group lists and open handles.

#### Check a directory

Run `datalake get storage UUID` with the resource ID. Wait for **Ready** before creating a child or activating a collection.
The owner sets mode `2750` on structural directories and `2770` on collection roots, including drafts.
The API records the operation in the same transaction as the new resource.

For **Blocked**, check the export, mount options, service identities, ownership and protected receipts at the volume root.
Keep each `.huron-UUID` receipt with the filesystem backup. Never fabricate a receipt or recursively change permissions.
After review, an administrator can run `datalake adm retry-storage UUID`.
An interrupted operation can resume only if the directory and receipt agree or neither exists.
Huron blocks deletion of all reserved resources. There is no automatic retirement or periodic permission repair.

Before production use, test on a disposable export with two contributors, a reader and an unrelated account.
Check group inheritance, direct draft copies, denied parent writes, denied draft reads and downloads after activation.
Test mount loss, worker restart, private files, name collisions and failover. Keep NFS audit logs for direct writes.

### Declared organizations

An `organizations` key, also an empty list, puts the service in managed mode. In managed mode, the
configuration decides which organizations exist and who administers them. Each entry has these
fields:

- `name`: required. The naming rules of every Huron name apply: lowercase letters, digits, `-` and
  `_`, at most 63 bytes.
- `display_name` and `description`: optional.
- `groups`: optional. The LDAP groups of each organization-wide role (see
  [LDAP groups and roles](#ldap-groups-and-roles)).
- Older configurations can include `root` and `export`. The service ignores these storage settings.

`HURON_ORGANIZATIONS`, a JSON list, replaces the list in the file.

For each new [authorization revision](#authorization-revisions), the API reconciles the declarations and audits the changes.

1. It creates the organizations that are missing.
2. It updates the `display_name` and `description` values that changed.
3. It sets each active organization-wide role to its declared `groups`.
   Directory mode applies all four roles. OIDC group mode excludes organization-wide Catalog Admin.
   Internal mode leaves all group grants unchanged.

The API keeps undeclared organizations. In managed mode, it logs a warning with each undeclared organization's catalog count at startup.
The catalogs, grants and metadata stay usable through the API and the web.

To retire an organization, do these steps:

1. Empty the organization while it is still declared: delete its collections, namespaces and
   catalogs.
2. Delete its entry from the configuration.
3. Increase `authorization_revision` and deploy the change.
4. Run `datalake delete org <name>`.

In managed mode, the API refuses these requests:

- To create an organization (`ORGANIZATIONS_MANAGED`).
- To delete a declared organization (`ORGANIZATION_DECLARED`).
- To change one of the organization-wide role groups of a declared organization
  (`ORGANIZATION_DECLARED`). `datalake adm grant … --org` then names the `groups.<role>` key to edit.

The CLI still grants roles on a single catalog. A rename is a deletion and an addition. The old
organization stays until you empty it and delete it.

Without an `organizations` key, the service is in unmanaged mode:

- Platform admins create organizations with `datalake create org`.
- Platform admins grant Org Admins with `datalake adm grant org_admin <group> --org <org>`.
- Org Admins grant the organization-wide catalog roles with
  `datalake adm grant <role> <group> --org <org>`.

### LDAP groups and roles

`groups` maps each organization-wide role to its LDAP groups. All four keys are optional. The
default of each key is no group. Any other key stops the service at startup, and so does the former
key `admin_groups`.

| Key | Holds | Where |
| --- | --- | --- |
| `org_admin` | Org Admin | the organization and every catalog in it |
| `catalog_admin` | Catalog Admin | every catalog of the organization |
| `contributor` | Contributor | every catalog of the organization |
| `reader` | Reader | every catalog of the organization |

Every catalog inherits these roles without a grant of its own. This applies to the catalogs that
exist and to the catalogs that people create later. A grant on one catalog
(`datalake adm grant reader <group> --catalog <catalog>`) adds a group to that catalog. It cannot
exclude an inherited group. `datalake get grants --catalog <catalog>` shows each group with its source:
`platform`, `organization <org>` or `catalog`.

The recommended set is one group for each role and organization, plus the group of the platform:

| Group | Role |
| --- | --- |
| `huron-platform-admins` | Platform Admin (`platform_admin_group`) |
| `huron-<org>-admins` | `groups.org_admin` |
| `huron-<org>-catalog-admins` | `groups.catalog_admin` |
| `huron-<org>-contributors` | `groups.contributor` |
| `huron-<org>-readers` | `groups.reader` |

```yaml
platform_admin_group: huron-platform-admins
organizations:
  - name: helio
    groups:
      org_admin: [huron-helio-admins]
      catalog_admin: [huron-helio-catalog-admins]
      contributor: [huron-helio-contributors]
      reader: [huron-helio-readers]
```

- **Nested groups.** Use them only if the group directory (`group_directory_url`) returns them
  flattened, as the effective groups of the user. Huron matches the group names that it gets
  literally. It does not expand a group in a group.
- **Membership changes** take effect at the next login of a user. Huron reads the groups
  from the group directory at sign-in (`datalake login` in the CLI, the sign-in of the web). The groups
  then travel in the Huron token. Thus a user who is no longer in a group keeps the role of that
  group until their next sign-in.
- **Restricted catalogs.** An organization-wide reader sees, and can read, every catalog of the
  organization. When only some people may see a catalog, give that catalog groups of its own,
  granted on that catalog (`huron-<org>-<catalog>-readers` and so on). Then keep the
  `groups` of its organization to people who may see every catalog. Or put the restricted catalog
  in an organization of its own.

In unmanaged mode, `datalake adm grant <role> <group> --org <org>` grants the same four roles on the
organization. A Platform Admin grants `org_admin`. An Org Admin or a Platform Admin grants the three
catalog roles. An organization-wide Catalog Admin administers each catalog of the organization,
together with its member grants. But that Catalog Admin does not grant organization-wide roles.

### Check enabled features

Use `datalake get capabilities` or the authenticated `GET /api/v1/capabilities` endpoint.
The response lists available modules and assignment sources. It contains no profile names, service addresses or credentials.
`modules` includes `raw` for metadata and adds `polaris` when you enable that option.
`collection_files` indicates that the API has active filesystem profiles.
Check the resource's `storage` field for a binding and its directory operation for readiness.
The API checks the caller's privileges separately.

### Choose one assignment source

Company OIDC handles sign-in in each mode. Keep the issuer and audience settings.
Use one of these configurations to select the source of roles. Remove `group_directory_url` in either mode.

```yaml
authorization_mode: oidc_groups
company_client_ids: [huron-web, huron-cli]
groups_pointer: /company/groups
platform_admin_group: huron-platform-admins
```

Set `company_client_ids` to the registered clients for your web app and CLI.
The optional list restricts the authorized party. A token with multiple audiences must identify that party.
The pointer reads the verified ID token. Use `/groups` for a top-level claim.
Use `~1` for a slash and `~0` for a tilde in a key.
Supply an array of up to 512 nonempty group names. Each name can contain up to 255 characters.
An empty array gives no roles. A missing or invalid claim prevents sign-in.
Group evidence expires at the earlier of token expiry and 15 minutes after issue.

```yaml
authorization_mode: internal
platform_admin_user_id: 01234567-89ab-cdef-0123-456789abcdef
```

Replace the example with the bootstrap administrator's Huron UUID. Remove `platform_admin_group`.
Huron checks current account assignments on each request. It ignores group claims in this mode.

In either mode, grant contributors, readers and organization admins at organization scope.
Grant catalog admins on individual catalogs. The platform admin has full access.
Review all existing grants before you switch. A switch disables assignments from the other source and at unsupported scopes.
It preserves those assignments in the database. Verify the bootstrap admin and sign in again after a change.
The default `directory` mode preserves the original directory and account grants described below.

## Direct user grants

A verified company issuer and subject identify a Huron account. The account survives a username
change. A new account with the same username cannot inherit its direct grants.

To bootstrap a deployment without LDAP:

1. Leave `group_directory_url` and `platform_admin_group` empty.
2. Ask the intended administrator to sign in and run `datalake whoami`.
3. Verify the account ID with that person. Set `platform_admin_user_id` to that ID.
4. Increase `authorization_revision` and restart the API.

The configured administrator can now grant roles. Without this setting or an explicit grant,
sign-in alone gives no role. Changing a declared organization's groups at startup preserves its direct grants.

```bash
datalake adm grant org_admin --user <account-id> --org helio
datalake get user-grants --org helio
datalake adm revoke org_admin --user <account-id> --org helio
```

Use `--catalog <name>` for a catalog grant. A platform administrator can grant `platform_admin`
without a scope flag. `datalake get user-grants --platform` lists platform assignments.

### Adding an organization

Add an entry under `organizations`. Increase `authorization_revision`.
For Helm, use `helm upgrade` with the updated values.
For Kustomize, use `oc apply -k` with the same base or overlay as the current deployment.
The new organization and its declared groups become available when the API restarts.

### Logging

The service writes its log to standard output, one line for each event. Thus the container log
holds it. `log_level` (`HURON_LOG_LEVEL`) sets the lowest level that the service writes: `DEBUG`,
`INFO` (the default), `WARNING`, `ERROR` or `CRITICAL`, in upper or lower case. Any other value stops
the service at startup, as other bad settings do.

Use `log_format` (`HURON_LOG_FORMAT`) to choose `console` or `json`. The chart defaults to `console`.
The example site and all three [deployment presets](deployment/presets.md) select `json`.

#### JSON logs

JSON mode writes a UTC time, level, event and any available trace identifiers.
At `INFO`, it replaces Uvicorn access lines with request summaries. It skips probes and scrapes.
For example, a key request with trace export enabled produces a line like this one.

```json
{"timestamp":"2026-12-13T16:29:34.918689Z","level":"info","event":"api.request_completed","operation":"jwks","status_code":200,"duration_ms":10.265,"trace_id":"94b6e6d2d0c8015c9e9096c3dc5c6d9a","span_id":"1708f940ae0caf6d"}
```

Find an unexpected error by the `request_id` from the 500 response.
Use its `trace_id` to find the request and database spans.
JSON mode omits organization names, identities, exception details, raw paths, headers, SQL and request data.
Uvicorn can still write tracebacks to stderr. Restrict access to container logs.

#### Console logs

Each console line includes a UTC timestamp, the level, the event, the logger and the event fields.

```text
2026-11-01T09:00:00.123456Z [info     ] bootstrap.organization_created [huron.api.bootstrap] name=helio
2026-11-01T09:00:00.123789Z [info     ] bootstrap.organization_regranted [huron.api.bootstrap] name=helio
2026-11-01T09:00:00.124012Z [warning  ] bootstrap.organization_undeclared [huron.api.bootstrap] catalog_count=3 name=old
2026-11-01T09:05:12.000001Z [error    ] api.unexpected_error           [huron.applications.api.problems] error=... request_id=...
```

At `INFO`, each start reports the changes that the reconcile of
[declared organizations](#declared-organizations) made. It writes one line for each organization,
with its `name`:

- `bootstrap.organization_created`.
- `bootstrap.organization_updated`: the `display_name` or the `description` changed.
- `bootstrap.organization_regranted`: the service set the organization-wide role groups to the
  declared groups.

A start that changed nothing writes none of these lines. The service keeps each organization that
the configuration no longer declares. It reports that organization as
`bootstrap.organization_undeclared` at `WARNING`, with its `name` and `catalog_count`.

Each sign-in through the token exchange writes a `broker.exchange` line at `INFO`, with the subject
and its group count. Each request that failed unexpectedly writes an `api.unexpected_error` line at
`ERROR`. Its `request_id` matches the `request_id` in the 500 response. The startup and access lines
of Uvicorn keep the format and level of Uvicorn (its `--log-level` option). `log_level` does not
change them.

## Deploying

Use the [preset guide](deployment/presets.md#deploy-the-same-preset-on-each-target) for installation examples and rollout checks.
Follow the [deployment guide](../deploy/README.md) for OpenShift, Kubernetes, Podman and Docker Swarm.
You can also [use Argo CD](../deploy/argocd/README.md) to manage PostgreSQL and Valkey separately from the application.

- The Helm chart and standalone bundles use the same site file. The API configuration is in `config`.
- The Kustomize base is `deploy/openshift`. The configuration is in `huron.yaml`.

For [managed storage](#optional-nfs-directories-and-downloads), deploy the directory owner and file reader with their NFS mounts.
At first startup, the API seeds the `huron-base` schema and a signing key.
It applies the first [authorization revision](#authorization-revisions), including the platform administrator and declared organizations.

## Deploying the web

The web app (`web/`) is an optional browser client for catalog management. Build its image
from `web/Containerfile` (Node, a non-root user, port 3000) and run it next to the API. The Helm
chart can deploy it (off by default). The Kustomize base omits the web.
The `scaled` and `hybrid` overlays include it.

The image also holds this documentation as a website at `<ORIGIN>/docs/`, without sign-in. The
image builds the website from `docs/`. Give that directory as the build context `docs`. For
example, from the repository root:
`docker build --build-context docs=docs -f web/Containerfile web`.
[web/README.md](../web/README.md) has the details.

- **An OIDC client for the web**: confidential, code flow only, PKCE S256, the redirect URI
  `<ORIGIN>/auth/callback` and the post-logout URI `<ORIGIN>/login?status=signed-out`. Its ID
  tokens must carry the `HURON_COMPANY_AUDIENCE` of the API in `aud`. With Keycloak, add an
  audience mapper on the ID token.
- **Settings** are environment variables: `ORIGIN`, `HURON_API_URL`, `HURON_WEB_OIDC_ISSUER`,
  `HURON_WEB_OIDC_CLIENT_ID` and `HURON_WEB_OIDC_CLIENT_SECRET`. `HURON_WEB_OIDC_ISSUER` must be
  the `HURON_COMPANY_ISSUER` of the API, byte for byte. Optional settings include
  `HURON_WEB_OIDC_SCOPES`, `HURON_WEB_OIDC_LOGOUT` and `HURON_WEB_API_TIMEOUT_MS`.
  See [Performance settings and monitoring](#performance-settings-and-monitoring) for session and metrics settings.
  [web/.env.example](../web/.env.example) explains each setting.
- Helm and the standalone bundles set `PUBLIC_DATALAKE_NAME` from `config.datalake_name`.
  When you run the web separately, set this variable to match the API.
- Keep the OIDC client secret, shared session credentials and metrics token in Secrets.
  Do not put them in the image or ConfigMap.
- **`ORIGIN`** is the exact public origin that browsers use, such as
  `https://huron-web.apps.example.org`. The redirect URIs come from it. On https, it also makes
  every cookie `Secure`, with the `__Host-` prefix. A proxy in front of the web must pass the
  `Origin` header through. If it does not, sign-out answers 403.
- **Single replica.** The default web process stores sessions and sign-in keys in memory.
  A restart signs out every user.
- **Multiple replicas.** Set `HURON_WEB_SESSION_PROVIDER=valkey`.
  Give every replica the same `HURON_WEB_SESSION_URL` and `HURON_WEB_SESSION_KEY`.
  Use a dedicated Valkey instance with eviction disabled. Keep the key stable during upgrades.
  See the [deployment examples](../deploy/README.md#scaling-the-services).
- **Compression** of `text/html` and `application/json` belongs at the Route, the ingress or the
  reverse proxy. The server compresses only its static assets.
- Use `/healthz` for liveness and `/readyz` for readiness.

## First steps after deployment

```bash
datalake config set api_url https://huron.apps.example.org
datalake config set issuer https://login.example.org/realms/company
datalake login
datalake whoami
datalake get orgs
```

In unmanaged mode, create organizations and their Org Admins instead:

```bash
datalake create org helio
datalake adm grant org_admin huron-helio-admins --org helio
datalake adm grant reader huron-helio-readers --org helio     # as an Org Admin: every helio catalog
```

## Backups and recovery

Back up PostgreSQL, including `huron` and `huron_file_archive`. The storage owner backs up raw data separately.

### Upgrade PostgreSQL

Alembic changes Huron tables. A [PostgreSQL major upgrade](https://www.postgresql.org/docs/18/upgrading.html) requires a separate procedure.
Run `SHOW server_version` on the source server.
For offline storage, read [`PG_VERSION`](https://www.postgresql.org/docs/18/storage-file-layout.html) in the original data directory.
Stop the rollout if the major version differs from 18 or you cannot identify it.
Keep the original cluster, volume, configuration and credentials.
Never attach a PostgreSQL 16 data directory to a PostgreSQL 18 server.

For a fresh installation with the [official PostgreSQL 18 image](https://github.com/docker-library/docs/blob/master/postgres/README.md#pgdata),
mount a new volume at `/var/lib/postgresql`. The image stores data under `18/docker` in that volume.
If you expect existing catalogs and find an empty database, stop before migrations or application startup.

Before upgrading an existing site, rehearse migration, restore and rollback on an isolated copy.
Keep the copy disconnected from production storage and clients.

1. Record the source catalog IDs, row counts, grants, audit history and `huron.alembic_version`.
   Record database roles and object owners. Include each extension's owner and version.
2. Prepare a separate PostgreSQL 18 cluster with `pg_trgm` available. Include `pgvector` if the site uses hybrid search.
   Follow the [logical backup and restore procedure](https://www.postgresql.org/docs/18/backup-dump.html).
   Restore roles before the database. A single `pg_dump` omits roles and tablespaces.
3. Compare the restored records, permissions, owners and revisions with the source before applying pending Huron migrations.
   Check the target server and extension versions.
4. Reconnect the API and workers to the copy. Check `/readyz` and the ID of a known catalog.
   Test lexical search and any enabled semantic search separately. Write a test record.
   Restart the API and check that only the target contains the new record.
5. Rehearse restoring the previous configuration and reconnecting to the original version on the isolated copy.
   Check that the original catalog IDs and grants still match.

For the live change, stop all writers before the final backup. Repeat the migration and checks before reopening traffic.
If a check fails before any new writes, restore the previous application and connection settings against the retained cluster.
If the target accepted writes, keep both clusters offline to clients. Reconcile those writes before switching back.

### Upgrade from the file catalog

Stop older writers and back up the database before running `alembic upgrade head`.
Revision `0003_metadata_catalog` preserves catalog records, grants, schema assignments and audit
history. It moves the old file and commit tables to `huron_file_archive`. Huron no longer writes
to them. Deleting a collection does not delete its archived inventory.

Revision `0004_catalog_membership` requires each namespace and collection to share a catalog with its parent namespace.
The upgrade stops if the catalog IDs differ. Check the original identities before you repair a mismatch.
The following query lists the affected records.

```sql
select 'collection' as kind, c.id, c.catalog_id, p.catalog_id as parent_catalog
from huron.collections c join huron.namespaces p on p.id = c.namespace_id
where c.catalog_id <> p.catalog_id
union all
select 'namespace', n.id, n.catalog_id, p.catalog_id
from huron.namespaces n join huron.namespaces p on p.id = n.parent_id
where n.catalog_id <> p.catalog_id;
```

The migration neither opens raw data nor changes storage permissions. Existing metadata and
inline overrides remain usable. A Catalog Admin can delete a legacy collection with no creator account ID.
A username alone does not prove ownership. Sign in again to obtain a token with an account ID.

To return to an older release after new writes, restore the pre-upgrade backup. A downgrade cannot
restore archive references to deleted collections. Older releases also cannot represent account grants or collection pins.

## Pre-release check

Use disposable services and separate test identities. Never point these checks at a site database or a shared session store.
Set `HURON_TEST_DATABASE_URL` to a PostgreSQL 18 server with database creation rights.
Include pgvector for hybrid search checks. Set `HURON_TEST_VALKEY_URL` to a disposable Valkey primary for the API cache.
Use a different primary for `HURON_TEST_WEB_VALKEY_URL` in the [web tests](../web/README.md#shared-sessions).

```sh
make gate
make test-contract
make test-integration
make check-deployments
make docs-check
```

The [profile tests](../tests/integration/test_release_profiles.py) start a clean database and upgrade a populated database for each configuration.
They simulate the remote provider. For live metadata and provisioning, run the [companion checks](../deploy/polaris/README.md).
For storage credentials, also run the [direct tool checks](../deploy/polaris/README.md#direct-tool-access).
Check the test report for skipped services before you approve a deployment.

On a dedicated test host, run `scripts/e2e.sh` with ports 3000, 5432, 8080, 8081 and 8082 free.
The script builds an API image and uses a separate Compose project with a new database.
It signs in through Keycloak, publishes a collection, checks search and removes its test project.
Use the [OpenShift capacity procedure](proposals/performance-tests.md#openshift-validation) for 100 active users, then 500.

### Promote a release

1. Record the image IDs, instance ID, authorization revision, schema revision and enabled services.
   Save the current configuration and Secret references. Keep all credentials out of the release record.
2. Stop new writes. Drain the API, indexer, directory owner, provisioning jobs and credential issuer.
   Wait for outstanding storage leases to expire. Check for unfinished remote requests.
   Back up all database schemas, roles and grants. Coordinate recovery points with the storage owners.
3. Restore a copy in isolation. Follow the [index migration procedure](proposals/indexed-search.md#install-and-maintain-the-index).
   Run the migration once. Deploy compatible API and worker images with the same configuration.
   Require HTTP 200 from `/readyz`. A successful `/healthz` alone does not establish readiness.
4. Sign in again and compare account IDs, grants, bindings, catalog IDs and audit history.
   Revoke a temporary grant. Verify denial with the original token and a new token.
   Check a known record and a hidden record in both clients. Review responses and logs for secrets.
5. Test each enabled service below. Repeat after an API restart. Repeat the verified procedure on the target before opening traffic.

| Configuration | Check before opening traffic |
| --- | --- |
| Filesystem | Follow the [NFS checks](#optional-nfs-directories-and-downloads). Confirm a pending parent blocks new reservations. Suspend and resume the same volume. |
| Polaris | Check the local and remote identities. Interrupt the metadata reader. Confirm local search still works. Restore the reader and check its approved scope. |
| Both | Repeat both checks. Create one catalog with each explicit backend. Check that only the filesystem request reserves a directory. |

### Recover a deployment

If a check fails, stop the rollout and isolate the affected processes.
For a database outage, remove unready replicas from traffic. Restore the connection and check readiness, IDs and audit history again.

For a configuration failure, keep the migrated database. Restore the last verified module settings and Secret references on every replica.
Keep the instance ID, declared organizations, original volume identities and binding evidence.
For an authorization rollback, use a [higher authorization revision](#authorization-revisions).
Leave Polaris disabled until the reader and native identities match the inventory.
Inspect each pending or blocked request before resuming its worker. Never repeat a remote creation to recover a lost response.
Restart the API and repeat the checks before resuming writes.

For a schema failure, preserve the failed database for inspection.
If the previous release cannot use the current schema, restore the verified backup and compatible images in isolation.
Reconcile later writes, grant revocations, storage changes and remote receipts before switching traffic.
A database restore cannot undo a native registration or revoke an issued storage credential.
Avoid an automatic downgrade. The [index rollback](proposals/indexed-search.md#install-and-maintain-the-index) covers only the derived search data.

## Performance settings and monitoring

Use the existing service YAML file for non-secret settings. Environment variables take precedence.
Set a complete JSON object for `HURON_CACHE` or `HURON_SEARCH`.
Keep database URLs, Valkey URLs, session keys and scrape credentials in Secrets.
Check the [connection budget](architecture.md#database-connections) before you change replica limits.
The [deployment guide](../deploy/README.md#scaling-the-services) gives the Helm and Kustomize settings.

```yaml
pool_size: 10
pool_min_size: 1
pool_acquire_timeout_seconds: 8
statement_cache_size: 100
cache:
  provider: disabled
  ttl_seconds: 300
  entries: 512
  max_bytes: 262144
  pool_size: 4
  timeout_seconds: 0.05
search:
  fuzzy: true
  ranking: lexical
  endpoint: null
  model: ""
  dimensions: 384
  min_similarity: 0.5
  rrf_k: 60
  timeout_seconds: 0.25
```

These are the defaults. Use PostgreSQL 18 with `pg_trgm` for the persistent store.
Apply Alembic migrations before routing traffic. Migration 0006 installs `pg_trgm` and builds the search projection.
Migration 0007 adds indexes for namespace and collection lists.
Migration 0012 adds searchable asset descriptions and checks for missed collection or asset updates.
Apply the [runtime grants](proposals/indexed-search.md#install-and-maintain-the-index) before restarting the API.
Check both search views and the pending work table. Keep independent invalidation triggers enabled.
Allow space for indexes, temporary files and write-ahead logs. Rehearse the upgrade on a separate copy.
Schedule a maintenance window for the backfill and index creation. Readiness requires the projection and queue tables.

- `pool_size` limits connections per API process. `statement_cache_size` controls asyncpg prepared statements per connection.
- `pool_min_size` sets the number of connections to open at startup. Use a value from 1 through `pool_size`.
  Idle connections can close later. Reserve capacity for the maximum across all processes, including a rolling update.
- `pool_acquire_timeout_seconds` limits each attempt to get a connection, including setup. Use a positive, finite number.
  If the deadline expires, the API returns HTTP 503 with `DEPENDENCY_UNAVAILABLE` for the affected operation.
  This setting leaves running queries, commits, rollbacks and connection cleanup on their own schedules.
  Set the deadline below the client's timeout. Allow for other work in the request.
- `cache.provider` accepts `disabled`, `local` and `valkey`. The local store evicts the least recently used entry at capacity.
  `entries` limits the local store. `max_bytes` limits each serialized value. `ttl_seconds` limits its lifetime.
  In Valkey mode, supply `HURON_CACHE_URL` as `rediss://user:password@host:6379`.
  Use `redis://` only on a trusted private transport. Select a dedicated standalone primary and database zero.
  Configure a memory limit and an eviction policy for this disposable store.
  The client bounds concurrent connections by `cache.pool_size`. Its timeout covers waiting, connection, authentication and command execution.
- The cache shares immutable resolved schema documents and query embeddings.
  Schema reads check current permissions before each lookup. A new version has a new key.
  Embedding keys include the endpoint, model version, dimensions and input digest.
  Requests for one key share a fill within a process. Other replicas can fill the same key concurrently.
  Timeouts and connection failures bypass the cache. No response cache holds tokens, role decisions, suggestions or search pages.
- For hybrid search, set `ranking` to `hybrid`, configure the internal endpoint and model, and enable pgvector and the worker.
  The [indexing guide](proposals/indexed-search.md) describes the service contract, reindexing, thresholds and failure modes.
  Keep default lexical ranking to run without the worker or an embedding service.
- Web session storage is independent of caching and search. One replica can use the default memory store.
  Set `HURON_WEB_SESSION_PROVIDER=valkey` for multiple replicas.
  Use a dedicated primary with no eviction and a separate `HURON_WEB_SESSION_URL`.
  Share one secret `HURON_WEB_SESSION_KEY` of 64 random hexadecimal digits across all replicas.
  `HURON_WEB_SESSION_TIMEOUT_MS` defaults to 1000.
  Keep the key and the store stable through rolling upgrades. Replacing the key invalidates sessions and pending sign-ins.
  If Valkey is unavailable, `/readyz` and requests that need the session store return HTTP 503.
  The web keeps the session cookie for a retry. It never switches to an empty local store.
  The process can still serve `/healthz` and `/docs` without Valkey.

### Collect metrics

Give each service a separate bearer token. Set `HURON_WEB_METRICS_TOKEN` for the web.
Set `HURON_METRICS_TOKEN` separately for the API and the indexer.
Without a token, the service disables its metrics endpoint.
Configure Prometheus to read `/metrics` on each pod through the internal network.
Use the application port for the API and web, and port 9090 for the indexer.
Send the token in the `Authorization` header. Keep the endpoints off public routes.

See [Monitoring](architecture.md#monitoring) for the meaning of the measurements.
The [monitoring guide](../deploy/monitoring/README.md) includes a scrape example, Grafana dashboards and tracing instructions.

### Export logs and traces

The API can send selected events and spans to an internal OpenTelemetry Collector.
Use the [site settings](deployment/configuration.md#logs-metrics-and-traces) for an existing receiver.
To run a separate Collector with GreptimeDB, follow the [centralized example](../deploy/monitoring/README.md#run-the-centralized-example).
Apply the preset before the site file. The site file takes precedence.

An unreachable receiver does not block startup, readiness or requests.
Check `huron_telemetry_dropped_total` for missed exports and the Collector queue for failed writes to storage.
Huron always records catalog audit history in PostgreSQL.

### Verify a monitored installation

For the [Full preset](deployment/presets.md#full-deployment), check one request across all three signals.
Use a test installation with `config.log_level: INFO` and `telemetry.sampleRatio: 1`.
Keep the name `huron-api` in your queries even if the site uses a different display name.

1. Request `/jwks.json` without a `traceparent` header. Expect HTTP 200.
2. Find the `api.request_completed` event for `jwks` in the API log.
   Copy its `trace_id` and `span_id`. Health probes do not produce request summaries.
3. After the Collector sends its batch, find the same IDs in GreptimeDB.
   Replace `TRACE_ID` in both queries. A PostgreSQL span can appear under the request when the API reads the keys.

```sql
SELECT timestamp, body, span_id FROM huron_logs
WHERE trace_id = 'TRACE_ID' ORDER BY timestamp;

SELECT timestamp, span_name, span_id, parent_span_id FROM huron_traces_v2
WHERE trace_id = 'TRACE_ID' ORDER BY timestamp;
```

4. After the next scrape, run this PromQL query in Grafana.
   Look for an increase in the `2xx` total across the API pods. Metrics have no trace or span IDs.

```text
sum by (status) (huron_http_requests_total{operation="jwks"})
```

| Symptom | What to check |
| --- | --- |
| A log has a trace ID but no matching span | Check the sampling ratio and the incoming parent's sampling flag. Unsampled requests can still produce logs. |
| The API reports dropped records | Check the `operation` label for `logs` or `traces`. Verify receiver access, TLS trust and OTLP/HTTP JSON support. |
| The Collector receives data but the tables stay empty | Check the Collector queue, GreptimeDB database name, write permissions and trace pipeline. |
| Only metrics are missing | Check pod readiness, release labels, monitoring namespaces and the bearer token for each scrape job. |
| Each event appears twice | Check whether the platform also forwards the API's standard output to the same database. |

To stop export, disable both `telemetry.logs` and `telemetry.traces` in the site file and redeploy.
Keep the scrape credentials to continue collecting metrics.
The [Minimal preset](deployment/presets.md#minimal-deployment) turns off export and metrics unless the site file overrides it.
