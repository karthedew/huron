# Search performance and API capacity

Use the [suite](#run-the-suite) to compare search and API performance after application changes.
The plan defines the workloads and targets. The [local trial](#local-trial-on-2026-12-12) records the first measurements.

## Test environment

Use an isolated deployment with generated identities, a dedicated PostgreSQL database and disposable storage.
Keep the load generator on a separate host. Use the same resource limits and connection pools as the target deployment.
Record the commit, data seed, machine sizes, replicas, worker counts, timeouts and database settings.
Run the API directly and through the web server in separate trials. Measure login separately.
Use distinct test users with valid sessions. A session limit for one account can distort a concurrency test.

## Search data and queries

Generate 10,000, 100,000 and 1,000,000 collections. Vary the number of catalogs and namespace depth.
Include several organizations, one large organization, repeated labels, long descriptions, drafts and multiple schema versions.
Test the same total data with different numbers of records visible to each user.
Use administrators, contributors and readers. Record the expected IDs and order for each query.
Stop the run if any user sees a restricted record or suggestion.

| Path | Cases |
| --- | --- |
| Organization search at `GET /api/v1/search` | Exact path, common word, rare word, typo, no match, type, label, drafts, schema usage and later pages |
| Catalog collection search at `GET /api/v1/catalogs/{catalog}/search` | Text, multiple labels, state filters and pagination |
| Web search | Toolbar suggestions while typing, full results, filter changes and catalog searches across the organization |

Measure the first request separately from repeated queries. Rotate queries to avoid testing only cached results.
Compare database time, rows read, application ranking time, memory and response size.
Track incomplete organization results separately, even when the web response succeeds.

## Capacity test

1. Measure a single user first. Verify the expected results and record baseline latency by operation.
2. Run search alone. Then repeat with a mix of 40% searches, 30% browsing, 20% detail reads and 10% metadata edits.
   Use separate disposable collections for normal edits. Test simultaneous edits to one collection separately.
3. Simulate 1, 10, 25, 50, 100, 200 and 500 active users. Pause 2 to 5 seconds between actions per user.
   Warm up for 2 minutes and measure for 10 minutes per step. Increase the load while targets hold.
   At 200 and 500 users, verify the active session count throughout the measurement period.
   Monitor CPU, memory and network use on the load generator. If it limits the load, split the users across hosts and repeat the step.
4. Separately increase the request rate independently of response time. Count requests the generator could not start.
   Record completed requests per second, simultaneous requests and active users separately.
5. Repeat each candidate limit three times. Run for an hour at 80% of the highest passing rate.
   Double that rate for 60 seconds. Return to normal load and measure recovery.
   Stop early on data errors, sustained resource exhaustion or an error rate above 5% for a minute.

## Report

Proposed starting targets are p95 below 250 ms for suggestions, 1 second for full search and 500 ms for ordinary reads.
Keep unexpected errors and timeouts below 1% per operation. Report intentional edit conflicts separately.
Record p50, p95, p99, throughput, timeouts, CPU, memory, connection waits, database locks and disk activity.
Report the largest load that meets all targets in every repeat, the first failing step and the limiting resource.
Include the data size, visible record count and workload mix with each capacity figure.
Use the [search design](../concepts/search.md) to distinguish database work from ranking and web request fan-out.
Use the same queries and access checks to evaluate any later indexing changes.

## OpenShift validation

The first release goal is 100 active users. The scale target is at least 500 active users.
The [local trial](#local-trial-on-2026-12-12) measured up to ten active API users and one active web user.
The current runner starts local services even with a remote generator.
The following steps require an isolated staging deployment and changes to the runner.

1. Establish a baseline through the staging Route with a separate load generator. Stagger user starts.
   In stress mode, record latency misses and continue to the next load level.
   Retain the correctness, authorization, error and resource stops. Keep the existing acceptance mode.
2. Compare batched database reads and indexed suggestions against the baseline.
   Test the [planned stack](huron-platform/search.md#engine-choice) with caching disabled, cold and warm.
   Record hit rates, backend calls per action and permission changes during a cache hit.
3. Compare lexical and hybrid search with the same queries, roles and datasets.
   Measure embedding time, indexing delay and relevance separately. Repeat with the embedding service unavailable.
4. Scale the web and API independently. Budget PostgreSQL connections across all workers, including extra pods during rollout.
   Verify OIDC callbacks, existing sessions, logout and edits across replicas and during pod replacement.
   Keep the shared sign-in key in an OpenShift Secret. Isolate Valkey sessions from search cache eviction.
5. Test both search and mixed workloads at 100 and 500 users. Measure browser journeys separately from HTTP requests.
   Report active users, simultaneous requests and throughput separately. Include the sustained load and recovery tests.

Proposed production p95 goals are below 100 ms for suggestions after debounce and 500 ms for full search.
Aim for less than 250 ms for browsing and detail reads, and 500 ms for metadata edits.
Keep unexpected errors below 0.1% per operation. Require zero unauthorized results, lost edits and sessions lost during scaling.
These goals are stricter than the local trial thresholds. Report both sets separately.

## Run the suite

The [runner](../../scripts/performance/__main__.py) uses the current checkout and the installed Python and Node dependencies.
Run all commands from the repository root. Use `plan` to inspect a schedule without starting any processes.

```sh
uv run --offline --no-sync python -m scripts.performance plan
uv run --offline --no-sync pytest tests/unit/test_perf*.py
```

1. Reserve a disposable PostgreSQL 16 server. Use an account that can create databases.
   Set `HURON_PERF_DATABASE_URL` to its maintenance URL, such as `postgresql://bench@127.0.0.1:36727/postgres`.
   Never use an application server. The runner rejects the configured application host and port when they match.
2. Build the web app with `(cd web && npm run build)`. Skip this step for `--surfaces api`.
3. Run a smoke test. Choose a new path for each report. The runner refuses to overwrite a file.

```sh
mkdir -p .local/performance
uv run --offline --no-sync python -m scripts.performance smoke --output .local/performance/smoke.json
```

Each scale gets a fresh database with the current Alembic migrations.
The runner binds a private test issuer, one API worker and the optional web process to unused loopback ports.
It accepts no URL for an existing application. It never reads application records or mounts file storage.
On exit, it stops its processes and drops only the generated database.
After a forced kill, check the disposable server for a remaining `huron_test_*` database.

The smoke test uses 10,000 collections. It checks all roles in sequence before it measures one user.
Each workload has a ten-second user trial and a ten-second trial at one action per second.
Use smoke results to check the runner. Short trials may omit operations and cannot establish capacity.

### Capacity runs

A full run can take days. Use a dedicated deployment and a separate load generator.
Use the same checkout and prebuilt virtual environment on both machines.
Set `--generator-host` to an SSH host alias and `--checkout` to the repository on that host.
SSH must permit loopback forwarding. The control connection carries settings and measurements.
HTTP uses reverse forwards to the private ports, so tunnel overhead contributes to latency.
Without this option the generator runs on the same machine as the API.
For repeatable comparisons, record host limits, database hardware and the SSH setup alongside the report.
Use `--pool` to match the API connection limit. The default is 10.

```sh
uv run --offline --no-sync python -m scripts.performance run \
  --generator-host bench-client --checkout huron \
  --sizes 10000 100000 1000000 --users 1 10 25 50 100 200 500 \
  --surfaces api web --workloads search mixed \
  --warmup 120 --seconds 600 --repeats 3 --seed 1212 \
  --rates 1 2 5 10 20 40 80 --soak --output .local/performance/full.json
```

The example rates are starting points. Select a range that brackets the first target failure.
The runner always starts with one user. Each user pauses two to five seconds between actions.
The mixed workload repeats a ten-action sequence. A separate catalog holds 500 edit targets and one row for conflicts.
The API uses If-Match. The web signs in through OIDC and submits the original form with its version and CSRF token.
Before each trial, the runner measures sign-in and verifies each identity.
At 200 and 500 users it repeats the checks in batches during the trial.

With `--rates`, the runner also schedules actions independently of response time.
It uses the largest requested session pool. It counts missed arrivals when all sessions are busy or the generator falls behind.
A missed arrival fails that rate. With `--soak`, the highest passing rate determines three additional trials.
The same sessions run at 80% for an hour, twice that load for 60 seconds and 80% again for ten minutes.
Compare the recovery interval with the soak. A failed soak cancels the spike.

### Check the report

- `settings` records the schedule. Each trial records the scale, surface, PostgreSQL settings and visible survey counts.
  The fixture reserves one hidden record and 501 edit rows within each total.
  Administrators see all survey catalogs, contributors see two and readers see one.
  The [fixture](../../scripts/performance/data.py) predicts ordered IDs, paths and spelling suggestions independently of Huron.
- `baseline` records the first action of each kind per role, before warmup.
  This measures first use in a running stack. It does not flush operating system or database caches.
  The runner requires one successful write and one HTTP 412 in the separate conflict test.
  A wrong result, order, suggestion or session stops the run.
- `steps` contains each measured interval. Compare p50, p95 and p99 of successful actions by operation and role.
  A later page includes the request for its cursor. An edit includes reading the current version.
  `requests_per_s` counts HTTP responses, including unsuccessful ones. `actions_per_s` counts completed actions.
  `traffic` records peak concurrent requests and payload bytes without headers.
  Check errors, timeouts, incomplete results, active users and missed arrivals separately.
- `resources` groups API calls by route, including web requests to several catalogs.
  Compare cursor and query time, pool waits, visible candidates, ranking time and response bytes.
  Query timing includes network and event loop waits. It excludes transaction control.
  The API records these measurements only inside the benchmark process.
  PostgreSQL statistics can lag, especially on short runs. Check `track_io_timing` before interpreting disk times.
  CPU percentages use one core as 100%. Check generator CPU and memory before interpreting a limit.
- `limits` records the last passing step and the first failure per workload and schedule.
  A result must meet every sampled target in every repeat to advance.
  Review each operation's sample count. An unobserved target has no measurement.
  The runner reports observed resource pressure and leaves the cause open when evidence is insufficient.
  The run stops above 5% errors in a minute or after a minute of continuous lock waits or CPU saturation.
  CPU saturation means at least 95% of one core on a sampled process.
  The report preserves completed intervals on an early stop.

## Local trial on 2026-12-12

This trial checked the runner and identified slow operations. It cannot establish capacity.
The generator, API and web server shared an eight-core Mac with 8 GiB of memory.
The API used one worker and ten connections to a disposable PostgreSQL 16 server.
The checkout included local changes on top of `31b2c5aa`.

Seed 1212 generated 10,000 collections. Administrators could search 8,550 published survey records.
Contributors could search 4,275 and readers could search 2,137.
Each interval had three seconds of warmup and one 20-second measurement.
The table shows latency per completed action. One action can send several HTTP requests.

| Surface | Workload | Load | Actions | p50 (ms) | p95 (ms) | p99 (ms) | HTTP responses/s |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| API | Search | 1 user | 5 | 702 | 760 | 760 | 0.30 |
| API | Search | 10 users | 59 | 247 | 642 | 665 | 3.15 |
| API | Mixed | 1 user | 6 | 36 | 571 | 571 | 0.40 |
| API | Mixed | 10 users | 60 | 47 | 644 | 1,082 | 3.40 |
| Web | Search | 1 user | 5 | 695 | 1,553 | 1,553 | 0.25 |
| Web | Mixed | 1 user | 6 | 287 | 1,845 | 1,845 | 0.40 |
| API | Search | 1 action/s | 20 | 343 | 705 | 849 | 1.10 |
| API | Mixed | 1 action/s | 20 | 42 | 824 | 1,227 | 1.15 |
| Web | Search | 1 action/s | 20 | 431 | 1,109 | 1,252 | 1.00 |
| Web | Mixed | 1 action/s | 20 | 372 | 904 | 1,291 | 1.20 |

The first web preflight returned HTTP 503 on a catalog label search. The runner stopped.
The web trial used a fresh database for the repeat. Both surfaces passed all role and ordering checks in the table.
Each write race returned one success and one intentional 412.
The measured intervals had no errors, timeouts, incomplete pages or missed arrivals.

- At ten users, API suggestion p95 ranged from 327 to 459 ms across three search cases.
  Each case had only three to five samples. All three exceeded the 250 ms target.
  In the mixed trial, a second page took 1,082 ms including the cursor request.
- In the ten-user search trial, 57 organization searches ranked 260,836 candidates in total.
  Cumulative query time was 11.83 s, ranking took 2.50 s and pool waits took 1.42 ms.
  The API averaged 32% of one core and reached 62 MiB of resident memory.
  No sample showed a database lock wait. These observations do not establish the limiting resource.
- Both web workloads exceeded the search target at one user. The runner skipped the ten-user web steps.
  Fixed-rate trials used ten sessions. The 20 web search actions sent 63 internal API requests.

To reproduce the short trial, use the isolated setup above and new report paths.

```sh
uv run --offline --no-sync python -m scripts.performance run \
  --sizes 10000 --users 1 10 --warmup 3 --seconds 20 --repeats 1 --rates 1 \
  --output .local/performance/sample.json
uv run --offline --no-sync python -m scripts.performance run --surfaces web \
  --sizes 10000 --users 1 10 --warmup 3 --seconds 20 --repeats 1 --rates 1 \
  --output .local/performance/web.json
```

The 100,000 and 1,000,000 scales, 25 to 500 users, separate generator and endurance tests still need dedicated infrastructure.
Repeat each candidate three times there before publishing a capacity figure.
