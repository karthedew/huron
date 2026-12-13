# Deploying Huron

Two supported ways to deploy the same thing: the Helm chart [`helm/huron`](helm/huron) and the
kustomize base [`openshift`](openshift). Each one gives you the API Deployment, its Service, an
edge-terminated Route (or, with Helm, an Ingress), the migration Job and the service configuration
`huron.yaml` in a ConfigMap, mounted at `/etc/huron/huron.yaml` and named by `HURON_CONFIG_FILE`.
The Helm chart and Kustomize overlays can also deploy the web and indexing workers.
The service needs PostgreSQL and the company OIDC provider.
Configure a group directory only if you use LDAP groups.

## The service configuration

`huron.yaml` holds the API's settings (the field names of `src/huron/applications/api/settings.py`)
plus `organizations`. `HURON_*` environment variables win over the file. The API refuses to start
when the file has an unknown key, so a typo such as `organisations:` fails the rollout and does not
quietly switch the declaration off. Keep the database URL in the Secret, never in the file.

With an `organizations` key (even `organizations: []`) the service is in **managed mode**. At each
start it reconciles the database to the list, under a database lock so replicas starting together
agree:

- it creates each missing organization;
- it updates a changed `display_name` or `description`;
- it sets the groups of each organization-wide role to exactly its `groups`: `org_admin`, and the
  `catalog_admin`, `contributor` and `reader` groups that every catalog of the organization
  inherits.

The API then refuses to create other organizations, to delete a declared one and to change any of
a declared one's organization-wide role groups (409). Grants on a single catalog stay with the API
and add to the inherited ones. An organization you remove from the list is logged as a
warning and stays usable through the API, CLI and web. You can delete it after you empty it.
Without the `organizations` key, platform admins create organizations with `huron create org`.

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
   If you must roll back, restore the previous web version and probes before reverting the API.

## With Helm

1. Build and push the API image from `Containerfile` (and, for the web, `web/Containerfile`, with
   the repository's `docs/` as the build context `docs`:
   `docker build --build-context docs=docs -f web/Containerfile web`).
2. Create the database secret, which the chart only references:
   `oc create secret generic huron-db --from-literal=HURON_DATABASE_URL=postgresql://huron:…@postgres.example.org:5432/huron`.
3. Write a values file. [`helm/huron/ci/example-values.yaml`](helm/huron/ci/example-values.yaml)
   is a complete example and [`helm/huron/values.yaml`](helm/huron/values.yaml) documents every
   value. `config` is rendered verbatim as `huron.yaml`. `config.instance_id` is required: it is the
   UUID of the service instance (generate one with `uuidgen`). `values.schema.json` rejects
   unknown `config` keys, `config.database_url` and invalid organization names. It
   cannot check that names are unique; the API checks that at startup.
4. Check and install:

   ```sh
   helm lint deploy/helm/huron -f my-values.yaml
   helm template huron deploy/helm/huron -f my-values.yaml   # review what will be applied
   helm upgrade --install huron deploy/helm/huron -n huron -f my-values.yaml
   ```

   The migration Job is a `pre-install,pre-upgrade` hook, so the schema is migrated before the
   release's pods start, on every install and upgrade. It needs only the database secret. A changed
   `config` changes the `checksum/config` annotation of the API pods, so `helm upgrade` rolls them
   and the new pods reconcile the organizations.
5. Check `/readyz` through the Route (`route.enabled`, on by default) or the Ingress
   (`ingress.enabled`). The release notes print the commands.

The web is off by default. Set `web.enabled: true`, `web.origin`, `web.oidc.issuer` and
`web.oidc.existingSecret` (a secret with the confidential client's `HURON_WEB_OIDC_CLIENT_SECRET`).
It talks to the release's API Service unless `web.apiUrl` says otherwise.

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

Run `uv run --offline --no-sync python scripts/check_deployments.py` with Helm and kubectl available.
The check renders seven examples and exercises the Helm guards without contacting a cluster.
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

Create these Secrets outside the release. The table uses the example names.

| Secret | Keys | Purpose |
| --- | --- | --- |
| `huron-db` in Helm or `huron` in Kustomize | `HURON_DATABASE_URL` | PostgreSQL |
| `huron-web-oidc` | `HURON_WEB_OIDC_CLIENT_SECRET` | Confidential web client |
| `huron-sessions` | `HURON_WEB_SESSION_URL`, `HURON_WEB_SESSION_KEY` | Shared web sessions and sign-in keys |
| `huron-cache` | `HURON_CACHE_URL` | Optional disposable API cache |
| `huron-api-metrics` | `HURON_METRICS_TOKEN` | Optional API and worker scrapes |
| `huron-web-metrics` | `HURON_WEB_METRICS_TOKEN` | Optional web scrapes |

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
