# Measure Huron

Choose a [deployment preset](../../docs/deployment/presets.md) for each installation. The same API and web images support all three.
The Huron chart has no monitoring dependencies. It never installs an Operator, Collector, database or dashboard.

| Site | What to configure | What the site runs |
| --- | --- | --- |
| Minimal | Use [Minimal](../presets/minimal.yaml) or the [example site](../huron.example.yaml). | API, PostgreSQL, OIDC and optional web. Read local logs and check health. |
| Standard | Use [Standard](../presets/standard.yaml) for JSON logs and metrics. Enable trace export separately. | Your log service, Prometheus scraper or OTLP/HTTP receiver. |
| Full | Apply [Full](../presets/full.yaml) before your site values. | A separate [Operator-managed Collector](collector/collector.yaml), GreptimeDB and optional Grafana. |

PostgreSQL keeps catalog data and audit history in every configuration.
The API checks its database and signing keys at `/readyz`. The web checks its session store.
An unavailable Collector or GreptimeDB does not affect these checks.
A site can enable or disable monitoring without a catalog migration.

## Choose signals

| Signal | Source | Destination in the example |
| --- | --- | --- |
| Logs | Safe API events and request summaries | Collector over HTTP, then `huron_logs` |
| Traces | API requests and PostgreSQL transactions | Collector over HTTP, then `huron_traces_v2` |
| Metrics | API, web and optional indexer | Collector scrapes each pod, then writes Prometheus-compatible metrics |

The web forwards a valid W3C `traceparent` to the API. The example exports spans from the API process.
It does not collect browser activity, web or worker stdout, raw database logs, node logs or cluster metrics.
Use separate platform receivers for those sources. Review their fields and access controls first.

### Local logs

