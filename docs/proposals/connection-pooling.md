# Database connection pooling on 13 December 2026

Huron keeps the limit at ten PostgreSQL connections per API worker.
It opens one at startup by default.
Each additional checkout creates work for PostgreSQL and for the API process that returns the connection.
The [previous pool trial](scaling.md) found no consistent gain from increasing the limit to 16.

## Mixed web traffic at 500 active users

The web workload used **34% fewer database checkouts per action** across the two repeats.
The baseline used 19,521 checkouts for 2,800 actions, or 6.97 per action.
The final version used 19,230 for 4,158 actions, or 4.62 per action.
All four intervals had zero action errors, checkout failures and missed starts.
Every sampled operation still exceeded its latency target.

| Version and repeat | Actions | HTTP/s | Peak HTTP | Action p50 / p95 / p99 in ms | Checkout p95 in ms | Hold p95 in ms | Release p95 in ms |
| --- | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| Baseline 1 | 1,248 | 66.7 | 438 | 4,735 / 10,211 / 17,112 | 4,315 | 48 | 22 |
| Baseline 2 | 1,552 | 85.8 | 395 | 2,691 / 7,153 / 10,644 | 1,721 | 29 | 12 |
| Final 1 | 2,043 | 113.7 | 244 | 1,233 / 4,009 / 5,619 | 1,073 | 31 | 12 |
| Final 2 | 2,115 | 116.3 | 275 | 1,128 / 3,631 / 4,915 | 945 | 28 | 11 |

The final intervals included 8,552 context and explorer requests. Each used one connection.
At the old rates, those same requests would have needed 9,800 additional checkouts.
Some API calls need no database access. The average fell from 1.50 to 0.99 checkouts per API call.
The test found no database lock waiters at sample time. The pool still had long waits.
Measure application CPU, database work and the number of API calls per page together before raising the connection limit.

## API search at 1,000 active users

Application SQL calls fell from 68,134 across 13,087 API requests to 55,248 across 12,809 requests.
That is 5.21 to 4.31 calls per request, a 17% reduction. Both versions used one checkout per API request.
All four intervals had zero action errors, checkout failures and missed user starts.
Both final intervals had a higher action p95 than the corresponding baseline.
These runs do not establish an improvement in search latency.

| Version and repeat | Actions | HTTP/s | Peak HTTP | Action p50 / p95 / p99 in ms | Checkout p95 in ms | Hold p95 in ms | Release p95 in ms |
| --- | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| Baseline 1 | 5,717 | 316.9 | 92 | 14 / 146 / 325 | 69 | 29 | 6 |
| Baseline 2 | 5,726 | 317.2 | 105 | 12 / 77 / 235 | 14 | 25 | 5 |
| Final 1 | 5,687 | 315.1 | 82 | 17 / 179 / 346 | 98 | 33 | 8 |
| Final 2 | 5,544 | 299.8 | 257 | 57 / 851 / 1,437 | 622 | 46 | 13 |

The first final interval missed the three suggestion targets. The second missed every sampled latency target.
The request rate counts responses at the generator. Internal API counts also include session checks.

The final API trials targeted 160 actions per second. Action p95 was 40 and 36 milliseconds.
The generator missed 89 and 75 starts out of 3,200, respectively.
All actions that started succeeded. Both trials missed the arrival target.

## Changes to database work

| API read with warm signing keys | Checkouts before | Checkouts now | Application statements now |
| --- | ---: | ---: | ---: |
| Account context | 2 | 1 | Up to 3 |
| Catalog explorer root | 3 | 1 | Up to 6 |
| Explorer namespace | 2 | 1 | Up to 6 |

The [contract tests](../../tests/contract/test_query_budgets.py) check these limits for a reader with direct catalog grants.
Inherited grants can require another lookup. Each operation reads permissions and results in the same read-only snapshot.
Search sets its isolation level when it starts the transaction. It sets local search options in the organization lookup.
Hybrid search still returns the connection before inference and checks permissions again afterwards.

Concurrent requests can share a read of expired signing keys within a process.
A key rotation forces a new read. The service does not cache role decisions across requests.

