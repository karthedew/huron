# Performance and scaling implementation

The starting revision is `f9c716d`. Preserve that revision for comparisons.
Use a new synthetic database on a dedicated test server for each scale.
Never use the application database or its organization migration.

## Progress and acceptance

- [x] Inspect the tree and checkpoint existing work. Check installed dependencies and resources.
- [x] Separate stress and performance schedules. Keep safety stops and verify results before timing.
  Vary roles, dataset size and concurrency. Record session counts, traffic, latency and process and database pressure.
  Record a baseline before changing the application.
- [x] Batch collection dependencies and visibility counts. Compare real query plans and enforce query budgets.
- [x] Add a bounded PostgreSQL discovery provider and a dedicated suggestions route.
  Verify filters, order, Unicode, permissions, draft visibility and invalid cursors.
- [x] Add optional bounded caching. Verify invalidation, outage behavior and authorization after revocation.
- [x] Separate session storage from response caching. Verify shared keys, logout, expiry, CSRF and replica replacement.
- [x] Add optional semantic retrieval, a durable indexing queue and an internal embedding client.
  Exercise stale jobs, reindexing, lexical fallback and scientific relevance cases.
- [x] Reduce web requests. Measure browser actions separately from HTTP actions.
- [x] Configure independent deployments, disruption budgets, probes, autoscaling and connection budgets.
  Keep NFS writes under a single owner. Validate Helm and OpenShift manifests.
- [x] Instrument requests, dependencies and workers. Review metrics and traces for sensitive fields.
- [x] Run the repository gates and repeat the synthetic trials. Record first failures and gaps in coverage.
- [ ] Verify release capacity on isolated staging. Require three repeats and a full sustained test.
  Run across replicas with a real Valkey primary, a separate generator and the intended connection budget.
  Check an upgrade, a restart and failover with signed-in users.
- [ ] Validate production model relevance and indexing cost against expert scientific judgments.
  Review actual exported traces, scrape limits and alerts during the same run.

For release targets and the test schedule, see [performance tests](performance-tests.md).

The [connection pool follow-up](connection-pooling.md) measures checkout, hold and release times for the same workloads.

## Local scaling report for 12 December 2026

