# Deployment presets

Start with **Minimal** if you have PostgreSQL and a company sign-in service.
Choose **Standard** to use monitoring services your organization already runs.
Choose **Full** for the reference design with a dedicated OpenTelemetry Collector, GreptimeDB and Grafana.

All three use the same Huron images, catalog and audit history.
You can change the preset without copying catalog data or changing identity providers.
The [site YAML reference](configuration.md) describes each setting, its default and the credentials it needs.

## Compare the presets

The table describes the [example site](../../deploy/huron.example.yaml) with each preset.
"Separate" means the site operator provisions the component outside the Huron release.
The CLI runs on user workstations. The Web and API run as services.

| Component | Minimal | Standard | Full |
| --- | --- | --- | --- |
| Huron API | Required | Required | Required |
| PostgreSQL 18 | Separate | Separate | Separate |
| Existing OIDC provider | Required | Required | Required |
| Huron Web | Optional, on in example | On | On |
| Datalake CLI | Yes | Yes | Yes |
| Structured API logs | JSON to stdout | JSON to stdout | JSON to stdout and OTLP |
| Catalog and administrative audit history | Always on | Always on | Always on |
| Health and readiness checks | On | On | On |
| Prometheus metrics endpoints | Off by default | On | On |
| OpenTelemetry log and trace export | Off | Optional | On |
| OpenTelemetry Operator | — | — | Separate, on cluster |
| OpenTelemetry Collector | — | Existing receiver if needed | Separate |
| GreptimeDB | — | — | Separate |
| Grafana and alerts | — | Existing tools | Separate |
| Valkey sessions or API cache | Optional | Optional | Optional |
| Embedding service and worker | Optional | Optional | Optional |

A preset supplies defaults for monitoring. It does not choose the number of replicas or install infrastructure.
Each site can override individual settings. For example, a research group can enable traces and keep its logs on site.

### What stays the same

- Every preset uses one application distribution. Enable features in YAML without rebuilding images.
- PostgreSQL stores the catalog and its mandatory audit history. Deleting monitoring data leaves audit records intact.
- External monitoring is optional. API and web readiness do not depend on a Collector, dashboard or telemetry database.
- Huron exposes Prometheus metrics and uses OpenTelemetry Protocol (OTLP) for export. You can choose a compatible backend.
- Each infrastructure service has its own release. Updating the web or API leaves those services in place.

