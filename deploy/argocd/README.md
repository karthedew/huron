# Deploy Huron with Argo CD

Use [huron.yaml](huron.yaml) alone if your site already runs PostgreSQL and any required Valkey services.
It points at [the application chart](../helm/huron) and [the site values](../huron.example.yaml) in the same Git revision.
An image or configuration change can sync Huron automatically. Each data service has its own version and requires a separate sync.

| Application | Deploys | Use when |
| --- | --- | --- |
| [huron](huron.yaml) | API, migration Job, optional web and worker | Always |
| [huron-postgres18](postgres.yaml) | [CloudNativePG cluster chart](https://github.com/cloudnative-pg/charts/tree/cluster-v0.9.0/charts/cluster) | You need a new database |
| [huron-sessions](sessions.yaml) | [Valkey chart](https://github.com/valkey-io/valkey-helm/tree/valkey-1.1.1/valkey) with persistent storage | You need shared web sessions |
| [huron-cache](cache.yaml) | A separate Valkey instance with eviction | You enable the disposable API cache |
| [huron-telemetry](../monitoring/argocd.yaml) | An independent OpenTelemetry Collector | You use the [Full reference deployment](../../docs/deployment/presets.md#full-deployment) |

## Prepare the cluster

1. Use an existing Argo CD or OpenShift GitOps installation. Sign in with the Argo CD CLI.
   Create the target namespace `huron`.
2. Set `metadata.namespace` to the controller namespace in each selected Application. Common names are `argocd` and `openshift-gitops`.
3. Select an Argo CD project with access to the required sources, namespace and resource kinds.
   Grant its controller permission to manage the target namespace.
4. In `huron.yaml`, set `repoURL`, `targetRevision` and `helm.valueFiles` for your repository.
   Commit the edited values with the chart. Keep [credentials](../README.md#secrets-and-network-access) outside Git.
   Optionally put `../../presets/standard.yaml` or another [preset](../../docs/deployment/presets.md) before your site values.
   Your [site settings](../../docs/deployment/configuration.md) take precedence over the preset.
   On Kubernetes, include [kubernetes.yaml](../kubernetes.yaml) last to select Ingress.
5. Prepare each required store and Secret before applying `huron.yaml`. Use the steps below for new stores.

On restricted OpenShift, the Valkey examples let the platform assign user and group IDs.
On Kubernetes without ID assignment, remove the `podSecurityContext` and `securityContext` overrides to retain the upstream non-root IDs.
If you rename the target namespace or release, update the Valkey network policies to match.

## Optional PostgreSQL

Use this Application only for a fresh installation. It creates an empty database.
Before you apply it, check for an existing Huron cluster, its persistent volume claims and the `huron-db` Secret.

```sh
argocd app list
kubectl -n huron get clusters.postgresql.cnpg.io,pvc
kubectl -n huron get secret huron-db --ignore-not-found
```

**Stop if Huron already has a database.** Keep the original `huron-postgres` Application, cluster, volumes, Secrets and connection settings.
Leave sync and pruning off for the database. Follow the [PostgreSQL upgrade procedure](../../docs/operator.md#upgrade-postgresql) on a copy first.

The example uses chart `cluster` 0.9.0 with CloudNativePG 1.31 on Kubernetes 1.35 and a default storage class.
Check the [operator support matrix](https://cloudnative-pg.io/docs/1.31/supported_releases/) for other combinations.
Upstream CloudNativePG does not test OpenShift. Use your site's supported PostgreSQL service on OpenShift.

The [chart](https://github.com/cloudnative-pg/charts/blob/cluster-v0.9.0/charts/cluster/templates/_helpers.tpl) uses `cluster.imageName` to select the PostgreSQL 18.7 image by digest.
For patch updates, review the [Standard Trixie catalog](https://github.com/cloudnative-pg/artifacts/blob/main/image-catalogs/catalog-standard-trixie.yaml) and select the entry for major 18.
Keep the full tag and digest. CloudNativePG [deprecated bare version tags](https://github.com/cloudnative-pg/postgres-containers#deprecated-rolling-tags).
The cluster uses three instances with 20 GiB each and initializes `pg_trgm`.
It rejects [unencrypted TCP connections](https://www.postgresql.org/docs/18/auth-pg-hba-conf.html) from the Huron role to its database.
Configure backups and test recovery before you store production data.

1. Create Secret `huron-postgres18-owner` in `huron` with type `kubernetes.io/basic-auth`.
   Set `username` to `huron` and `password` to a random value.
2. Apply the Application. Wait for the database and check the primary.

   ```sh
   kubectl apply -f deploy/argocd/postgres.yaml
   argocd app sync huron-postgres18
   cluster=cluster.postgresql.cnpg.io/huron-postgres18
   kubectl -n huron wait --for=condition=Ready --timeout=20m "$cluster"
   primary=$(kubectl -n huron get "$cluster" -o jsonpath='{.status.currentPrimary}')
   kubectl -n huron exec "$primary" -c postgres -- psql -X -d huron -At \
     -c 'SHOW server_version_num' -c "SELECT extversion FROM pg_extension WHERE extname='pg_trgm'"
   ```

3. Stop if the first result falls outside 180000–189999 or the second result lacks a version.
4. Create Secret `huron-db` with `HURON_DATABASE_URL` set to `postgresql://huron:PASSWORD@huron-postgres18-rw:5432/huron`.
   Replace `PASSWORD` with the same password, percent-encoded.

## Optional Valkey

Choose either or both instances. Each has one primary and no automatic failover.
The session store uses append-only persistence and `noeviction`. The cache discards old entries under memory pressure.
Use a distinct random password without a trailing newline for each instance.
Keep the web session key separate from both passwords.

| Store | Password Secret, key `default` | TLS Secret | Huron Secret | URL key and value |
| --- | --- | --- | --- | --- |
| Web | `huron-sessions-auth` | `huron-sessions-tls` | `huron-sessions` | `HURON_WEB_SESSION_URL=rediss://default:PASSWORD@huron-sessions:6379` |
| API | `huron-cache-auth` | `huron-cache-tls` | `huron-cache` | `HURON_CACHE_URL=rediss://default:PASSWORD@huron-cache:6379` |

1. Create the Secrets in `huron`. Replace each `PASSWORD` in its URL with the corresponding percent-encoded password.
   Include `server.crt`, `server.key` and `ca.crt` in each TLS Secret.
   The certificate must cover the hostname in the URL. Huron clients authenticate with a password over TLS.
   Leave `tls.requireClientCertificate` off because the Huron clients cannot present a client certificate.
   The [chart probes](https://github.com/valkey-io/valkey-helm/blob/valkey-1.1.1/valkey/templates/_helpers.tpl) use TLS and the default user's `PING` permission.
2. For sessions, save the output of `openssl rand -hex 32` as `HURON_WEB_SESSION_KEY` in `huron-sessions`.
   Set `web.sessions.provider: valkey` and `web.sessions.existingSecret: huron-sessions` in the Huron values.
3. For caching, set `config.cache.provider: valkey` and `cacheSecret: huron-cache`.
4. Run only the pair of commands for each selected service.

   ```sh
   kubectl apply -f deploy/argocd/sessions.yaml
   argocd app sync huron-sessions

   kubectl apply -f deploy/argocd/cache.yaml
   argocd app sync huron-cache
   ```

Check readiness before deploying Huron. Test [session continuity and logout](../../web/README.md#shared-sessions) after each change.
Never restore a snapshot that could revive a revoked session.

## Optional Collector

Prepare the [monitoring prerequisites](../monitoring/README.md) and configure the [Collector Application](../monitoring/argocd.yaml).
Set its source repository, reviewed revision, controller namespace, project and destination.
The [directory source](https://argo-cd.readthedocs.io/en/stable/user-guide/directory/) points only at `deploy/monitoring/collector`.
Keep the Operator, GreptimeDB and Grafana under separate ownership.

```sh
kubectl apply -f deploy/monitoring/argocd.yaml
argocd app sync huron-telemetry
kubectl -n huron get service huron-telemetry-collector
```

Check the Collector before you enable export from Huron. Future application syncs leave the Collector alone.

## Trust and rollout

For private certificate authorities, prepare one PEM bundle with all required public and internal root certificates.
For CloudNativePG, include only `ca.crt` from the Secret named by the cluster's `status.certificates.serverCASecret`.
Keep private keys out of the bundle. Create the ConfigMap in the target namespace before the migration Job.

```sh
kubectl -n huron create configmap huron-trust-v1 --from-file=ca-bundle.crt
```

Select it in your Huron values. The chart mounts only the selected key, read-only.

```yaml
trustBundle:
  existingConfigMap: huron-trust-v1
  key: ca-bundle.crt
  postgres: true
```

The web uses [`NODE_EXTRA_CA_CERTS`](https://nodejs.org/api/cli.html#node_extra_ca_certsfile).
The API uses [`SSL_CERT_FILE`](https://www.python-httpx.org/environment_variables/#ssl_cert_file) for OIDC and the cache.
The indexing worker ignores this variable for HTTP requests. Its HTTPS embedding endpoint needs a certificate the image already trusts.

`postgres: true` sets `PGSSLROOTCERT` and `PGSSLMODE=verify-full` for the API, worker and migration Job.
Use database URLs without TLS query parameters. Check that each database certificate covers the hostname in its URL.
Leave `postgres` false to preserve the current PostgreSQL settings.
For rotation, create a new ConfigMap and change `existingConfigMap` to roll the pods.

Apply Huron last.

```sh
kubectl apply -f deploy/argocd/huron.yaml
argocd app wait huron --sync --health --timeout 1800
kubectl -n huron get pods,services
```

Check both public `/readyz` endpoints and test sign-in.
Before the first sync with [authorization revisions](../../docs/operator.md#authorization-revisions), stop all older API replicas.
Keep the existing administrator group for that sync. To restore previous authorization settings, commit them with a higher `config.authorization_revision`.

Argo CD [maps the migration hook to PreSync](https://argo-cd.readthedocs.io/en/stable/user-guide/helm/#helm-hooks).
Each full sync runs `alembic upgrade head` against the existing database, including a web-only update.
Use full syncs so the Job runs before the new pods start. Review migration failures before retrying.
Keep Helm upgrades and Argo CD syncs from competing for the same release.

The examples disable automatic pruning. They also [protect the database cluster and session volume claim](https://argo-cd.readthedocs.io/en/stable/user-guide/sync-options/) during Argo CD removal.
Review stale resources manually. Deleting the namespace can still destroy data.