**Sustainable capacity remains unverified.** The release gates are 100 and 500 active users.
The API handled short samples at both levels on a million-row catalog.
The web missed latency targets at 500, and the recovery rehearsal missed a scheduled start.
The highest tested load was 1,000 active API users on 10,500 records. Both workloads missed latency targets.
Treat the following numbers as short local measurements.
A passing row describes only the operations sampled in that interval.
The [acceptance schedule](performance-tests.md#capacity-test) requires three repeats, longer steps and sustained load.

### Environment and controls

- An eight-core arm64 Mac with 8 GiB of RAM ran the generator, issuer, API, web and Podman VM.
  PostgreSQL 16.14 ran in its own disposable pgvector container with two CPUs and a 1,536 MiB limit.
  It used 128 MiB of shared buffers, 4 MiB of work memory, 100 connections and I/O timing.
  Each dataset used a fresh database on a server marked `huron-perf-disposable`.
  The local application database and its completed migration were outside this test.
- One Uvicorn worker used a pool of ten. Web trials added one adapter-node process with memory sessions.
  The default was lexical search, no worker and no cache.
  The local issuer performed the sign-in flow without a corporate directory.
  No network hop to an OpenShift Route, external OIDC service or NFS server was part of these measurements.
- Seed 1212 gives the same cases and edit targets at each scale.
  At 10,000 rows the organization administrator could see 8,550 published collections, a contributor 4,275 and a reader 2,137.
  Draft and hidden records test permission boundaries. Each writer has a separate edit target.
  A separate race requires one accepted update and one stale-version conflict.
- Sign-ins precede each timed step. Users arrive over up to 3.5 seconds and pause two to five seconds between actions.
  A mixed schedule cycles through four searches, three catalog lists, two details and one edit per ten actions.
  Search includes suggestions, labels, typos, restricted terms and later pages.
  See the [mode definitions](performance-tests.md#modes-and-workloads) for role weights and checks.
- An action includes all client exchanges and validation. A web edit includes the redirect and a check of the saved value.
  HTTP throughput counts exchanges with the tested surface. Internal API calls include periodic session checks.
  Peak HTTP measures simultaneous exchanges at the generator. CPU percentages use one logical core as 100%.
  Percentiles use nearest rank over successful samples. Short series can omit cases or put p95 at the maximum.

### Matched comparison

Both runs used 10,000 collections, 1, 10 and 25 users, one ten-second interval at each level and no timed warmup.
The five-role checks ran first. The baseline application was `f9c716d` with the revised load driver.
Both runs had zero unexpected action errors and zero missed starts.
The table gives the 25-user steps. Times are in milliseconds.

| Surface and workload | Before p50 / p95 / p99 | After p50 / p95 / p99 | HTTP per second before → after | Peak HTTP before → after |
| --- | --- | --- | --- | --- |
| API search | 109.7 / 416.8 / 625.6 | 25.9 / 78.8 / 131.6 | 7.64 → 8.20 | 4 → 2 |
| API mixed | 28.3 / 401.9 / 413.1 | 16.1 / 39.4 / 68.8 | 8.30 → 8.20 | 5 → 2 |
| Web search | 162.1 / 376.9 / 500.0 | 83.8 / 232.1 / 359.9 | 7.04 → 7.30 | 5 → 4 |
| Web mixed | 153.4 / 403.1 / 620.3 | 72.6 / 332.7 / 444.2 | 8.60 → 8.70 | 4 → 4 |

The client waited for each response before thinking. The faster application completed a slightly different mix.
At 25 users the web still missed the suggestion target. Mixed detail p95 was 274 ms against 250 ms.

Across all three levels the web search workload went from 351 API calls for 103 actions to 280 for 105.
That is 3.41 to 2.67 calls per action. The mixed workload went from 733 for 105 to 477 for 106.
That is 6.98 to 4.50. Together the workloads averaged 3.59 calls after the changes.
Full-page navigation still requests catalog choices, collection context and explorer levels.
Edit validation and the post-save read also add calls. Keep those permission and consistency checks.

During API preflight the original 75 organization searches transferred 350,166 candidates and issued 11,493 database calls.
The indexed run transferred 1,098 rows for 61 searches and 52 for 16 suggestions.
These two paths used 365 and 68 database calls respectively, including the extra revocation checks.
These counts measure transfers. PostgreSQL can examine more rows.
For a collection page, the [statement budget and execution plans](browse-performance.md) show a reduction from 112 to five statements.

### Concurrency and pressure

The first indexed trial (`api`) recorded a transport read error at 25 search users.
There were twelve at 100 search users and one at 100 mixed users.
The driver now expires idle connections after three seconds and shares a TLS context across separate cookie jars.
The next trial (`scale`) completed search and mixed steps at 1, 10, 25, 50, 100, 200 and 500 users without errors.
With three seconds of warmup and 15 seconds of measurement, the first missed objective was search at 500 users.
Suggestion p95 ranged from 125 to 143 ms. Pool acquisition took 2.92 seconds in aggregate across 356 suggestions.

We then combined authorization lookups and changed search indexes.
The following API rerun (`capacity`) used the same durations, ten concurrent sign-ins per batch and one repeat.
It added a 750-user step. Its fixture included 250 extra edit records.
The number of sessions and the number of active identities both equaled the user column.

| Workload | Users | Actions | HTTP/s | Peak HTTP | Action p50 / p95 / p99 ms | API CPU | Peak API MiB |
| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| Search | 100 | 435 | 32.06 | 7 | 17.5 / 58.0 / 202.9 | 12.2% | 50 |
| Search | 500 | 2,171 | 160.90 | 50 | 12.2 / 111.4 / 243.2 | 41.8% | 103 |
| Search | 750 | 3,252 | 240.99 | 54 | 10.5 / 125.7 / 237.5 | 51.7% | 111 |
| Mixed | 100 | 434 | 33.12 | 5 | 16.6 / 43.6 / 88.4 | 13.9% | 62 |
| Mixed | 500 | 1,921 | 146.43 | 386 | 14.2 / 2,545.3 / 3,100.1 | 36.6% | 106 |
| Mixed | 750 | 3,267 | 248.89 | 31 | 8.4 / 33.9 / 76.9 | 47.4% | 109 |

The API completed all these actions with no unexpected errors or missed starts.
The suggestion route's aggregate server p95 was 96, 77 and 83 ms at 100, 500 and 750 search users.
The worst individual suggestion cases at the client reached 121, 143 and 137 ms respectively.
The earlier 100-user pass did not repeat. The sign-in p95 for the three search steps was 74, 141 and 101 ms.

The 500-user mixed step had a large transient queue.
Cumulative pool acquisition time reached 264 seconds across overlapping calls.
Database-call time totaled 32 seconds. The sampler saw no lock waiters or deadlocks.
At 750 the pool wait total returned to 1.17 seconds.
The first clear pressure was connection acquisition. The underlying cause of the stall remains uncertain.
There was no sustained CPU or lock safety stop. Repeat with a separate generator, host and VM telemetry and several pool sizes.
One fast step after a stall cannot prove recovery or spare capacity.

### Highest tested load

The last API stress run (`beyond`) added enough independent edit targets for 1,000 users, for 10,500 rows overall.
It used the final search code, no shared cache, ten concurrent logins per batch and two seconds of warmup.
Each interval lasted 12 seconds on one API worker. All signed-in users acted.

| Workload | Users | Actions | HTTP/s | Peak HTTP | p50 / p95 / p99 ms | Aggregate pool wait |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| Search | 750 | 2,600 | 236.84 | 61 | 10 / 160 / 293 | 23.9 s |
| Search | 1,000 | 3,330 | 308.01 | 206 | 17 / 762 / 1,188 | 378.8 s |
| Mixed | 750 | 2,604 | 248.10 | 35 | 8 / 31 / 82 | 1.2 s |
| Mixed | 1,000 | 3,437 | 326.61 | 122 | 12 / 209 / 584 | 74.4 s |

There were no unexpected errors, missed starts or observed lock waiters.
At 750 users, two suggestion cases missed. The mixed workload passed.
At 1,000, all search cases missed. Mixed traffic missed suggestions and second-page catalog search.
The server suggestion p95 reached 662 ms in search and 207 ms in mixed traffic at 1,000.
Both workloads exceeded their limits, so we stopped increasing local load.
The next useful test distributes these clients and repeats with several API pods.

### Repeat, spike and recovery

The first scheduled-load run (`rate`) used 100 mixed users on 10,000 records.
A ten-second test at 25 actions per second passed.
At 20 actions per second for one minute, 1,199 of 1,200 scheduled actions started.
Performance mode stopped before the spike because the generator missed one start.

The repeat (`retry`) used stress mode, 10,000 records and the same pool limit of ten.
At 100 mixed users two suggestion cases missed. At 500 the 15-second interval passed with p95 27 ms.
The latter reached 166 HTTP requests per second and peaked at 21 simultaneous requests.
This did not reproduce the stall. The checkout, number of edit targets and host load differed.

The rate steps used 500 sessions. At 10 and 25 scheduled actions per second for 15 seconds, 150 and 375 users acted.
Both rates passed. The same 500 signed-in identities participated in each of the next three phases.
The generator performed additional session checks outside the action counts.

| Phase | Seconds | Scheduled actions/s | Completed / scheduled | HTTP/s | Peak HTTP | Action p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Short soak | 60 | 20 | 1,200 / 1,200 | 22.88 | 5 | 45.7 |
| Spike | 15 | 40 | 600 / 600 | 45.80 | 6 | 41.5 |
| Recovery | 45 | 20 | 899 / 900 | 22.91 | 3 | 50.9 |

There were no unexpected request errors in these intervals.
Recovery missed one scheduled start. The run fails the zero-miss requirement.
The short durations and shared generator also prevent a sustained capacity claim.

### Web and browser

The separate HTTP run (`webcap`) used 10,000 rows, five simultaneous sign-ins per batch, two seconds of warmup and 12 seconds per step.
Each row represents one interval on one web process and one API process.
Each signed-in identity took at least one action.

| Workload | Users | Actions | HTTP/s | Peak HTTP | Action p50 / p95 / p99 ms | API calls | API / web CPU |
| --- | ---: | ---: | ---: | ---: | --- | ---: | --- |
| Search | 100 | 353 | 29.41 | 6 | 46 / 106 / 149 | 999 | 19% / 13% |
| Mixed | 100 | 352 | 35.13 | 8 | 45 / 148 / 216 | 1,608 | 27% / 15% |
| Search | 500 | 1,484 | 116.23 | 254 | 505 / 2,167 / 2,983 | 4,431 | 71% / 51% |
| Mixed | 500 | 1,281 | 113.46 | 279 | 1,214 / 4,018 / 5,485 | 5,952 | 85% / 50% |

No timed errors or missed arrivals occurred. A restricted typo took 1,496 ms in the one-user step.
At 100 users, search met sampled objectives. One mixed suggestion case missed.
At 500, every sampled operation missed latency. The generator itself used about 73% of one core.
Pool acquisition time totaled 803 seconds for search and 2,453 seconds for mixed traffic.
Web sign-in p95 at 500 was 112 and 101 ms respectively.
The host was shared. Repeat with a separate generator before setting replica limits.

A second trial (`webtrial`) used a pool of 16 and the same web schedule.
At 500 users, search reached 127.64 HTTP requests per second with action p95 913 ms.
Mixed traffic fell to 80.45 requests per second with p95 8,399 ms.
Aggregate waits were 240 and 4,706 seconds respectively.
Search indexes and the web session implementation also changed between runs.
The larger pool did not consistently improve latency. Keep the rollout budget until staging tests isolate the cause.

The `browser` run drove one real Chromium user twice against the 10,000-row fixture.
It counted 217 HTTP exchanges including assets in 7.04 seconds, with 59 in flight at peak.
Visible suggestions took 1,864 and 863 ms including debounce. Full search took 182 and 1,363 ms.
Other verification work competed for the host. These two observations cannot estimate a browser percentile.
The HTTP suggestion checks in that run also missed their target.

The final browser check (`final`) used three Chromium users with two journeys each.
It measured first usable search after sign-in, then visible suggestions and search results.
The medians were 345, 324 and 138 ms respectively. The maxima were 974, 813 and 296 ms.
The run observed 651 HTTP requests including assets in 4.85 seconds, peaking at 73 simultaneous requests.
One of the two separate HTTP suggestion checks missed its latency goal.

### Cache, writes and access changes

The `admin` run used a 10,000-row catalog, 13,502 collections overall and platform administrators only.
It ran one and 25 users with one second of warmup and seven measured seconds per workload.
The local cache served all 53 timed reads of the same schema after warmup.
At 25 users its p95 was 20 ms. This maximizes reuse and says little about a typical hit rate.
A later change made the authorization lookup read the immutable scope and version without the document.

The final comparison (`uncached`, `cached`) repeated one and 25 users with realistic roles and 10,000 collections.
Both runs used one second of warmup and seven seconds of measurement.
At 25 users the local cache hit on all 51 timed reads. The p95 was 24.9 ms against 17.1 ms with caching disabled.
Each interval used 102 database queries. Both paths authorize each read and the resolver already reuses immutable documents.
The process cache gave no demonstrated latency benefit here. Keep the default disabled until a representative trial shows a gain.

At 25 users, 51 schema publication attempts had one expected version conflict and a p95 of 42 ms.
The alternating search and metadata write schedule completed 51 actions at p95 92 ms.
There were no unexpected action errors.
The realistic API checks also read a schema twice, revoked the reader grant and reused the same signed-in identity.
The resolved schema, full results and suggestions all returned 404 until the grant was restored.
The suite separately checks cache timeouts, eviction, malformed entries, invalidation and concurrent fills.

### Relevance and indexing

The [relevance suite](indexed-search.md) uses 12 collections and 30 judgments with one relevant item each.
One client ran each query after one warmup query per mode. The final run used a deterministic topic fixture.
The API checks permission before inference and again inside the retrieval snapshot.
See the [relevance measurement](scaling/relevance.json) for timings, plans and model details.

| Mode | Recall@5 | Precision@5 | MRR | Exact ID | Semantic success | Unauthorized | p50 / p95 / p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Lexical | 0.667 | 0.133 | 0.667 | 100% | 0% | 0 | 3.8 / 5.5 / 6.0 |
| Hybrid | 1.000 | 0.200 | 1.000 | 100% | 100% | 0 | 6.8 / 9.8 / 10.7 |

One worker completed 12 leases including an update, with three searches during indexing.
The p95 delay from the initial commit was 59 ms.
This verifies the retrieval mechanics. It does not measure an internal model's quality or inference cost.
Use representative expert judgments before enabling hybrid ranking.

On 10,000 vectors, HNSW recall at five was 9%, 72% and 100% for catalog visibility of 1%, 10% and 100%.
The comparison used pgvector 0.8.2, 32 dimensions, 20 queries per visibility level and `ef_search=40`.
The implementation uses exact cosine distance within the authorized set.

### Large catalogs

The first test (`large`) spread 100,000 rows over twelve search catalogs plus the write and isolation fixtures.
At ten users the draft cases reached p95 620 ms in search and 636 ms in mixed traffic.
On one million rows across 24 search catalogs, the administrator, reader and platform draft checks each timed out after 15 seconds.
Preflight stopped the run before load. There was no throughput measurement at that size.
Other verification ran concurrently on the host.

One plan for a term present only in drafts scanned the path index in anticipation of visible hits.
Published and draft spelling now have separate trigram indexes and statistics.
The repeat (`skew`) put the entire requested count in the atlas catalog and another 1,000 in each other search catalog.
It used a local cache, five sign-ins per batch, one second of warmup and one ten-second interval at each level.
The 100,000-row trial competed with verification processes. The different data distribution also prevents a paired comparison.

At 100,000 in atlas (111,502 records overall), both ten-user steps had zero errors.
Search p95 was 168 ms. Mixed p95 was 549 ms.
The mixed step missed browse at 304 ms, edit at 549 ms and draft search at 802 ms.

The next load stalled during a batch of 50,000 inserts. Database size held at 235 MB during repeated temporary file reads.
The host was under high load. We canceled the active synthetic insert and the driver rolled back the seed.
The revised loader uses 5,000 rows per batch, a 90-second statement timeout and 32 MiB of work memory during seeding only.
The trigger now skips draft-job removal on insert. A new ID cannot have an older job.
The final repeat uses the original application work memory of 4 MiB for measured searches.

With the revised loader (`checkpoint`), all five roles passed preflight on a single catalog with one million collections.
The total was 1,023,502 records. The reader could see 900,000 published records.
The slowest initial draft search took 4,225 ms.
The other search and suggestion checks finished within 210 ms.
Cold and warm schema reads took 8.7 and 3.4 ms for one reader.
At ten users, search and mixed actions reached p95 741 and 146 ms with no errors.
The only missed cases were draft searches at 855 and 891 ms.
The search interval read 225,262 PostgreSQL blocks.

The final revision splits full-text indexes by draft state.
When drafts are visible, an ordered probe of up to 512 visible records can fill a page from heading matches.
A partial page falls back to full ranking, preserving description matches and keyset ordering.

The final million-row run (`ranked`) repeated the same seed, cache, warmup and ten-second schedule.
It added 25, 50, 100, 200 and 500 users to the original 1 and 10.
Only the seed overlapped the final Python checks.
The slowest initial draft search fell to 115 ms. The reader's negative lookup fell from 1,495 to 11 ms.
For ten search users, the database reported 18,059 shared block hits and zero reads.
The same step previously read 225,262 blocks. Buffer residency can differ across runs.

| Workload | Active users and sessions | Actions | HTTP/s | Peak HTTP | Action p50 / p95 / p99 ms | Server suggestion p95 ms |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| Search | 100 | 287 | 31.59 | 6 | 19.7 / 68.9 / 130.6 | 20.2 |
| Mixed | 100 | 287 | 32.69 | 4 | 16.1 / 40.8 / 112.3 | 20.7 |
| Search | 500 | 1,453 | 160.51 | 16 | 10.7 / 67.0 / 93.8 | 21.4 |
| Mixed | 500 | 1,453 | 166.44 | 17 | 8.0 / 27.8 / 85.1 | 16.2 |

At 500 users, the highest individual full-search p95 was 136 ms. The highest client suggestion p95 was 50 ms.
Mixed browse, detail and edit p95 were 15, 13 and 30 ms.
All 14 intervals had zero unexpected errors and zero missed starts.
The mixed 50-user step missed three targets, with suggestion p95 490 ms, draft search 526 ms and browse 251 ms.
This variability and the web results preclude a release capacity claim.

### Deployment estimates and next tests

Use these as starting requests for an isolated staging test. The local data cannot establish production replica counts.
At 100 web users the highest short-run averages were 0.27 API cores and 0.15 web cores.
Peak resident memory was 88 and 200 MiB respectively.
At 500 the observations reached 0.85 API cores and 0.51 web cores, with resident peaks of 123 and 308 MiB.
Persistent queues mean these averages can understate demand.
Container overhead, multiple tenants, actual login systems and shared sessions can change them.

The scaled examples request 500m CPU and 256 MiB for each API process.
They request 350m and 384 MiB for each web process, with a 768 MiB web limit.
At 70% CPU, the implied targets are 350m and 245m respectively.
Round each measured CPU demand up to whole pods at those targets and keep at least two for service availability.

| Active users | Initial API / web pods to test | Total requested cores | Total requested memory |
| --- | --- | ---: | ---: |
| 100 | 2 / 2 | 1.70 | 1,280 MiB |
| 500 | 3 / 3 | 2.55 | 1,920 MiB |

These estimates exclude the database, Valkey, monitoring, indexing and storage.
Check pool pressure and response time alongside CPU. Requests blocked on I/O can saturate the service without triggering CPU scaling.
Use one API worker per pod. Start with direct PostgreSQL pools and eight connections per worker in the scaled example.
At six API replicas and one indexing worker, the conservative rollout budget is 118 connections including ten reserved slots.
The local server allows 100 and cannot host that rollout.
Use the [deployment calculation](../../deploy/README.md#replicas-and-connection-budget) before raising any limit.
The HPA maxima are examples. Keep a single fenced storage owner for each NFS profile.

Use lexical PostgreSQL first. Add a separate durable Valkey primary with no eviction for web replicas.
Start with the response cache disabled. Test representative schema reuse before allocating a disposable Valkey instance.
Enable inference only after evaluating the internal model, indexing backlog and exact vector cost with realistic grants.
The [operator guide](../operator.md#performance-settings-and-monitoring) lists the settings and optional combinations.

### Reproduce and audit

The local archive `.local/performance/measurements-1213.tar.gz` contains 25 JSON reports.
The [run metadata](scaling/runs.json) records the settings, checkout, data, preflight, limits and raw file digests.
See the 126 [interval results](scaling/steps.csv) for request rates, actual users, errors, resource use, waits and login bursts.
The [operation results](scaling/operations.csv) give sample sizes, percentiles and error rates by case.
Join on run, size, surface, workload, phase, repeat, users and scheduled rate.
Blank measurements mean unavailable or unsampled. A zero for a counter added later can also mean no instrumentation in the older runner.
Use the original JSON for the warmup, role splits, per-route times and database counters available in that run.

All trials started from the checkpoint with uncommitted work in progress.
The first runner recorded the tracked diff hash. Later runs also hashed untracked implementation files.
The raw reports stay under `.local/performance/`. The dates in their names use UTC.
Use the [suite setup](performance-tests.md#run-the-suite) and choose fresh output names.
For example, repeat the comparison on the current tree with the following command.

```sh
uv run --offline --no-sync python -m scripts.performance stress \
  --sizes 10000 --users 1 10 25 --warmup 0 --seconds 10 --repeats 1 \
  --output .local/performance/repeat.json
```

For the other runs, pass the settings in the corresponding record as CLI flags with hyphens in place of underscores.
Use the matching checkout for both the web build and the API.
The original application used the initial stress driver before the dedicated suggestion and revocation checks existed.
The current driver requires the new endpoints. See the separate [SQL measurements](browse-performance.md#repeat-the-measurements)
and [relevance instructions](indexed-search.md) for their commands.

### Verification and deployment limits

- The [Python gate](../../Makefile) passed 987 unit and contract tests with 97.38% coverage.
  The schema map and migration downgrade passed. An additional run checked the revised indexing trigger.
  All four additional PostgreSQL, CLI and storage integration tests passed.
- Web type checking reported zero errors and zero warnings. Lint and the production build passed.
  Vitest passed 1,704 tests with one optional skip. Chromium passed 248 with three opt-in skips.
  Separate checks exercised the replica and session-cap cases.
  Review covered 15 captures across light and dark layouts, compact widths, the explorer and autocomplete.
  The Svelte autofixer was unavailable offline.
- Two adapter-node processes shared a loopback RESP fixture executing the session Lua script.
  Chromium crossed replicas at callback and edit, survived replacement, and observed revocation after logout.
  A simulated read-only primary prevented session reads and logout. The cookie survived the outage.
  This checks client behavior and Lua transitions. Run the optional tests again with a dedicated Valkey primary and real failover.
- Seven Helm and Kustomize examples rendered. The [deployment checks](../../scripts/check_deployments.py) rejected 39 invalid combinations.
  They load the generated service settings and check network and rollout constraints.
  There was no live OpenShift rollout, Route, HPA, PgBouncer, external generator or production NFS test.
- Two Grafana JSON files contain 24 panels. Tests exercise protected Prometheus endpoints and redact request data.
  The OpenTelemetry API creates server and database spans and accepts W3C context from the web server.
  Install an approved SDK and exporter for an internal collector. Validate real traces, scrape access and dashboard queries in staging.
- The new Python dependencies are the Apache-licensed OpenTelemetry API and the Prometheus client under Apache and BSD terms.
  The lock uses the installed offline packages. No library installation or network download was needed.
  Valkey uses bounded RESP connections. PostgreSQL provides full-text search, pg_trgm and optional pgvector.
  Solr, Neon and Garnet remain deferred.

Before release, repeat the full schedule on dedicated infrastructure with production limits.
Test routing across replicas during a rolling upgrade and a primary failover with a shared key.
Check authorization changes, login bursts, indexing lag, pool waits and storage latency during the run.
Measure the first failing step at each size. Repeat above 500 only while the safety checks hold.
Retain a passing hour, spike and recovery with zero missed starts before publishing a capacity number.