The chart defaults to console logs at `INFO`. All three presets select JSON. Console logs can contain subjects, organization names and error details.
For one JSON object per event, set `config.log_format: json`. This works without a Collector.
Set `config.log_level` to `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`.
At `INFO`, JSON mode replaces Uvicorn access lines with `api.request_completed` events.
These events omit probes and scrapes. Check the [operator guide](../../docs/operator.md#logging) for examples.

The JSON formatter and OTLP exporter share an allowlist.
They keep the event name, UTC time, severity, available trace and span IDs, and these event fields.

| Event | Additional fields |
| --- | --- |
| `api.request_completed` | Fixed operation name, status code and duration in milliseconds |
| `api.unexpected_error` | Request ID from the error response |
| Bootstrap and token exchange | None |
| Unrecognized event | The name becomes `api.redacted` |

Neither path includes account names, raw paths, SQL, headers, payloads, exception text or query strings.
Uvicorn can still write tracebacks to stderr. Restrict access to container logs.
Avoid forwarding the same events twice through stdout collection and OTLP.

### Existing Collector

Merge the following example into your site values. Keep your existing `config` fields.
Use the base origin of a receiver that accepts [OTLP/HTTP JSON](https://opentelemetry.io/docs/specs/otlp/#otlphttp).

```yaml
config:
  log_format: json
  log_level: INFO
telemetry:
  endpoint: https://collector.example.org:4318
  traces: true
  sampleRatio: 0.1
  logs: true
  headersSecret: huron-otlp
```

- Set either switch to `false` to omit that signal. Both default to `false`. Log export requires JSON mode.
- The API adds `/v1/logs` and `/v1/traces`. Omit paths, user information, queries, fragments and the final slash.
  Use a DNS name or IPv4 address. The API does not follow redirects or use proxy variables.
- Omit `headersSecret` if the receiver needs no credentials. Otherwise use HTTPS.
  Provide the Secret key `OTEL_EXPORTER_OTLP_HEADERS` as comma-separated `name=value` pairs.
  Percent-encode the values, for example `Authorization=Bearer%20TOKEN`. Keep the contents outside Git.
  Use the [trusted CA bundle](../argocd/README.md#trust-and-rollout) for a private CA on Kubernetes.
- The root sampling ratio ranges from 0 to 1. The default is 1. A child follows its parent's sampled flag.
  Remove untrusted trace headers at the public ingress if callers must not control sampling.
  Sampling affects spans only. To stop all trace export, disable `traces`.
- The service name stays `huron-api` when you rename `config.datalake_name`.
  Use a dedicated destination per installation or add a stable site attribute in your Collector.
  The display name does not change metric names or Kubernetes selectors.
- Keep the existing [site deployment method](../README.md). Podman and Swarm take one site file and an optional `--preset`.
  Use a receiver reachable from the application network. The [standalone renderer](../standalone/README.md) references external secrets.
  For the example, create `huron-otlp.OTEL_EXPORTER_OTLP_HEADERS` on the target.

For Kustomize or a direct API process, set these variables on the API only.
The chart sets them when either export switch is on. The API validates the configuration before startup.
The built-in exporter needs no SDK injection. Avoid automatic instrumentation that records fields Huron omits.

| Variable | Value for the example |
| --- | --- |
| `HURON_LOG_FORMAT` | `json` |
| `HURON_TELEMETRY_ENABLED` | `true`. Without this opt-in, the built-in exporter ignores the OTLP settings. |
| `OTEL_SERVICE_NAME` | `huron-api` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `https://collector.example.org:4318` |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `http/json` |
| `OTEL_TRACES_EXPORTER`, `OTEL_LOGS_EXPORTER` | `otlp` for each enabled signal, `none` otherwise |
| `OTEL_TRACES_SAMPLER_ARG` | `0.1` |
| `OTEL_EXPORTER_OTLP_HEADERS` | Optional Secret reference |

### Protected metrics

Scrape each pod directly through the internal network. Keep the endpoint away from the public Route.
Set a distinct, random bearer credential per service in an existing Secret.
Send it in the Authorization header. Never add credentials to scrape URLs or labels.

| Process | Path | Secret key |
| --- | --- | --- |
| API | `/metrics` on the application port | `HURON_METRICS_TOKEN` |
| Web | `/metrics` on the application port | `HURON_WEB_METRICS_TOKEN` |
| Indexer | `/metrics` on port 9090 | `HURON_METRICS_TOKEN` |

Omitting a credential disables its endpoint. Use a separate Kubernetes discovery job for each process.
For example, add this fragment to the API scrape job after mounting its Secret in Prometheus.

```yaml
metrics_path: /metrics
scrape_interval: 15s
scrape_timeout: 5s
authorization:
  type: Bearer
  credentials_file: /etc/prometheus/secrets/huron/api-token
```

## Run the centralized example

![The Collector receives logs and traces from the API, scrapes metrics and writes telemetry to GreptimeDB. Grafana queries GreptimeDB.](../../web/docs-site/public/diagrams/preset-full.svg)

The API sends logs and spans as OTLP/HTTP JSON. The Collector scrapes `/metrics` on each API, web and indexer pod.
It exports all three signals as OTLP/HTTP Protobuf. Grafana reads them with PromQL and SQL.

### 1. Prepare the separate services

1. Install the [OpenTelemetry Operator](https://opentelemetry.io/docs/platforms/kubernetes/operator/) with the `opentelemetry.io/v1beta1` Collector resource.
   Use a cluster with a default StorageClass and a network plugin that enforces NetworkPolicy.
2. Provision GreptimeDB with an authenticated HTTPS endpoint. Use version 1.3.1 or later for the example schemas.
   Start with [GreptimeDB Standalone](https://docs.greptime.com/user-guide/deployments-administration/deploy-on-kubernetes/deploy-greptimedb-standalone/) if you can tolerate restarts.
   A dedicated filesystem volume can hold its data, local write-ahead log and metadata.
   Enable persistence and choose a block storage class in the separate GreptimeDB chart. Object storage is optional.
   Size the volume for ingestion, retention and compaction. Test backups and recovery.
   For automatic failover, review [shared storage and remote WAL](https://docs.greptime.com/user-guide/deployments-administration/disaster-recovery/overview/).
3. Create a dedicated telemetry database. Set a retention period and restrict access.
   Give the Collector permission to ingest data and create the signal tables.
   Provide Grafana with separate read credentials.
   Keep the GreptimeDB data volume separate from the Collector queue and Huron's raw files.
4. Review the [Collector manifest](collector/collector.yaml). The example uses namespace and Helm release `huron`.
   To change them, update the namespaces, RoleBinding subject, release selectors, and monitoring namespace list from [Full](../presets/full.yaml) in your site file.
   Keep the pod label `huron.io/collector` on the Collector for its ingress policy.
   On restricted OpenShift, remove the fixed `fsGroup` and use the group assigned to the namespace.
   Check that the Collector can write its queue.
5. Restrict pod creation and label changes in this namespace to trusted operators.
   The Collector discovers ready pods by label and sends scrape tokens over the internal network.
   The example permits OTLP ingress from the release's API pods on port 4318.
   Use encrypted transport across trust boundaries. Do not publish this receiver through a Route or Ingress.
   If you restrict egress, allow DNS, Kubernetes discovery, the three scrape ports and the GreptimeDB HTTPS endpoint.
   Allow the API to reach the Collector. For a private backend CA, mount it in the Collector and set `tls.ca_file` on its exporters.

### 2. Create the Secrets

Prepare private files without trailing newlines. Use distinct random tokens for the three scrape jobs.
Set `host` to the GreptimeDB TLS host and optional port, without a scheme or path.
Set `database` to the database name. Use the ingestion account for `username` and `password`.

```sh
kubectl -n huron create secret generic huron-greptime \
  --from-file=host=/secure/host --from-file=database=/secure/database \
  --from-file=username=/secure/username --from-file=password=/secure/password
kubectl -n huron create secret generic huron-api-metrics --from-file=HURON_METRICS_TOKEN=/secure/api-token
kubectl -n huron create secret generic huron-web-metrics --from-file=HURON_WEB_METRICS_TOKEN=/secure/web-token
kubectl -n huron create secret generic huron-worker-metrics --from-file=HURON_METRICS_TOKEN=/secure/worker-token
```

The Collector checks every credentials file at startup, even when a job has no targets.
Create all three Secrets for the supplied manifest.
To omit a job, remove its scrape configuration and matching Secret projection together.
Clear its metrics setting in the monitoring values. An empty string disables worker scrapes.
Omitting `worker.metricsSecret` preserves the older behavior of sharing the API Secret.

### 3. Deploy and verify

Run these commands from the repository root. Use your reviewed copies if you changed the examples.
For Kubernetes Ingress, append `-f .local/ingress.yaml` to each Helm command.

```sh
kubectl apply --dry-run=server -f deploy/monitoring/collector/
kubectl apply -f deploy/monitoring/collector/
kubectl -n huron get opentelemetrycollector,sts,pvc
kubectl -n huron rollout status statefulset/huron-telemetry-collector
helm lint deploy/helm/huron -f deploy/presets/full.yaml -f .local/site.yaml
helm upgrade --install huron deploy/helm/huron -n huron --wait --timeout 30m \
  -f deploy/presets/full.yaml -f .local/site.yaml
```

For Argo CD, use the [Collector Application](argocd.yaml) instead of applying the manifest directly.
Set your Git URL, revision, project and namespaces. Sync that Application separately.
In the [Huron Application](../argocd/huron.yaml), add `../../presets/full.yaml` before the site values.
Sync Huron through Argo CD. Keep the Operator and database on independent release schedules.

1. Check `/healthz` and `/readyz`. Make a request to `/jwks.json` with sampling set to 1.
   Find the `api.request_completed` line with operation `jwks` in the API logs.
2. Verify that public requests to `/metrics` fail. Check each internal scrape from an authorized network.
   An absent or incorrect bearer token returns 404 on the API and web.
   With no token the worker starts no metrics listener.
3. Inspect the Collector logs for failed scrapes or rejected writes.
   The Collector converts the API's JSON to Protobuf for [GreptimeDB ingestion](https://docs.greptime.com/user-guide/ingest-data/for-observability/opentelemetry/).
   The trace exporter selects `greptime_trace_v2`. The log exporter uses the native mapping.
4. Query the telemetry database after the first batches arrive.
   Replace `TRACE_ID` with the ID from the request. Check that the log and request span share a span ID.
   A database transaction can appear as a child when the key ring needs a read.

```sql
SELECT timestamp, service_name, span_id, body FROM huron_logs
WHERE trace_id = 'TRACE_ID' ORDER BY timestamp;

SELECT timestamp, span_name, span_id, parent_span_id FROM huron_traces_v2
WHERE trace_id = 'TRACE_ID' ORDER BY timestamp;
```

5. Configure a [Prometheus data source in Grafana](https://docs.greptime.com/user-guide/integrations/grafana/).
   Use `https://<host>/v1/prometheus`, the read credentials and header `x-greptime-db-name`.
   Query `sum by (operation, status) (huron_http_requests_total)` after the next scrape.
   Check the metric names and histogram buckets before you import dashboards.

### Failures, rotation and rollback

The API buffers up to 2,048 records per enabled signal in memory. It drops the oldest record on overflow.
It checks the queue each second and sends up to 256 records per request.
Each send has a two-second limit. Shutdown allows two seconds for the final flush.
The API counts overflow, failed batches and rejected records in `huron_telemetry_dropped_total` by signal in the `operation` label.
A process crash or shutdown timeout can lose unsent records. The API does not retry a partial success.

The single Collector avoids duplicate scrapes. Its 2 GiB claim holds pending writes only.
Each exporter queues up to 256 batches and retries transient errors for up to five minutes.
Monitor queue capacity, disk space, failed exports and missing scrapes. The Collector cannot recover events it never received.
Keep an independent health check for outages that also affect monitoring.

- Rotate Secrets in the credential store. Restart the affected application pods and Collector to reload values.
  Update both sides of each scrape together. Recheck ingestion after rotation.
- To stop export, select Minimal and remove any export overrides from your site file.
  Restore any pre-existing scrape settings. Use the same images and installation ID.
  Verify readiness and audit history before you retire the Collector.
- Keep the queue volume and telemetry database until you confirm retention and recovery requirements.
  Removing monitoring does not remove the PostgreSQL audit log.

## Dashboards

Use the [service dashboard](huron-service.json) and the [search dashboard](huron-search.json).
Import each JSON file into Grafana and select the Prometheus data source for one deployment.
If the source contains several installations, scope the queries to the selected namespace and release.
The CPU and memory panels use kubelet container metrics. Adjust the pod selector when the release name omits `huron`.

## Interpret the panels

- A session is an unexpired web sign-in. Take the maximum across replicas for a shared session store.
  A person can hold several sessions. The API counts distinct callers over five minutes per process.
  This bounded estimate uses process-local hashes and saturates at 100,000 entries.
  A caller can visit several pods. Do not sum this gauge for a deployment-wide unique count.
- A request can involve several database calls. The query histogram counts driver events, including transaction management.
  Each pool histogram measures one part of a connection checkout. Read the three panels together.
  Wait includes the queue and any connection setup for successful checkouts.
  Hold includes transaction control, queries and application work until the caller returns the connection.
  Release includes the driver's session reset. Each phase can also include time waiting for the event loop.
  The percentiles can describe different checkouts. Do not add them.
- `huron_pool_acquiring` counts pending checkouts, including connections in setup, at scrape time.
  Short spikes can occur between samples. Check `huron_pool_acquire_failures_total` for timeouts and unavailable connections.
  A rising wait with long hold times warrants a check of query duration, lock waits and API CPU.
  Check database capacity and the rollout budget before increasing the pool size.
- The storage panels time the API file, download and provisioning operations.
  The download includes streaming. Use the storage system's own telemetry for NFS latency and bytes.
- Candidate counts measure rows transferred to the API. They exclude work inside PostgreSQL.
  Cache hit ratios exclude failed lookups. Review failures and latency alongside the ratio.
- A hybrid API samples the queue depth and oldest pending age at scrape time.
  These are database-wide gauges. A rising age can indicate unreachable inference or too few workers.
  A failed sample increments `huron_scrape_errors_total`. Previous queue values can then be stale.
- Measure p95 by operation over a period with sufficient samples. Use the per-operation error ratio for server failures.
  The benchmark also tracks client errors, incomplete pages, lost sessions, missed arrivals and wrong results.