## Reproduction

Use the [isolated setup](performance-tests.md#run-the-suite) and the [local hardware and workload](scaling.md#environment-and-controls).
The generator, one API worker and one web process shared an eight-core Mac with 8 GiB of RAM.
API trials omitted the web process. PostgreSQL 16.14 had two CPUs and a 1,536 MiB memory limit.
Each trial used a fresh database on the disposable cluster, lexical search, disabled caching and synthetic accounts.
The 1,000-user dataset held 10,500 collections including the extra edit targets. The web dataset held 10,000.

Run the commands with the same instrumented driver and a new report path each time.
Use the application from `5620efb` for the baseline. Use the working tree for the comparison.

```sh
uv run --offline --no-sync python -m scripts.performance stress --surfaces api \
  --sizes 10000 --users 1 1000 --workloads search --warmup 5 --seconds 20 \
  --repeats 2 --pool 10 --login-batch 10 --output .local/performance/pool-api.json
uv run --offline --no-sync python -m scripts.performance stress --surfaces web \
  --sizes 10000 --users 1 500 --workloads mixed --warmup 5 --seconds 20 \
  --repeats 2 --pool 10 --login-batch 5 --output .local/performance/pool-web.json
```

The final API run also used `--rates 160` after the user tests.
Each main trial started with two single-user intervals. The generator staggered arrivals and paused two to five seconds between actions.
Active users can have a request in progress or be between requests. The elapsed time includes the final responses.
The API request count includes session checks. A web action can generate several API calls.
A checkout attempt includes a failed attempt. Each latency percentile covers successful samples of one kind.
Use the [phase definitions](performance-tests.md#check-the-report) to interpret the cumulative times.

The [interval data](scaling/pooling.csv) include resource use, missed starts, errors, source hashes and report hashes.
The [route data](scaling/pooling-routes.csv) give separate counts and times for each API route at load.
The regular runs identify the application and driver sources. The paired runs identify the Python application files separately.
All runs used a working tree based on `5620efb`. The baseline used only the new measurement code.
In the interval data, `before` identifies the baseline. The `after` runs used five seconds and `final` used eight seconds.

## Checkout deadline

An early trial used a five-second limit. The first web baseline had a successful checkout p99 of 6.54 seconds.
The five-second trial recorded eight failed API checkouts across two search intervals.
Its second web interval recorded 135 failed checkouts and 91 failed actions.
A single web action can require several connections, and some reads can retry.

The default is now eight seconds. The web client's default ten-second timeout also covers the rest of the API call.
This leaves two seconds for other work if a single checkout uses the full allowance.
Each checkout has its own deadline. This setting does not bound the duration of a transaction or a page.
The driver still performs its normal rollback and session reset.
See the [operator settings](../operator.md) and [pool panels](../../deploy/monitoring/README.md#interpret-the-panels).

## Variability on the shared host

The initial 1,000-user search trial gave a much higher p95 after the code change.
Application SQL calls per API request fell from 5.21 to 4.32.
Even catalog search took longer to return a connection although its query count stayed close to 4.1 per request.

To check run order, the driver started the changed API, the baseline twice and the changed API again.
Each used a fresh dataset, the role and write checks and one repeat at 1,000 users with seed 1213.
These comparisons skipped the single-user steps and added a fixed schedule of 160 actions per second after the user test.
The fourth run stopped during session verification with an HTTP transport read error.
It has no complete interval. The following table includes all three completed runs.

| Version in run order | Action p95 at 1,000 users | Checkout p95 | Peak HTTP | Fixed schedule action p95 | Missed starts out of 3,200 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Five-second limit | 1,109 ms | 836 ms | 340 | 73 ms | 168 |
| Baseline | 3,846 ms | 2,643 ms | 782 | 649 ms | 722 |
| Baseline | 329 ms | 233 ms | 158 | 166 ms | 279 |

The baseline varied by more than a factor of ten between consecutive runs with the same seed.
The generator missed scheduled arrivals in each fixed-rate test.
Treat this evidence as a check on variability. Repeat the test with a separate generator before setting a production capacity figure.