Use `config.log_format` and `config.log_level` for application logs, `metricsSecret` for API metrics and `telemetry` for export.
The chart has no `observability` section. The [reference](configuration.md#logs-metrics-and-traces) lists the web and worker settings.

## Minimal deployment

A site with a database and an identity provider needs just two long-running Huron containers for browser access.
For a CLI-only site, set `web.enabled: false`. Omit the web image, web route and web client Secret.
Register only the clients you use. The migration task runs once per release.

<figure class="architecture-components">
  <img src="../../web/docs-site/public/diagrams/preset-minimal.svg" width="448" height="344" alt="The browser uses the web server. The CLI calls the API directly. The API gets public keys from the company identity provider and stores records in PostgreSQL." />
  <figcaption>Both clients use the same API, grants and audit history.</figcaption>
</figure>

The browser and CLI also contact the identity provider during sign-in.
The API verifies the ID token and reads the configured group claim.
The browser sends catalog requests through the web server.

- One web process keeps sessions in memory. A restart signs users out.
- PostgreSQL handles lexical search. The site needs no embedding model, worker or vector extension.
- The API cache stays off. No Valkey server or monitoring service is necessary.
- JSON logs go to standard output. Retain them with your container platform if required.

Use [minimal.yaml](../../deploy/presets/minimal.yaml) or start directly with [huron.example.yaml](../../deploy/huron.example.yaml).
The example already selects JSON logging. The chart alone uses console logging.
For a single site file, these are the monitoring settings for Minimal.

```yaml
config:
  log_format: json
  log_level: INFO
metricsSecret: ""
web:
  metricsSecret: ""
worker:
  metricsSecret: ""
telemetry:
  traces: false
  logs: false
  endpoint: ""
```

## Standard deployment

Use [standard.yaml](../../deploy/presets/standard.yaml) when a platform team already collects logs and metrics.
Keep your existing storage, dashboards and alert rules.
You can use Splunk or Elastic to read container logs and Prometheus to collect metrics.
You can omit the Collector and GreptimeDB.

<figure class="architecture-components">
  <img src="../../web/docs-site/public/diagrams/preset-standard.svg" width="448" height="316" alt="The log forwarder receives API logs. Prometheus requests private metrics from each replica. The API can also export logs or traces to an OTLP receiver." />
  <figcaption>Prometheus starts each metrics request. The API starts each OTLP export.</figcaption>
</figure>

1. Create a separate random bearer token for each process you monitor.
2. Give the scraper the corresponding credentials through its secret store.
3. Restrict `/metrics` to the internal network. Block this path on public routes and proxies.
4. Scrape each replica separately. Use the API port `8080`, web port `3000` and optional worker port `9090`.
5. Choose one path per log destination. Sending stdout and OTLP to the same index can duplicate events.

| Process | Site field | Example Secret | Key |
| --- | --- | --- | --- |
| API | `metricsSecret` | `huron-api-metrics` | `HURON_METRICS_TOKEN` |
| Web | `web.metricsSecret` | `huron-web-metrics` | `HURON_WEB_METRICS_TOKEN` |
| Worker | `worker.metricsSecret` | `huron-worker-metrics` | `HURON_METRICS_TOKEN` |

Create the Secrets before the rollout. The following example uses private files without trailing newlines.
Skip the worker command if you omit its scrape job and the worker.

```sh
kubectl -n huron create secret generic huron-api-metrics --from-file=HURON_METRICS_TOKEN=/secure/api-token
kubectl -n huron create secret generic huron-web-metrics --from-file=HURON_WEB_METRICS_TOKEN=/secure/web-token
kubectl -n huron create secret generic huron-worker-metrics --from-file=HURON_METRICS_TOKEN=/secure/worker-token
```

To export traces to an existing receiver, merge this example into your site file.
The API sends OTLP over HTTP with JSON. Supply the receiver origin without a signal path.
The API appends `/v1/traces` or `/v1/logs`. The receiver must accept this protocol.

```yaml
telemetry:
  traces: true
  logs: false
  endpoint: https://collector.example.org:4318
  sampleRatio: 0.1
  # headersSecret: huron-otlp
```

The example samples about 10% of new root traces. An incoming parent can supply the sampling decision.
Use HTTPS for authentication headers. Keep the headers in Secret key `OTEL_EXPORTER_OTLP_HEADERS`.
For metrics alone, leave `traces` and `logs` off.

## Full deployment

Use [full.yaml](../../deploy/presets/full.yaml) for centralized traces, metrics and logs.
The reference installation uses Kubernetes or OpenShift. Platform administrators own the monitoring services separately.
The application sends standard telemetry to the Collector. Only the Collector needs write access to GreptimeDB.

<figure class="architecture-components">
  <img src="../../web/docs-site/public/diagrams/preset-full.svg" width="448" height="490" alt="The OpenTelemetry Operator manages the Collector. The Collector receives API logs and traces, scrapes metrics and writes to GreptimeDB. Grafana reads GreptimeDB. The API writes catalog and audit records to PostgreSQL." />
  <figcaption>Grafana queries the telemetry database. The catalog keeps its own audit history in PostgreSQL.</figcaption>
</figure>

This is the application side of the Full preset. The example uses a trusted internal network in the `huron` namespace.
For another namespace, review the endpoint, selectors, service accounts and network policies.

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
  traces: true
  logs: true
  endpoint: http://huron-telemetry-collector:4318
  sampleRatio: 1
networkPolicy:
  monitoringNamespaces: [huron, openshift-monitoring, openshift-user-workload-monitoring]
```

### Prepare monitoring separately

1. Install the [OpenTelemetry Operator](https://opentelemetry.io/docs/platforms/kubernetes/operator/) through the platform team.
   Check support for `opentelemetry.io/v1beta1`. Confirm that the Operator watches the target namespace.
2. Provision [GreptimeDB with OTLP ingestion](https://docs.greptime.com/user-guide/ingest-data/for-observability/opentelemetry/).
   Choose retention, storage and backups. Give the Collector a write account and Grafana a separate read account.
3. Prepare the three metrics Secrets above and `huron-greptime` in the Collector namespace.
   Store `host`, `database`, `username` and `password` as separate keys. Use a hostname with an optional port, without scheme or path.
   The Collector needs its own trusted certificates. Huron's `trustBundle` applies only to Huron workloads.
4. Review [collector.yaml](../../deploy/monitoring/collector/collector.yaml).
   The example uses one Collector with a persistent queue. Check that the storage class and volume permissions work on your cluster.
   On restricted OpenShift, check the allowed group range before using the example `fsGroup`.
5. Remove the worker credential projection and its scrape job together if you omit the worker token.
   Apply the same rule to the web. The unmodified Collector needs all three Secrets even if a process is absent.
6. Deploy the Collector through [its own Argo CD Application](../../deploy/monitoring/argocd.yaml) or apply its manifest directly.
   Use a single owner. Verify the Service name and port before you enable export.
7. Configure [Grafana data sources](https://docs.greptime.com/user-guide/integrations/grafana/).
   Import the [service](../../deploy/monitoring/huron-service.json) and [search](../../deploy/monitoring/huron-search.json) dashboards.
   Select a Prometheus-compatible source. Check metric names and labels against the data it returns.
   The CPU and memory panels also need kubelet metrics.
8. Define alerts and a [notification contact point](https://grafana.com/docs/grafana/latest/alerting/configure-notifications/manage-contact-points/).
   Test the destination. The dashboards alone send no notifications.

For example, use the following commands for a direct deployment after you review the manifest.

```sh
kubectl -n huron apply -f deploy/monitoring/collector/collector.yaml
kubectl -n huron get opentelemetrycollector huron-telemetry
kubectl -n huron get service huron-telemetry-collector
```

The [monitoring guide](../../deploy/monitoring/README.md) explains scrape credentials and dashboard queries.
The Operator, database and Grafana have their own installation and upgrade procedures.
The Huron release never installs them.

## Prepare your site file

Run the examples from the repository root.
Keep one YAML file per installation. The release needs access to your image registry.
The file contains public settings and references to credentials.

```sh
mkdir -p .local
cp deploy/huron.example.yaml .local/site.yaml
uuidgen
```

1. Set `config.instance_id` to the new UUID once. Keep it for each subsequent deployment.
2. Set the API and web image repositories and tags. Use immutable tags for builds from the same release.
3. Set `config.datalake_name`, `config.issuer`, `web.origin` and the corresponding public hosts.
   The default display name is `Datalake`. Use HTTPS at the public endpoints.
4. Register the [OIDC clients](../operator.md#prerequisites). Set the issuer, audience and allowed client IDs.
   Set `config.groups_pointer` to the claim in the verified ID token, such as `/groups` or `/realm_access/roles`.
   Verify that an administrator belongs to `config.platform_admin_group`.
   Start a new site with `config.authorization_revision: 1`.
   For upgrades and rollbacks, follow the [authorization revision procedure](../operator.md#authorization-revisions).
5. Provision PostgreSQL 18. Enable `pg_trgm` if the migration role cannot create it.
   For an older cluster, follow the [database upgrade procedure](../operator.md#upgrade-postgresql) first.
   Create the database and web [Secrets](configuration.md#secret-keys). Back up existing data before an upgrade.
6. Prepare the monitoring services and credentials for your preset. Leave unrelated features at their existing values.

Merge settings into the existing YAML sections. Avoid duplicate keys.
For a single file without a preset argument, copy the desired values into the site file.
The [YAML reference](configuration.md) lists all fields and defaults.

### A complete site file

This compact example runs the API and web on OpenShift using existing PostgreSQL and OIDC services.
Save it as `.local/site.yaml` if you do not have the commented example.
Replace the example UUID, image locations, hostnames, client settings and admin group.
Create `huron-db` and `huron-web-oidc` outside the release.

```yaml
image:
  repository: registry.example.org/huron/api
  tag: "1.0.0"
replicaCount: 1
database:
  existingSecret: huron-db
  key: HURON_DATABASE_URL
config:
  datalake_name: Datalake
  instance_id: 0192b6a0-0000-7000-8000-000000000001
  issuer: https://api.huron.example.org
  company_issuer: https://login.example.org/realms/company
  company_audience: huron-cli
  company_client_ids: [huron-web, huron-cli]
  authorization_revision: 1
  authorization_mode: oidc_groups
  groups_pointer: /groups
  platform_admin_group: datalake-admins
  log_format: json
  log_level: INFO
route:
  host: api.huron.example.org
web:
  enabled: true
  image:
    repository: registry.example.org/huron/web
    tag: "1.0.0"
  origin: https://huron.example.org
  oidc:
    clientId: huron-web
    existingSecret: huron-web-oidc
  route:
    host: huron.example.org
```

The chart supplies the remaining defaults, including PostgreSQL, lexical search, in-memory web sessions and migrations.
On Kubernetes, include the Ingress settings below. On standalone hosts, use a TLS proxy.

## Deploy the same preset on each target

Select one preset. [Helm applies later files last](https://helm.sh/docs/helm/helm_upgrade/).
The order is chart defaults, preset, site values, then optional platform overrides.
Keep all site-specific changes in your copy. Replace `standard` with `minimal` or `full` as needed.

### OpenShift and Kubernetes

Use [the installation guide](../../deploy/README.md#with-helm) to prepare the namespace, Secrets and public routes.
The example targets OpenShift.

```sh
preset=deploy/presets/standard.yaml
helm lint deploy/helm/huron -f "$preset" -f .local/site.yaml
helm template huron deploy/helm/huron -n huron -f "$preset" -f .local/site.yaml
helm upgrade --install huron deploy/helm/huron -n huron -f "$preset" -f .local/site.yaml --wait --timeout 30m
```

For Kubernetes, copy [kubernetes.yaml](../../deploy/kubernetes.yaml) to `.local/ingress.yaml`.
Edit the hosts, ingress class and TLS Secret names.
Append `-f .local/ingress.yaml` to all three commands or merge those fields into your site file.

### Argo CD and OpenShift GitOps

Commit your site values to the chart repository without credentials.
Set the repository, revision, project and namespaces in [huron.yaml](../../deploy/argocd/huron.yaml).
Use this order under `spec.source.helm`, with paths relative to the chart.

```yaml
valueFiles:
  - ../../presets/standard.yaml
  - ../../sites/production.yaml
  # - ../../kubernetes.yaml
```

This example expects `deploy/sites/production.yaml`.
Keep PostgreSQL, each Valkey instance and the Collector under [separate Applications](../../deploy/argocd/README.md).
Sync only the services you need. Each full Huron sync runs its migration hook.

### Podman and Docker Swarm

Render one bundle on a workstation with the repository, Python, PyYAML and Helm.
Choose one of these commands. The target needs no Kubernetes cluster.

```sh
uv run python deploy/standalone/render.py podman .local/site.yaml .local/podman --preset standard
uv run python deploy/standalone/render.py swarm .local/site.yaml .local/swarm --preset standard
```

The renderer prints the external secret names. Copy the bundle to the target.
Follow [the standalone procedure](../../deploy/standalone/README.md) to create the secrets and run `sh apply.sh`.
For Full, point `telemetry.endpoint` at a reachable receiver before rendering.
Use a scraper that can discover your containers. The Kubernetes Operator and pod discovery example apply only to a cluster.

## Verify a rollout

1. Check the API and web endpoints. Omit the web check for a CLI-only site.

   ```sh
   curl -fsS https://api.huron.example.org/healthz
   curl -fsS https://api.huron.example.org/readyz
   curl -fsS https://huron.example.org/readyz
   ```

2. Check the instance UUID against the site file. Sign in from both clients you enabled.
   Confirm the display name and the expected groups. Check a second account without administrative access.

   ```sh
   datalake config set api_url https://api.huron.example.org
   datalake config set issuer https://login.example.org/realms/company
   datalake login
   datalake get capabilities
   ```

3. Make a reversible change in a test catalog. Verify the audit entry for that action.
4. With Standard or Full, confirm that each enabled target returns metrics to its authorized scraper.
   Check that public requests cannot read `/metrics`.
5. With Full, issue a catalog request. Find the API event and matching trace in the backend.
   Check that a dashboard reflects the request. Test a notification and its recovery.

## Change the preset or recover from a failure

Start with the existing site file and image tags. Create any new Secrets and monitoring services first.
Change the preset, review the rendered resources and deploy the application.
Keep the database URL, UUID, issuer, grants and session settings unchanged.
A monitoring change requires no catalog migration. The normal migration hook still checks the schema.

To remove monitoring, disable export and scrapes in the site file or return to Minimal.
Check for site overrides that still enable a signal.
Verify the new pods before retiring the Collector, credentials or storage.
Keep PostgreSQL backups and audit retention independent of telemetry retention.

| Symptom | Check | Action |
| --- | --- | --- |
| Helm rejects export settings | Endpoint, scheme, log format | Supply a valid HTTP origin. Use JSON for log export and HTTPS for headers. |
| Pod cannot start | Referenced Secret, key or ConfigMap | Create the missing resource or remove the reference. Repeat the rollout. |
| API rejects an authorization revision | Site file and environment overrides | Restore the current configuration or approve a [higher revision](../operator.md#authorization-revisions). |
| Sign-in fails after OIDC exchange | Token audience, authorized client and group claim | Check the ID token mapping for each client. Use an array of group names. |
| API ready, no telemetry | Receiver access, TLS trust, Collector queue and storage | Check `huron_telemetry_dropped_total` and the Collector logs. |
| Collector waits for a volume or credential | Storage class, group permissions and projections | Review the queue claim and all three scrape jobs. |
| Scraper receives no samples | Network access, pod selectors, token and port | Check each replica and its own bearer token. |
| Web restart signs users out | In-memory sessions | Use a dedicated durable Valkey instance before scaling the web. |

An unreachable receiver or telemetry database does not gate API readiness.
The API queues records in memory and can drop them during an outage.
The Collector can retry records it already accepted. A finite queue cannot guarantee delivery.
Invalid configuration and missing required credentials can still block a rollout.

In a test environment, make the receiver unreachable. Restart the API and repeat the readiness and catalog checks.
Confirm that the test change still appears in audit history. Restore connectivity and verify that new records arrive.
Alert on sustained export loss, missing scrape targets, elevated API errors and an unavailable Collector.
Choose thresholds and notification owners for your service.
