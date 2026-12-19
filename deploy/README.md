# Deploy Huron

Start with the [deployment presets](../docs/deployment/presets.md) to compare requirements and review architecture diagrams.
Use the [YAML reference](../docs/deployment/configuration.md) to check individual fields, defaults and Secret keys.
Use the [isolated Polaris companion](polaris/README.md) to test service identities and shared database recovery.

| Preset | What you need beyond PostgreSQL and OIDC |
| --- | --- |
| [Minimal](presets/minimal.yaml) | No monitoring services. Run the API alone or add a single web process. |
| [Standard](presets/standard.yaml) | A private metrics scraper. Forward JSON logs or export traces to existing infrastructure as needed. |
| [Full](presets/full.yaml) | A [separate monitoring stack](monitoring/README.md). The reference uses the OpenTelemetry Operator, Collector, GreptimeDB and Grafana. |

Copy [huron.example.yaml](huron.example.yaml) to one site file per installation.
The same file configures the API, web, optional indexing worker and migrations.
The API and web use the display name **Datalake** until you change `config.datalake_name`.
Choose [Raw storage](../docs/deployment/configuration.md#raw-storage), [Polaris](../docs/deployment/configuration.md#polaris-readers) or both independently of the monitoring preset.
Follow the [release and recovery checks](../docs/operator.md#pre-release-check) for the selected services.

| Target | Deployment method |
| --- | --- |
| OpenShift | [Helm with edge-terminated Routes](#with-helm) |
| Kubernetes | [Helm with TLS Ingresses](#with-helm) |
| Argo CD or OpenShift GitOps | [Separate Applications for Huron and each data service](argocd/README.md) |
| Podman or Docker Swarm | [Render a portable bundle and run it on the target](standalone/README.md) |
| Existing OpenShift Kustomize installation | [Base and overlays](#with-kustomize-deployopenshift) |

## Prepare an installation

1. Provision PostgreSQL 18 with `pg_trgm` and an OIDC provider.
   For an older cluster, follow the [database upgrade procedure](../docs/operator.md#upgrade-postgresql) first.
   For one web process you can start without Valkey.
   Use independent services for durable sessions and the disposable API cache when enabled.
   You can use existing services or the [optional upstream charts](argocd/README.md).
   Huron ships no database or cache images. Application upgrades never install or upgrade those services.
2. Build the API and web images. Push each to a registry that your machines can reach.
   Choose new immutable tags for changed images. The API image also runs migrations and indexing.

   ```sh
   docker build -f Containerfile -t registry.example.org/huron/api:1.0.0 .
   docker build --build-context docs=docs -f web/Containerfile -t registry.example.org/huron/web:1.0.0 web
   docker push registry.example.org/huron/api:1.0.0
   docker push registry.example.org/huron/web:1.0.0
   mkdir -p .local
   cp deploy/huron.example.yaml .local/site.yaml
   ```

3. Set the image repositories, tags, hostnames and OIDC values in your copy.
   Generate `config.instance_id` with `uuidgen` once. Keep it stable across upgrades.
   Set `config.datalake_name` to 1–80 characters. Avoid blank names, angle brackets and control characters.
   The name changes the web, its documentation header and the API title.
   The CLI command stays `datalake`. The client IDs, token audience and existing schema documents stay the same.
4. Register the [OIDC clients](../docs/operator.md#deploying-the-web).
   Set the web redirect URI to `<web.origin>/auth/callback` and the post-logout URI to `<web.origin>/login?status=signed-out`.
   Use a confidential web client and a public CLI client. Include `config.company_audience` in both clients' ID tokens.
   For tokens with multiple audiences, include the client ID in `aud` and set `azp` to that ID.
5. Choose your group claim and bootstrap group. Create the [secrets](#secrets-and-network-access) outside the site file.
   Back up the database before upgrading. The migration step runs `alembic upgrade head` against the existing database.
   For the first upgrade to [authorization revisions](../docs/operator.md#authorization-revisions), stop older API replicas before migration.
   Keep the existing administrator group for that rollout.

### Select the OIDC group claim

OIDC is the only sign-in method. The example takes groups directly from the verified ID token.
Edit these fields under `config`. The web uses the same issuer as the API.

```yaml
config:
  datalake_name: Oceans & Ice
  company_issuer: https://login.example.org/realms/company
  company_audience: huron-cli
  company_client_ids: [huron-web, huron-cli]
  authorization_revision: 1
  authorization_mode: oidc_groups
  groups_pointer: /realm_access/roles
  platform_admin_group: datalake-admins
```

| Claim in the ID token | `groups_pointer` |
| --- | --- |
| `{"groups":["science"]}` | `/groups` |
| `{"memberOf":["science"]}` | `/memberOf` |
| `{"realm_access":{"roles":["science"]}}` | `/realm_access/roles` |
| `{"https://example.org/groups":["science"]}` | `/https:~1~1example.org~1groups` |

Request any required scope in `web.oidc.scopes`. Configure the provider to include the claim for both clients.
The CLI requests `openid profile`. Make the claim available with those scopes for its client.
A missing or malformed claim rejects sign-in. An empty array grants no roles.
Remove `group_directory_url` in this mode. Existing installations default to directory mode.
See [assignment sources](../docs/operator.md#choose-one-assignment-source) for claim limits, expiry and direct assignments.

## The service configuration

The deployment tools write only the site file’s `config` section to `/etc/huron/huron.yaml`.
This file holds the API settings (the field names of `src/huron/applications/api/settings.py`)
plus `organizations`. `HURON_*` environment variables win over the file. The API refuses to start
when the file has an unknown key, so a typo such as `organisations:` fails the rollout and does not
quietly switch the declaration off. Keep the database URL in the Secret, never in the file.

Increase `config.authorization_revision` for changes to administrators, identity policy, authorization mode or declared organizations.
Include text and grant changes. Use a higher revision when restoring earlier settings.
The API rejects stale revisions and conflicting settings at the same revision.

With an `organizations` key (even `organizations: []`) the service is in **managed mode**.
For each new authorization revision, the API holds a database lock while it reconciles the list.

- It creates each missing organization.
- It updates a changed `display_name` or `description`.
- It sets the groups for each active organization-wide role to the declared list.

Directory mode supports all four organization-wide roles.
With OIDC groups, assign `catalog_admin` on individual catalogs. Internal mode uses account grants.
See [role assignments](../docs/deployment/configuration.md#oidc-and-role-assignments) before switching modes.

The API then refuses to create other organizations, to delete a declared one and to change any of
a declared one's organization-wide role groups (409). Grants on a single catalog stay with the API
and add to the inherited ones. An organization you remove from the list is logged as a
warning and stays usable through the API, CLI and web. You can delete it after you empty it.
Without the `organizations` key, platform admins create organizations with `datalake create org`.

Each entry has these fields:

| Field | Required | Meaning |
| --- | --- | --- |
| `name` | yes | The organization's name: lowercase letters, digits, `-` and `_`, starting with a letter or digit, at most 63 bytes, not `huron` or `metadata`. Names must be unique. |
| `display_name`, `description` | no | Shown in the CLI and the web. |
| `groups` | no | The LDAP groups of each organization-wide role, exactly: `org_admin`, `catalog_admin`, `contributor` and `reader`, each an optional list (default none); any other key fails startup. The three catalog roles hold in every catalog of the organization, existing and future. See [LDAP groups and roles](../docs/operator.md#ldap-groups-and-roles) for the recommended groups. |

During upgrade, the API accepts and ignores existing `root` and `export` fields.
See [Direct user grants](../docs/operator.md#direct-user-grants) to bootstrap an administrator without LDAP.

## Upgrade the API before the web

Use a two-stage upgrade for releases that predate `/api/v1/context`.
The new web also needs `/api/v1/search/suggestions` and `/api/v1/catalogs/{catalog}/explorer`.
An older API pod can return 404 to the new web during a simultaneous rollout.

1. Complete the database migration, then roll out the new API image.
   Keep the current web image, settings and probes. Older web images lack `/readyz`.
   For a single Helm release, first use the installed chart version and values with only the API image tag changed.
   Check that the migration hook uses the new API image. With Kustomize, apply the API resources before the web resources.
2. Wait for all API pods to update. For the example deployment, run `oc rollout status deployment/huron`.
   Check `/readyz` and make an authenticated request to `/api/v1/context` through the API Service.
3. Apply the new chart and values or the remaining Kustomize resources. Check web login, catalog navigation and suggestions.
   Restore the previous web version and probes first if you must roll back.
   Use an API version that enforces [authorization revisions](../docs/operator.md#authorization-revisions).

## With Helm

Use an existing namespace. Create the database and web secrets from private files before installation.
Change the names if your values use different [Secret references](#secrets-and-network-access).

```sh
kubectl -n huron create secret generic huron-db --from-file=HURON_DATABASE_URL=/secure/database-url
kubectl -n huron create secret generic huron-web-oidc --from-file=HURON_WEB_OIDC_CLIENT_SECRET=/secure/oidc-secret
```

Review [all chart values](helm/huron/values.yaml). Use only the commands for your target.
The commands below use the site file alone. To include a preset, add `-f deploy/presets/standard.yaml` before `-f .local/site.yaml`.
Select the appropriate file and prepare the [metrics credentials](../docs/deployment/presets.md#standard-deployment) first.
For internal certificates, create the [trusted CA ConfigMap](argocd/README.md#trust-and-rollout) before the migration Job.
When upgrading an older release, deploy a rebuilt API image that accepts `datalake_name` before you use this chart.
For OpenShift, set both Route hosts in the site file.

```sh
helm lint deploy/helm/huron -f .local/site.yaml
helm template huron deploy/helm/huron -f .local/site.yaml
helm upgrade --install huron deploy/helm/huron -n huron -f .local/site.yaml --wait --timeout 30m
```

For Kubernetes, copy [kubernetes.yaml](kubernetes.yaml) and edit the hosts, TLS Secret names and Ingress classes.
Use the overlay last, or merge its fields into the site file.
Supply the public certificates and keys through your ingress controller's TLS Secrets.

```sh
cp deploy/kubernetes.yaml .local/ingress.yaml
# Edit .local/ingress.yaml before continuing.
helm template huron deploy/helm/huron -f .local/site.yaml -f .local/ingress.yaml
helm upgrade --install huron deploy/helm/huron -n huron -f .local/site.yaml -f .local/ingress.yaml --wait --timeout 30m
```

The chart uses a pre-install and pre-upgrade migration Job. A failed migration blocks the release.
A change under `config` updates the pod checksum and rolls the API and worker.
The chart passes `config.datalake_name` to the web as `PUBLIC_DATALAKE_NAME`.
The web calls the release's API Service unless you set `web.apiUrl`.
Check both public `/readyz` URLs and sign in. Verify the name and group assignments on Account.
For GitOps, let [Argo CD](argocd/README.md) own the release instead of running Helm upgrades yourself.

## With kustomize (`deploy/openshift`)

1. Build and push the image from `Containerfile` to the registry named in `kustomization.yaml`.
2. Create the secret from `secret.example.yaml` (never commit the filled copy):
   `oc apply -f secret.yaml`.
3. Edit [`openshift/huron.yaml`](openshift/huron.yaml). Set the instance UUID and issuer URLs.
   Configure the optional directory and declare organizations, or omit `organizations` for unmanaged mode. The `configMapGenerator`
   in `kustomization.yaml` turns the file into the ConfigMap `huron-config-<hash>`. An edit changes
   the hash, so `oc apply -k` rolls the API pods.
4. Render the selected directory with `oc kustomize`. Apply the migration Job from that output first.
   Wait with `oc wait --for=condition=complete --timeout=30m job/huron-migrate`.
   Increase the timeout for a large backfill.
5. Apply the remaining resources after migration succeeds. Check `/readyz` through the Route.
   A single apply can start pods before the Job finishes.

Preview the manifests with `kubectl kustomize deploy/openshift`. For a new release, delete the
finished Job (`oc delete job huron-migrate`) before applying again so the migration runs for the
new image.

## Scaling the services

Run `make check-deployments` with Helm and kubectl available.
The check renders the examples, checks Argo CD references and exercises the Helm guards without contacting a cluster.
Use these commands to review the examples individually.

```sh
chart=deploy/helm/huron
helm template huron "$chart" -f "$chart/ci/example-values.yaml" -f "$chart/ci/scaled-values.yaml"
kubectl kustomize deploy/openshift
kubectl kustomize deploy/overlays/scaled
kubectl kustomize deploy/overlays/hybrid
```

The defaults retain PostgreSQL and lexical search. Enable `pg_trgm` before migration if the migration role cannot install extensions.
Allow a maintenance window to create the search projection and browse indexes.
Measure lock time, free disk and WAL on a disposable copy first.

| Deployment | Helm | Kustomize |
| --- | --- | --- |
| API only | Chart defaults plus service settings | `deploy/openshift` |
| Single web process | `ci/example-values.yaml` | Use Helm or add a web Deployment |
| Independent web and API scaling | Enable both autoscalers and Valkey sessions | `deploy/overlays/scaled` |
| Hybrid indexing | Layer `ci/scaled-values.yaml` over the example | `deploy/overlays/hybrid` |

Replace all example hostnames and image tags. Match the web Route host to `ORIGIN`.
Select an internal embedding endpoint and a versioned model before enabling hybrid search.
Install the PostgreSQL `vector` extension first. Start the worker with the same configuration as the API.
The example uses one worker. Increase `worker.replicaCount` only after checking inference capacity and PostgreSQL headroom.
For the Kustomize hybrid overlay, edit the `HURON_SEARCH` literal in its generator.
See the [search design](../docs/proposals/huron-platform/search.md) for discovery behavior.

### Secrets and network access

Create these Secrets outside the release. Use values without trailing newlines. The table uses the example names.

| Secret | Keys | Purpose |
| --- | --- | --- |
| `huron-db` in Helm or `huron` in Kustomize | `HURON_DATABASE_URL` | PostgreSQL |
| `huron-web-oidc` | `HURON_WEB_OIDC_CLIENT_SECRET` | Confidential web client |
| `huron-sessions` | `HURON_WEB_SESSION_URL`, `HURON_WEB_SESSION_KEY` | Shared web sessions and sign-in keys |
| `huron-cache` | `HURON_CACHE_URL` | Optional disposable API cache |
| `huron-api-metrics` | `HURON_METRICS_TOKEN` | Optional API scrapes. The worker inherits this Secret if you omit `worker.metricsSecret`. |
| `huron-web-metrics` | `HURON_WEB_METRICS_TOKEN` | Optional web scrapes |
| `huron-worker-metrics` | `HURON_METRICS_TOKEN` | Separate worker scrapes |
| `huron-otlp` | `OTEL_EXPORTER_OTLP_HEADERS` | Optional credentials for an HTTPS receiver |

The [monitoring guide](monitoring/README.md) covers the separate Collector, GreptimeDB storage and end-to-end checks.

For shared sessions, set `web.sessions.provider: valkey` and `web.sessions.existingSecret: huron-sessions`.
Generate 32 random bytes once and store the 64 hexadecimal digits as the session key.
Keep it identical across replicas and rollouts. Replacing it invalidates existing sign-ins.
The default timeout is 1,000 ms (`web.sessions.timeoutMs`). Use a dedicated durable Valkey service with `noeviction`.
Use database zero and a TLS URL such as `rediss://user:password@huron-sessions:6379`.
Deploy the disposable cache separately with its own ACL, memory limit and eviction policy.
Set `config.cache.provider: valkey` and `cacheSecret: huron-cache` in Helm.
For Kustomize, set `cache: {provider: valkey}` in `huron.yaml` and supply `huron-cache` to the scaled overlay.
The default `disabled` and optional `local` providers require no cache Secret.

Enable `networkPolicy.enabled` for the Helm ingress rules. Both overlays include ingress rules.
Adapt the ingress and monitoring namespace lists to the cluster before rollout.
Allow the web pods to contact the API. Only monitoring namespaces need worker port 9090.
Use the matching bearer token to scrape each pod at `/metrics`. Keep the worker off public Routes.
The API and web share their HTTP ports with metrics. Filter that path at the public ingress.
Egress inherits the cluster policy unless you supply `networkPolicy.egress` rules in Helm.
Include DNS, PostgreSQL, Valkey, identity, directory, telemetry, embedding and read-only storage endpoints as applicable.
Account for the separate migration Job in a namespace with default-deny egress.

### Replicas and connection budget

Run one Uvicorn process per API pod. Keep a single fenced directory owner per storage profile.
No API, web or indexing pod mounts NFS. Give readers separate credentials and a read-only mount.
Include the owner, readers and maintenance jobs when reserving database connections.

Enable the cluster resource metrics API before using the CPU autoscalers.
In Helm, use `autoscaling` for the API and `web.autoscaling` for the web.
Each accepts `enabled`, `minReplicas`, `maxReplicas` and `targetCPU` as a percentage of the requested CPU.
The default range is 2–6 pods with a 70% target. Both autoscalers default to off.
Adjust requests and limits under `resources`, `web.resources` and `worker.resources`.
Use the two `disruptionBudget` switches to control the API and web budgets.
Each permits one unavailable replica during eviction. A single replica cannot ensure availability.
Pods spread across hostnames by default. Set `topologyKey` for another topology.
Rolling updates allow one extra pod with no planned unavailability. Termination allows 45 seconds for shutdown.
The in-memory web uses a replacement rollout and loses sessions on restart.
For disposable tests, `config.store: memory` requires one API replica and at most one web replica.
Disable both autoscalers and the worker. The API uses `Recreate` to prevent two independent stores from serving traffic together.
Expect downtime and loss of all in-memory data and signing keys on restart.

In Helm, set `config.store` to `postgres` and configure the pool under `config`.
For OpenShift, set the same keys directly in `huron.yaml`.

- `pool_size` limits connections per API pod. The default is 10. The scaled examples use 8.
- `pool_min_size` sets how many connections each pod opens at startup. Use an integer from 1 through `pool_size`. The default is 1.
- `pool_acquire_timeout_seconds` limits each wait for a connection. Use a positive, finite number of seconds. The default is 8.

The API returns HTTP 503 if a request waits too long for a connection.
This timeout does not limit query duration.
For a fractional timeout in Helm, use `--set-json config.pool_acquire_timeout_seconds=0.25` for a quarter of a second.
Helm rejects `HURON_POOL_SIZE`, `HURON_POOL_MIN_SIZE` and `HURON_POOL_ACQUIRE_TIMEOUT_SECONDS` in API `extraEnv`, in any letter case.
The same rule applies to `HURON_STORE`, `HURON_CONFIG_FILE`, `WEB_CONCURRENCY` and `UVICORN_WORKERS`.

The Helm guard requires `database.maxConnections` for API autoscaling. Zero disables the check for fixed replicas.
Set it to the real limit. Set `database.reservedConnections` to include all other clients and administrative slots.
The default reserve of ten is only an example. Base the budget on the maximum pool size even when pods start with fewer connections.
Use the following conservative budget for one rollout at a time.

```text
API     = (2 × maximum API replicas + 1) × pool_size
workers = 2 × worker replicas + 1, or 0 when disabled
total   = API + workers + 1 migration + reservedConnections
```

This allows an entire previous deployment to drain and one surge pod per service.
For six API pods, eight connections each, one worker and ten reserved connections, the total is 118.
The scaled example sets 120. The Kustomize overlays need the same manual calculation before application.

The scaled examples request 500m CPU and 256 MiB per API pod, and 350m and 384 MiB per web pod.
One local web process reached 308 MiB resident memory during a short 500-user trial.
The scaled web limit is 768 MiB. Review the [local scaling report](../docs/proposals/scaling.md) before sizing a deployment.
Validate these estimates with your session store, page sizes, connection latency and workload.
Do not overlap releases. Recalculate with the larger old or new values on a downsize.
Monitor pool waits, database activity and pending connections before raising either limit.

### PgBouncer evaluation

Start with direct asyncpg pools. Consider PgBouncer when many replicas hold idle connections.
[Session pooling](https://www.pgbouncer.org/features.html) retains prepared statements and session state but keeps a backend for each connected client.
Do not use statement pooling. Huron uses multi-statement transactions, row locks and transaction-scoped advisory locks.
Discovery also sets transaction isolation and a local trigram threshold.

For a transaction-pooling trial, start with `config.statement_cache_size: 0` on the API.
The default is 100. The [asyncpg guidance](https://magicstack.github.io/asyncpg/current/faq.html) explains the prepared-statement failure mode.
Only test caching after you verify protocol tracking with [max_prepared_statements](https://www.pgbouncer.org/config.html#max_prepared_statements).
Keep migrations on a direct DSN via `migrate.existingSecret` using the same key as `database.key`.
Use direct connections for storage services unless you verify their specific pool behavior.
Repeat the race, search, rollback, reconnect and rollout tests against the selected pooler.
Budget frontend clients and database backends separately. These examples do not certify a PgBouncer deployment.

## Signing-key rotation

Huron signs its tokens with ES256 keys stored in the database. A platform admin rotates with
`POST /api/v1/admin/signing-keys/rotate`; the previous key keeps verifying tokens for
`HURON_KEY_OVERLAP_HOURS` (24 by default), so rotate at least that long before retiring a key you
suspect. Replicas reload the key ring within `HURON_KEY_CACHE_SECONDS` (60 by default).
