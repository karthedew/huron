# Huron site configuration

Start with [the site file](../../deploy/huron.example.yaml). Choose an optional [deployment preset](presets.md).
Use one file per installation. Keep the file under version control and store credentials separately.
See [Deploy Huron](../../deploy/README.md) for build, install and upgrade commands.

| To configure | Sections |
| --- | --- |
| Identity and access | [Site identity](#site-identity) · [OIDC](#oidc-and-role-assignments) · [Organizations](#organizations) |
| Application services | [Images](#images) · [Web](#web-and-sign-in) · [PostgreSQL](#postgresql-and-migrations) · [Valkey](#sessions-and-cache) |
| Optional features | [Search and indexing](#search-and-indexing) · [Raw storage](#raw-storage) · [Monitoring](#logs-metrics-and-traces) |
| Connectivity | [Ports and hosts](#ports-and-hosts) · [Podman and Swarm](#podman-and-swarm) · [Trust](#certificate-trust) · [Network policy](#network-policy) |
| Capacity and placement | [Replicas](#replicas-and-autoscaling) · [Resources and scheduling](#resources-and-scheduling) |
| Operations | [Credentials](#secret-keys) · [Overrides](#environment-overrides) · [Checks](#check-a-change) |

## How to read this reference

A dot separates nested YAML keys. For example, `config.datalake_name` and `web.enabled` appear in separate mappings.

```yaml
config:
  datalake_name: Climate Archive
web:
  enabled: true
```

The tables give defaults from the [chart](../../deploy/helm/huron/values.yaml) and the [API settings](../../src/huron/applications/api/settings.py).
The example enables the web, selects OIDC groups and uses one API replica.
It chooses JSON logs at level `INFO`. The chart alone defaults to console logs.
An omitted field has no explicit chart value. Use `""` for an empty string and `[]` for an empty list.

- Merge each example into the corresponding section. Avoid duplicate keys. Quote image tags and strings that YAML could interpret as numbers or booleans.
- Helm merges mappings and replaces lists. Supply the preset first, then your site file. Your site settings override the preset.
  The [standalone renderer](../../deploy/standalone/README.md) accepts one site file and an optional `--preset` with the same precedence.
- Helm and the renderer write only `config` to `/etc/huron/huron.yaml` for the API and worker.
  The web reads environment variables. Never point `HURON_CONFIG_FILE` at the full site file.
- Helm checks the [values schema](../../deploy/helm/huron/values.schema.json) and combinations of fields. The services check their settings at startup.
  Check the rendered output for typos, especially outside `config`.

## Site identity

| Field | Type and default | Purpose and limits |
| --- | --- | --- |
| `config.datalake_name` | String, `Datalake` | Public name on the web and API. Use 1–80 characters before trimming. Omit controls and angle brackets. |
| `config.instance_id` | UUID string, required | Generate once with `uuidgen`. Retain this ID across upgrades and name changes. Use a distinct ID for each installation. |
| `config.issuer` | String, required | Public HTTPS base URL of the API. Huron uses it as the issuer of its own tokens. |
| `config.audience` | String, `huron` | Audience of Huron tokens. Keep it stable across replicas. |
| `config.token_ttl_seconds` | Integer, `28800` | Maximum token lifetime in seconds, at least 1. Group evidence can expire earlier. |
| `config.key_overlap_hours` | Integer, `24` | Hours to accept the previous signing key after rotation, at least 0. Allow time for outstanding tokens. |
| `config.key_cache_seconds` | Integer, `60` | Time each API process can reuse its key ring. Zero disables reuse between requests. |

The name must contain a non-space character. Huron trims leading and trailing whitespace.
The chart passes the name to the web as `PUBLIC_DATALAKE_NAME`. Changing it leaves the instance ID and client registrations intact.

## OIDC and role assignments

All modes use OpenID Connect (OIDC) for sign-in. The authorization mode determines which grants apply.

| Field | Type and default | Purpose and limits |
| --- | --- | --- |
| `config.company_issuer` | String, required | Exact issuer in the provider's ID tokens. Use the same URL for discovery and browser sign-in. |
| `config.company_audience` | String, required | Audience that every company ID token must include in `aud`. The example uses `huron-cli`. |
| `config.company_client_ids` | List of nonblank strings, `[]` | Restrict the authorized party to these clients. Empty leaves the audience and authorized-party checks in effect. |
| `config.authorization_revision` | Integer, `1` | Use 1 to 9007199254740991. Increase for administrator, identity policy, mode or organization changes. |
| `config.authorization_mode` | String, `directory` | Choose `oidc_groups`, `internal` or `directory`. |
| `config.groups_pointer` | String, omitted | JSON Pointer to the verified ID token's group list. Required only in `oidc_groups`. Omit in other modes. |
| `config.platform_admin_group` | String, `""` | Exact group name for platform administration. Required in `oidc_groups`, optional in `directory`. |
| `config.platform_admin_user_id` | UUID string, omitted | Huron account ID of the configured administrator. Required in `internal`, optional in `directory`. |
| `config.group_directory_url` | String, `""` | Optional group service base URL for `directory` only. The API requests `GET /users/{username}/groups` at token exchange. |

Follow the [authorization revision procedure](../operator.md#authorization-revisions) for the first upgrade and administrator rotation.
An older revision or different authorization settings at the same revision prevent startup.
For rollback, deploy the previous settings with a higher revision.

For multiple audiences, set `azp` to the requesting client's ID and include it in `aud`.
For a single audience, Huron uses that audience when `azp` is absent.
For example, a web token can have `"aud": ["huron-web","huron-cli"]` and `"azp": "huron-web"`.
Register both clients with the provider. Include both in the allowlist when both need access.

### Read groups from an ID token

```yaml
config:
  company_issuer: https://login.example.org/realms/company
  company_audience: huron-cli
  company_client_ids: [huron-web, huron-cli]
  authorization_mode: oidc_groups
  groups_pointer: /realm_access/roles
  platform_admin_group: datalake-admins
```

Remove `group_directory_url` and `platform_admin_user_id`. Include the administrator’s exact group name in the ID token.
Configure the provider to issue the claim for both clients. A claim present only in an access token cannot supply groups.

| ID token fragment | Pointer |
| --- | --- |
| `{"groups":["science"]}` | `/groups` |
| `{"realm_access":{"roles":["science"]}}` | `/realm_access/roles` |
| `{"teams":[{"names":["science"]}]}` | `/teams/0/names` |
| `{"https://id.example.org/groups":["science"]}` | `/https:~1~1id.example.org~1groups` |
| `{"org~teams":["science"]}` | `/org~0teams` |

Use `~1` for a slash within a key and `~0` for a tilde.
Supply up to 512 nonblank strings, each at most 255 characters without a null character.
An empty array grants no roles. A missing or malformed claim blocks sign-in. Huron never queries a directory as a fallback.

The token must have a valid issue time (`iat`). Group evidence expires at the earlier of token expiry and 15 minutes after issue.
The web ends its session 30 seconds before the Huron token expires. Users sign in again for fresh evidence.

### Use account grants or a directory

- For `internal`, set `platform_admin_user_id`. Remove `groups_pointer`, `platform_admin_group` and `group_directory_url`.
  Obtain the account UUID with `datalake whoami` and check it with the intended administrator before switching.
  Keep the issuer, audience and client settings. Huron ignores group grants.
- For `directory`, the optional service returns a JSON object such as `{"groups":["science"]}`.
  A 404 means no groups. Without that service, use account grants. Omit `groups_pointer`.

Review [assignment sources](../operator.md#choose-one-assignment-source) before changing modes.
A switch preserves inactive grants in the database. Check the initial administrator and sign in again after a change.

## Organizations

Omit `config.organizations` to manage organizations through the API, CLI or web.
A list, including `[]`, reserves organization creation for the file.
The API reconciles names, descriptions and organization group assignments on each new authorization revision.
Removing a declaration leaves the organization and its data in place.

```yaml
config:
  organizations:
    - name: climate
      display_name: Climate Research
      description: Atmospheric observations
      groups:
        org_admin: [climate-admins]
        contributor: [climate-writers]
        reader: [climate-readers]
```

Each `config.organizations[]` entry uses these fields.

| Field | Type and default | Purpose and limits |
| --- | --- | --- |
| `name` | String, required | Unique identifier of 1–63 lowercase letters, digits, hyphens or underscores. Start with a letter or digit. Reserve `huron` and `metadata`. |
| `display_name` | String, `""` | Public title. Empty uses `name`. |
| `description` | String, `""` | Public description. |
| `groups` | Mapping, `{}` | Complete set of group assignments. Omitted roles receive empty lists. |
| `groups.org_admin` | String list, `[]` | Organization administrators. |
| `groups.contributor` | String list, `[]` | Contributors across the organization. |
| `groups.reader` | String list, `[]` | Readers across the organization. |
| `groups.catalog_admin` | String list, `[]` | Organization-wide catalog administrators in `directory` mode only. |
| `root`, `export` | Legacy strings, omitted | The API ignores both. It also accepts null for `root`. |

Use nonempty group names without leading or trailing whitespace. Huron removes duplicates.
In `oidc_groups`, assign Catalog Admin on each catalog. In `internal`, grant roles to individual accounts at the supported scopes.
The file controls declared groups independently of account grants.

## Images

The default registry path is `image-registry.openshift-image-registry.svc:5000/huron`.
Set both repositories to your own paths and select immutable tags.
The [application chart](../../deploy/helm/huron/Chart.yaml) deploys no PostgreSQL, Valkey or identity provider images.

| Field | Type and default | Purpose and limits |
| --- | --- | --- |
| `image.repository` | String, default path plus `/huron` | API repository. Migrations and the indexing worker use the same image. |
| `web.image.repository` | String, default path plus `/huron-web` | Web repository. |
| `image.tag`, `web.image.tag` | String, `""` | Empty uses the chart's `appVersion`, currently `1.0.0`. |
| `image.pullPolicy`, `web.image.pullPolicy` | String, `IfNotPresent` | Kubernetes only. Choose `Always`, `IfNotPresent` or `Never`. |
| `imagePullSecrets` | List, `[]` | All Kubernetes workloads. Each item names a registry Secret, for example `{name: registry-credentials}`. |

For a private registry on Podman or Swarm, sign in to the registry on the target.
Swarm sends the registry credentials with the stack deployment.

## Web and sign-in

| Field | Type and default | Purpose and limits |
| --- | --- | --- |
| `web.enabled` | Boolean, `false` | Deploy the web server. The site example sets this to `true`. |
| `web.origin` | String, `""` | Required when enabled. Exact browser origin, for example `https://huron.example.org`. Sets `ORIGIN`. |
| `web.apiUrl` | String, `""` | Optional API origin for the web server. Empty uses the release's API Service or `http://api:8080` in a standalone bundle. |
| `web.apiTimeoutMs` | Integer, `10000` | API timeout in milliseconds, 1–600000. Token exchange allows the larger of 35 seconds and three times this timeout. |
| `web.oidc.issuer` | String, `""` | Empty uses `config.company_issuer`. The web strips trailing slashes. Keep the resulting issuer identical to the API's provider issuer. |
| `web.oidc.clientId` | String, `huron-web` | Registered client ID without whitespace or control characters. Include it in a configured allowlist. |
| `web.oidc.scopes` | String, `openid profile email` | Space-separated scopes. Include `openid`. Add a group scope only if the provider requires one. |
| `web.oidc.logout` | Boolean, `true` | Continue sign-out at the provider's end-session endpoint when available. |
| `web.oidc.existingSecret` | String, `""` | Name of the confidential client's Secret. Empty selects a public client. |
| `web.oidc.secretKey` | String, `HURON_WEB_OIDC_CLIENT_SECRET` | Key to read from that Secret. |
| `web.mountPrefix` | Legacy string, omitted | The web ignores it. |

Origins contain the scheme, hostname and optional port. Omit paths, credentials, queries and fragments.
The web appends `/api/v1` to the API origin. Preserve the browser's `Origin` header at the proxy.

For the example web origin, register both addresses with the provider.

- Sign-in callback — `https://huron.example.org/auth/callback`
- Return after sign-out — `https://huron.example.org/login?status=signed-out`

## PostgreSQL and migrations

Provision PostgreSQL 18 independently. The lexical search migration requires `pg_trgm`.
Prepare the extension first if the migration role cannot create it.
Back up the database before an upgrade. [Rehearse a major upgrade](../operator.md#upgrade-postgresql) on an isolated copy.

| Field | Type and default | Purpose and limits |
| --- | --- | --- |
| `config.store` | String, `postgres` | Use `postgres` for persistent data. Use `memory` only for disposable tests. |
| `database.existingSecret` | String, `huron-db` | Existing Secret for the API and worker. |
| `database.key` | String, `HURON_DATABASE_URL` | Key for the PostgreSQL URL in the runtime and migration Secrets. |
| `database.maxConnections` | Integer, `0` | Available database limit. Zero skips the budget check for fixed replicas. API autoscaling requires a positive limit. |
| `database.reservedConnections` | Integer, `10` | Connections to reserve for other clients and administration, at least 0. |
| `config.pool_size` | Integer, `10` | Maximum connections per API process, at least 1. |
| `config.pool_min_size` | Integer, `1` | Startup connections per process, 1 through `pool_size`. |
| `config.pool_acquire_timeout_seconds` | Number, `8` | Positive, finite checkout deadline. The API returns 503 on timeout. Running queries have separate timing. |
| `config.statement_cache_size` | Integer, `100` | Prepared statements per connection, at least 0. Zero disables the cache. |
| `migrate.enabled` | Boolean, `true` | Run `alembic upgrade head` before the application update. Disable only when managing the schema separately or using memory. |
| `migrate.existingSecret` | String, `""` | Optional direct connection for schema changes. Empty uses `database.existingSecret`. |
| `migrate.backoffLimit` | Integer, `2` | Kubernetes Job retry limit, at least 0. Standalone scripts stop on a failed migration. |

The migration can run on a web-only release. It changes the schema of the existing database when revisions are pending.
The chart leaves the PostgreSQL deployment under separate control.

For `memory`, choose one API replica and at most one web replica. Disable autoscaling, indexing and migrations.
The rendered API still references the database Secret. Restarting the process discards all in-memory records and signing keys.

### Calculate the connection budget

Use the maximum API replica count, including the autoscaler ceiling.
The chart allows one draining deployment, one surge process per workload and one migration.

```text
API      = (2 × API replicas + 1) × pool_size
indexing = 2 × worker replicas + 1, or 0 if disabled
required = API + indexing + 1 + reservedConnections
```

For six API replicas, eight connections per process, one worker and ten reserved connections, the result is 118.
Set `database.maxConnections` to the actual server limit. This check cannot change the database limit.
For a connection pooler, review the [PgBouncer guidance](../../deploy/README.md#pgbouncer-evaluation).

## Sessions and cache

Sessions preserve sign-ins. The API cache stores disposable schema documents and query embeddings.
Give each store a separate Valkey primary, Secret and access policy. You can enable either independently.

| Field | Type and default | Purpose and limits |
| --- | --- | --- |
| `web.sessions.provider` | String, `memory` | Choose `memory` for one process or `valkey` for shared sessions. Multiple web replicas or web autoscaling require Valkey. |
| `web.sessions.existingSecret` | String, `""` | Required for Valkey. Include both the URL and shared key. |
| `web.sessions.timeoutMs` | Integer, `1000` | Valkey command timeout in milliseconds, 1–600000. |
| `config.cache.provider` | String, `disabled` | Choose `disabled`, `local` for each API process, or `valkey` for a shared cache. |
| `cacheSecret` | String, `""` | Required for Valkey caching. Use a different Secret from the session store. |
| `config.cache.ttl_seconds` | Integer, `300` | Cache lifetime in seconds, 1–86400. |
| `config.cache.max_bytes` | Integer, `262144` | Maximum bytes per serialized entry, 1–4194304. |
| `config.cache.entries` | Integer, `512` | Local entry limit, at least 1. The local store evicts the least recently used entry. |
| `config.cache.pool_size` | Integer, `4` | Valkey connections per API process, at least 1. |
| `config.cache.timeout_seconds` | Number, `0.05` | Positive Valkey deadline of at most 5 seconds. Includes waiting, connection, authentication and command execution. |

```yaml
web:
  sessions:
    provider: valkey
    existingSecret: huron-sessions
config:
  cache:
    provider: valkey
cacheSecret: huron-cache
```

Use `noeviction` and durable writes for sessions. Set a memory limit and eviction policy for the cache.
Cache errors permit uncached reads. Session outages return 503 for protected requests and logout.
A restart ends in-memory sessions. Keep the shared primary and key stable during rolling updates.
See [shared sessions](../../web/README.md#shared-sessions) for permissions, failover and verification.

## Search and indexing

Lexical ranking works without an indexer. Hybrid ranking adds a comparison of collection vectors.
Install the PostgreSQL `vector` extension and provision a private embedding endpoint before starting workers.

| Field | Type and default | Purpose and limits |
| --- | --- | --- |
| `config.search.ranking` | String, `lexical` | Choose `lexical` or `hybrid`. Hybrid requires PostgreSQL, an endpoint and a model. |
| `config.search.fuzzy` | Boolean, `true` | Allow a spelling suggestion for eligible single-word searches with no matches. |
| `config.search.endpoint` | String, omitted | Internal HTTP or HTTPS URL for embedding requests. Omit credentials, queries and fragments. |
| `config.search.model` | String, omitted | Versioned model name. Supply 1–128 characters and at least one non-space character for hybrid search. |
| `config.search.dimensions` | Integer, `384` | Expected length of each embedding vector, 1–16000. |
| `config.search.timeout_seconds` | Number, `0.25` | Positive embedding deadline of at most 30 seconds. The API uses lexical ranking on inference failure. |
| `config.search.min_similarity` | Number, `0.5` | Minimum cosine similarity, −1 through 1. |
| `config.search.rrf_k` | Integer, `60` | Reciprocal rank fusion constant, 1–10000. |
| `worker.enabled` | Boolean, `false` | Run the indexing worker with the API image. Requires hybrid ranking. |
| `worker.replicaCount` | Integer, `1` | Number of workers, at least 1. Each uses one database connection. |

```yaml
config:
  search:
    ranking: hybrid
    endpoint: https://embeddings.internal.example/embed
    model: science-v1
    dimensions: 384
worker:
  enabled: true
```

Keep the same model and dimensions on every API and worker process.
For a model change, stop old workers and follow the [reindexing procedure](../proposals/indexed-search.md#background-work-and-recovery).
The embedding service receives query text and selected published metadata. Limit access to that service.

## Raw storage

`config.filesystem_enabled` is an optional Boolean. Omit it to use the existing Raw profiles.
Set it to `true` to require at least one profile. Set it to `false` to suspend filesystem operations.
Keep the original profiles for the restart. See [directory operations](../operator.md#optional-nfs-directories-and-downloads).

`config.raw_profiles` is a mapping. Its default `{}` leaves optional NFS management off.
Each profile name starts with a lowercase letter or digit. Use 1–63 lowercase letters, digits, underscores or hyphens.
Include every field below under each profile. Use distinct filesystems, sources, reader URLs and credential variables across profiles.

| Field | Type | Purpose and limits |
| --- | --- | --- |
| `filesystem` | String | Volume identifier, 1–100 ASCII letters, digits, dots, underscores or hyphens. |
| `source` | String | NFS export such as `nfs.internal:/climate`, without whitespace. |
| `mount` | String | Canonical absolute mount path below root. Omit whitespace, parent references and trailing slashes. |
| `owner_uid` | Integer | Owner UID, 1–2147483647. |
| `reader_uid` | Integer | Reader UID, 1–2147483647. Use a different UID from the owner. |
| `writer_gid` | Integer | Numeric group of writers, 1–2147483647. |
| `writer_group` | String | Writer group name, 1–255 characters. |
| `reader_url` | String | Private HTTPS origin with a hostname and optional port. Omit the path and trailing slash. |
| `reader_secret_env` | String | Variable name beginning with `HURON_READER_`. Append uppercase letters, digits or underscores. |

```yaml
config:
  raw_profiles:
    climate:
      filesystem: climate-volume
      source: nfs.internal:/climate
      mount: /lake
      owner_uid: 2100
      reader_uid: 2101
      writer_gid: 4201
      writer_group: climate-writers
      reader_url: https://reader-climate.internal
      reader_secret_env: HURON_READER_CLIMATE
extraEnv:
  - name: HURON_READER_CLIMATE
    valueFrom:
      secretKeyRef:
        name: climate-reader
        key: credential
```

Deploy the directory owner and read-only reader separately. Only these processes mount the export.
The indexing worker has a different purpose and needs no mount.
Follow [NFS provisioning](../operator.md#optional-nfs-directories-and-downloads) before binding an empty organization.
The binding is permanent. Preserve its profile name and volume identity.

## Polaris readers

`config.polaris_enabled` is a Boolean. The default is `false`.
Set it to `true` to allow local catalogs and namespaces for Polaris without a directory reservation.
This setting works with or without filesystem profiles. It creates no remote objects.

`config.polaris_provisioning_enabled` is a Boolean. The default is `false`, including on upgrade.
Keep it disabled for discovery. The API requires both switches to accept, retry or cancel a registration request.
Administrators can still inspect existing requests. Disabling provisioning preserves reservations.
Drain older API replicas and stop older workers before relying on this switch.
Configure the [provisioning worker](../../deploy/polaris/README.md#run-a-single-provisioning-request) separately.
The chart's `worker` runs the search indexer.

`config.polaris_readers` is a list of approved catalog readers. It defaults to `[]`.
Each reader needs a separate client, role and Secret reference. Only the API receives these credentials.
The metadata reader has no permission to create objects or issue storage credentials.
Review [native metadata permissions](../../deploy/polaris/README.md#native-metadata) before you enable reads.
Use a separate `detail_role` for each nested namespace.

Use the local IDs and the exact remote identities from your approved inventory.
The example uses fictitious IDs. The single namespace segment contains a dot.
Use an HTTPS origin without a path or credentials. Keep secrets outside the values file.

```yaml
config:
  polaris_enabled: true
  polaris_provisioning_enabled: false
  polaris_readers:
    - catalog_id: "191d0b1d-0a69-4aa4-81cc-9891826b0d82"
      deployment: lab
      realm: HURON
      catalog: solar
      identity: solar-2026
      endpoint: https://polaris.example.org
      role: solar-reader-1
      client_id: solar-reader-client
      client_secret_env: HURON_POLARIS_READER_SOLAR
      namespaces:
        - namespace_id: "9e2aabff-f2df-46de-baf6-6a16a5f0629a"
          namespace: ["wind.10s"]
          identity: wind-2026
          icechunk: [speed]
          iceberg:
            stations: "1ac66997-4283-4599-8a62-d827e2616891"
extraEnv:
  - name: HURON_POLARIS_READER_SOLAR
    valueFrom:
      secretKeyRef:
        name: huron-solar-reader
        key: client-secret
```

For filesystem only, keep Polaris off and supply the Raw profile and reader.
For Polaris only, omit Raw profiles or set `config.filesystem_enabled` to `false`.
For both, combine the two mappings under one `config` key. Include both Secret references in one `extraEnv` list.
Helm replaces a list when a later values file defines the same key.
The API needs network access to each enabled reader or provider. Check the [network policy](#network-policy) before rollout.

## Logs, metrics and traces

Select a [monitoring preset](presets.md) for a starting point. The site file can override each value.
Huron sends application logs to standard output. Only the API exports logs and traces over OTLP.
Prometheus or a Collector reads metrics separately from each process.

| Field | Type and default | Purpose and limits |
| --- | --- | --- |
| `config.log_format` | String, `console` | Choose `console` or `json`. JSON uses selected event fields and suppresses Uvicorn access lines. |
| `config.log_level` | String, `INFO` | Minimum level. Choose `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` in any case. |
| `metricsSecret` | String, `""` | Name of the Secret for API scrapes on port 8080. Empty disables API metrics. |
| `web.metricsSecret` | String, `""` | Secret for web scrapes on port 3000. Empty disables web metrics. |
| `worker.metricsSecret` | String, omitted | Omit to inherit `metricsSecret`. Use a distinct Secret for worker scrapes on port 9090. Set `""` to disable them. |
| `telemetry.endpoint` | String, `""` | OTLP receiver origin. Required for either exporter. Use HTTP or HTTPS with an optional port from 1 to 65535. |
| `telemetry.traces` | Boolean, `false` | Export API request spans and PostgreSQL transaction spans. |
| `telemetry.logs` | Boolean, `false` | Export API events. Requires `config.log_format: json`. |
| `telemetry.sampleRatio` | Number, `1` | Fraction of new traces to sample, 0 through 1. Existing parent spans supply their sampling decision. |
| `telemetry.headersSecret` | String, `""` | Optional Secret with OTLP headers. Requires an HTTPS endpoint. |

```yaml
config:
  log_format: json
  log_level: INFO
metricsSecret: huron-api-metrics
web:
  metricsSecret: huron-web-metrics
worker:
  metricsSecret: huron-worker-metrics
telemetry:
  endpoint: https://collector.example.org:4318
  traces: true
  logs: true
  sampleRatio: 0.1
  headersSecret: huron-otlp
```

Use a trusted receiver that accepts OTLP over HTTP with JSON. Omit the path, trailing slash, credentials, query and fragment.
The API uses service name `huron-api` and appends `/v1/traces` and `/v1/logs`.
A bounded queue can drop records when the receiver fails or falls behind.
Choose one collection path per log stream to avoid duplicate events.

Keep `/metrics` private. Send the matching bearer token with each scrape.
The API and web share their HTTP ports with metrics. Block this path at the public proxy.
See [monitoring](../../deploy/monitoring/README.md) for dashboards and collection instructions.

## Ports and hosts

Keep public hosts consistent with `config.issuer` and `web.origin`.
The service ports also select published ports in standalone bundles.
Route, Ingress and Service type settings apply only to clusters.

| Field | Type and default | Purpose and limits |
| --- | --- | --- |
| `service.port` | Integer, `8080` | API Service or published port, 1–65535. The API listens on 8080. |
| `web.service.port` | Integer, `3000` | Web Service or published port, 1–65535. The web listens on 3000. |
| `service.type` | String, `ClusterIP` | API Service type, for example `ClusterIP`, `NodePort` or `LoadBalancer`. The web uses a cluster IP. |
| `route.enabled`, `web.route.enabled` | Boolean, `true` | Create OpenShift Routes with edge TLS termination and HTTP redirects. |
| `route.host`, `web.route.host` | String, `""` | Hostname without scheme or port. Empty lets OpenShift assign the host. |
| `route.timeout` | String, `60s` | OpenShift router timeout for the API. |
| `web.route.timeout` | String, omitted | OpenShift router timeout for the web, for example `60s`. Omit to use the router default. |
| `ingress.enabled`, `web.ingress.enabled` | Boolean, `false` | Create Kubernetes Ingress resources for the API and web respectively. |
| `ingress.className`, `web.ingress.className` | String, `""` | Select an Ingress class. Empty uses the cluster default. |
| `ingress.annotations`, `web.ingress.annotations` | Mapping, `{}` | Controller-specific annotations. Quote all values as strings. |
| `ingress.host` | String, `huron.example.org` | Public API hostname for the Ingress rule. |
| `web.ingress.host` | String, `huron-web.example.org` | Public web hostname for the Ingress rule. |
| `ingress.tls`, `web.ingress.tls` | List, `[]` | Each entry has a `hosts` list and a `secretName` for the certificate and private key. |

For Kubernetes, disable both Routes. Set the Ingress hosts, TLS hosts and certificate names together.
Use the [Kubernetes example](../../deploy/kubernetes.yaml) to match the site example.
For OpenShift, check that the router certificate covers both Route hosts.

## Podman and Swarm

| Field | Type and default | Purpose and limits |
| --- | --- | --- |
| `standalone.network` | String, `""` | Existing external network for the application and migration. Empty uses each project's own network. |
| `standalone.publishPorts` | Boolean, `true` | Publish the API and web on distinct host ports. Set `false` for a proxy on the application network. |
| `standalone.bindAddress` | String, `127.0.0.1` | Podman only. IPv4 address for published ports. Swarm publishes on all nodes. |

Use ASCII letters, digits, dots, underscores or hyphens for the network. Start with a letter or digit.
For Swarm, choose an overlay network. Give each installation its own network to avoid service name conflicts.

```yaml
replicaCount: 1
standalone:
  network: climate-private
  publishPorts: false
```

Attach the proxy to `climate-private`. Forward traffic to `api:8080` and `web:3000`.
Check that the application and migration containers can reach PostgreSQL.
A loopback address inside a container points to that container.

Use `--preset minimal`, `--preset standard` or `--preset full` to apply monitoring defaults before the site file.
For example, run one of these commands with a new output directory.

```sh
uv run python deploy/standalone/render.py podman .local/site.yaml .local/podman-release --preset minimal
uv run python deploy/standalone/render.py swarm .local/site.yaml .local/swarm-release --preset standard
```

Podman requires one replica for each enabled service. Swarm uses fixed replica counts.
The renderer rejects autoscaling and ConfigMap trust bundles. It omits Kubernetes routing, placement, resource limits and network policies.
See the [standalone guide](../../deploy/standalone/README.md) for credential creation, rollout and recovery.

## Certificate trust

For private certificate authorities on Kubernetes or OpenShift, prepare a PEM bundle of trusted roots.
Include every internal and public root that the API needs. Exclude private keys.
Create the ConfigMap before migration.

| Field | Type and default | Purpose and limits |
| --- | --- | --- |
| `trustBundle.existingConfigMap` | String, `""` | DNS-compatible ConfigMap name, at most 253 characters. Empty retains image defaults. |
| `trustBundle.key` | String, `ca-bundle.crt` | ConfigMap data key, 1–253 letters, digits, dots, underscores or hyphens. Avoid `.` and the prefix `..`. |
| `trustBundle.postgres` | Boolean, `false` | Requires a ConfigMap. Sets `PGSSLROOTCERT` and `PGSSLMODE=verify-full` for API, worker and migration connections. |

The chart mounts the selected key at `/etc/huron-trust/ca-bundle.crt`.
The API uses `SSL_CERT_FILE` for sign-in. The web uses `NODE_EXTRA_CA_CERTS`.
The Polaris reader and the embedding worker ignore environment settings for HTTP.
Their endpoints need certificates that the HTTP clients in the image trust.

For PostgreSQL verification, omit TLS options from the database URL and use a hostname the certificate covers.
Choose a new ConfigMap name on rotation. See [trust and rollout](../../deploy/argocd/README.md#trust-and-rollout).

## Network policy

These settings create Kubernetes NetworkPolicies for the API, web and worker.
Check that the cluster enforces them. The migration Job needs separate access under a default-deny policy.

| Field | Type and default | Purpose and limits |
| --- | --- | --- |
| `networkPolicy.enabled` | Boolean, `false` | Restrict inbound traffic. The API also accepts requests from this release's web pods. |
| `networkPolicy.ingressNamespaces` | String list, `[openshift-ingress]` | At least one router namespace. Routers can reach the API and web HTTP ports. |
| `networkPolicy.monitoringNamespaces` | String list, `[openshift-monitoring, openshift-user-workload-monitoring]` | At least one monitoring namespace. Allows HTTP scrapes and enabled worker metrics. |
| `networkPolicy.egress` | Rule list or null, `null` | Null leaves egress to cluster policy. An empty list allows no egress through this policy. |

Each egress rule can specify destination peers in `to` and protocols and ports in `ports`.
Allow DNS, PostgreSQL, OIDC and the web-to-API connection.
Add Valkey, directory, collector, embedding, Polaris HTTPS and private reader destinations as needed.

## Replicas and autoscaling

| Field | Type and default | Purpose and limits |
| --- | --- | --- |
| `replicaCount` | Integer, `2` | Fixed API replica count, at least 0. The example selects 1. |
| `web.replicaCount` | Integer, `1` | Fixed web replica count, at least 0. Use shared sessions above 1. |
| `autoscaling.enabled`, `web.autoscaling.enabled` | Boolean, `false` | Enable the corresponding Kubernetes CPU autoscaler. It controls replicas instead of the fixed count. |
| `autoscaling.minReplicas`, `web.autoscaling.minReplicas` | Integer, `2` | Minimum replicas, at least 1. |
| `autoscaling.maxReplicas`, `web.autoscaling.maxReplicas` | Integer, `6` | Maximum replicas, at least the minimum. Use it in the API connection budget. |
| `autoscaling.targetCPU`, `web.autoscaling.targetCPU` | Integer, `70` | Positive target percentage of requested CPU. |
| `disruptionBudget`, `web.disruptionBudget` | Boolean, `true` | Create a Kubernetes disruption budget permitting one unavailable replica per workload. |
| `topologyKey` | String, `kubernetes.io/hostname` | Nonempty node label for spreading API, web and worker pods. The scheduler can admit uneven placement. |

Both autoscalers require PostgreSQL, a CPU request and the cluster resource metrics API.
Set `database.maxConnections` for the API autoscaler. The web autoscaler requires shared Valkey sessions even at one replica.
A single replica can become unavailable during maintenance.
The in-memory API and web with in-memory sessions each use a replacement rollout on Kubernetes.

## Resources and scheduling

Each Kubernetes resource mapping accepts `requests.cpu`, `requests.memory`, `limits.cpu` and `limits.memory`.
Use Kubernetes quantity strings. For example, `500m` is half a CPU and `256Mi` is 256 mebibytes.

| Mapping | Default CPU request | Default memory request | Default CPU limit | Default memory limit |
| --- | --- | --- | --- | --- |
| `resources` | `200m` | `256Mi` | `"1"` | `512Mi` |
| `web.resources` | `100m` | `128Mi` | `500m` | `256Mi` |
| `worker.resources` | `100m` | `128Mi` | `"1"` | `512Mi` |
| `migrate.resources` | `100m` | `128Mi` | `500m` | `256Mi` |

Measure memory and CPU at production load before selecting limits.
The following fields apply only to API pods.

| Field | Type and default | Purpose and limits |
| --- | --- | --- |
| `podAnnotations` | Mapping, `{}` | Additional string annotations. Keep `checksum/config` under chart control. |
| `podLabels` | Mapping, `{}` | Additional string labels. Avoid selector labels. The chart reserves `huron.io/metrics`. |
| `nodeSelector` | Mapping, `{}` | Require matching node label values. |
| `tolerations` | List, `[]` | Kubernetes tolerations for node taints. |
| `affinity` | Mapping, `{}` | Kubernetes node or pod affinity and anti-affinity rules. |

## Secret keys

Create each required Secret before deploying. Keep credentials out of YAML, Git, rendered output and command history.
Use one nonempty value per key without a trailing newline. Percent-encode usernames and passwords in connection URLs.

| Site reference | Secret key | Contents |
| --- | --- | --- |
| `database.existingSecret` | `database.key` | Runtime PostgreSQL URL, for example `postgresql://huron:PASSWORD@db.example.org:5432/huron`. |
| `migrate.existingSecret` | `database.key` | Direct PostgreSQL URL for the migration role when separate. |
| `web.oidc.existingSecret` | `web.oidc.secretKey` | Confidential web client secret from the identity provider. |
| `web.sessions.existingSecret` | `HURON_WEB_SESSION_URL` | Session primary URL. Use database zero with no path, `/` or `/0`. |
| `web.sessions.existingSecret` | `HURON_WEB_SESSION_KEY` | 64 hexadecimal digits from 32 random bytes. Generate once with `openssl rand -hex 32`. |
| `cacheSecret` | `HURON_CACHE_URL` | Disposable cache URL. Omit the database path, query and fragment. |
| `metricsSecret`, `worker.metricsSecret` | `HURON_METRICS_TOKEN` | Bearer token for the corresponding service. Use distinct tokens. |
| `web.metricsSecret` | `HURON_WEB_METRICS_TOKEN` | Web bearer token. |
| `telemetry.headersSecret` | `OTEL_EXPORTER_OTLP_HEADERS` | Comma-separated header pairs with URL-encoded values, for example `Authorization=Bearer%20TOKEN`. |
| `extraEnv[].valueFrom.secretKeyRef` | Key for `HURON_READER_*` | Filesystem reader credential of 32–256 unpadded base64url characters. Share only with the matching reader. |
| `extraEnv[].valueFrom.secretKeyRef` | Key for `HURON_POLARIS_READER_*` | OAuth client secret for the approved catalog reader. |
| `ingress.tls[].secretName`, `web.ingress.tls[].secretName` | `tls.crt`, `tls.key` | Ingress certificate chain and matching private key. |

For Valkey, use a single primary endpoint such as `rediss://default:PASSWORD@store.example.org:6379`.
Use `redis://` only on an isolated, trusted network.
Changing the shared session key invalidates existing sessions and sign-ins in progress.

Standalone bundles join each referenced environment Secret name and key with a dot, for example `huron-db.HURON_DATABASE_URL`.
Use at most 64 ASCII letters, digits, dots, underscores or hyphens in the combined name.
Start with a letter or digit. The renderer prints the required names.
For rotation, create a new Secret and change the reference so the application reads the replacement.

## Environment overrides

`extraEnv` and `web.extraEnv` are lists of environment entries. Both default to `[]`.
The first applies only to the API. The second applies only to the web.
Set `name` and either a string `value` or a `valueFrom` mapping.
For portable settings, use a literal string or a required `secretKeyRef` with `name` and `key`.
Use letters, digits and underscores in variable names. Start with a letter or underscore.

API environment variables override the generated file, which overrides application defaults.
For example, `HURON_LOG_LEVEL` overrides `config.log_level`. Use JSON for lists and objects.
`HURON_ORGANIZATIONS` replaces the entire organization list.
`HURON_AUTHORIZATION_REVISION` overrides the revision. Check both variables before deploying a change.
Keep shared API and worker settings in `config` so both processes receive them.

The chart checks reserved names without regard to case.

| Scope | Use these fields | Reserved variables |
| --- | --- | --- |
| API | `config.store` and pool fields | `HURON_STORE`, `HURON_POOL_SIZE`, `HURON_POOL_MIN_SIZE`, `HURON_POOL_ACQUIRE_TIMEOUT_SECONDS` |
| API | Chart-managed process and file | `HURON_CONFIG_FILE`, `WEB_CONCURRENCY`, `UVICORN_WORKERS` |
| API and web | Module switches and reader configuration under `config` | `HURON_FILESYSTEM_ENABLED`, `HURON_RAW_PROFILES`, `HURON_POLARIS_ENABLED`, `HURON_POLARIS_PROVISIONING_ENABLED`, `HURON_POLARIS_READERS` |
| API and web | Configure the provisioning worker separately | All `HURON_PROVISION_*` variables |
| API and web | `config.datalake_name` | `HURON_DATALAKE_NAME`, `PUBLIC_DATALAKE_NAME` |
| Web | `web.sessions` | All `HURON_WEB_SESSION_*` variables |
| API | `telemetry` | `HURON_TELEMETRY_ENABLED` always. With export active, the chart controls the OTLP endpoint, protocol, headers, service name, exporter choices and sampler ratio. |
| API | `config.log_format` | `HURON_LOG_FORMAT` during log export |
| API and web | Matching metrics Secret | `HURON_METRICS_TOKEN` or `HURON_WEB_METRICS_TOKEN` when you specify the corresponding Secret |
| API and web | `trustBundle` | `SSL_CERT_FILE` and `NODE_EXTRA_CA_CERTS` with a bundle. Also `PGSSLMODE` and `PGSSLROOTCERT` with PostgreSQL verification. |

Before upgrading the chart, move any module overrides from `extraEnv` to the corresponding `config` fields.
Use a required Secret key for each reader credential. Keep these references in the API only.
The chart rejects inline values for credentials ending in `_SECRET` or `_TOKEN`, reader credentials and OTLP header variables.
The same restriction applies to the database URL, cache URL, session URL and session key.
Never place `database_url`, `cache_url`, `metrics_token` or `telemetry_enabled` under `config`.
The [chart templates](../../deploy/helm/huron/templates) supply these through environment variables.

## Check a change

Use the same preset and site file for validation and deployment.
For example, run these commands from the repository root with the minimal preset.

```sh
helm lint deploy/helm/huron -f deploy/presets/minimal.yaml -f .local/site.yaml
helm template huron deploy/helm/huron -f deploy/presets/minimal.yaml -f .local/site.yaml
```

1. Inspect the generated `huron.yaml`, images, public hosts, Secret names and migration Job.
2. Check that the chart contains no data service workloads. Manage those through [independent releases](../../deploy/argocd/README.md).
3. For a standalone target, render a fresh directory with the same preset and site file.
4. Check `/readyz` on both enabled services after deployment.
5. Sign in with a platform administrator and a user without grants. Check the site name and roles on Account.
6. For shared sessions, test sign-in and logout across replicas. For monitoring, check each enabled signal at its destination.
