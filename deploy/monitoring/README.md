# Measure Huron

Use the [service dashboard](huron-service.json) and the [search dashboard](huron-search.json).
Import each JSON file into Grafana and select the Prometheus data source for one deployment.
If the source contains several installations, scope the queries to the selected namespace and release.
The CPU and memory panels use kubelet container metrics. Adjust the pod selector when the release name omits `huron`.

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

## Traces

Huron uses the OpenTelemetry API for incoming server spans and PostgreSQL transaction spans.
The web server forwards W3C trace context. The API extracts only `traceparent` and records fixed route names and status codes.
It omits exception details, SQL, request paths, query text, headers, identities and payloads.
An unconfigured provider exports nothing. Supply a trusted SDK and exporter through the platform before starting the API.
Use an internal collector. Disable automatic request and database instrumentation that captures the omitted fields.
Review a test trace before enabling export. The offline release does not bundle an SDK or collector.
