# Browse query measurements

The 25-row collection page needed 112 PostgreSQL statements before batching.
Four lookups per row, including the lookahead row, accounted for 104 of them.
The same direct read now needs five statements with the fixture's catalog grant.
The [query budget tests](../../tests/contract/test_query_budgets.py) cover a full page at every level and 27 individual grants.

## Local trial, 12 December 2026

These are serial domain calls on the local eight-core Mac with 8 GiB of RAM.
One Python process used a pool of one and a fresh database on a disposable PostgreSQL 16.14 server.
The server used 128 MiB of shared buffers, 4 MiB of work memory and 100 maximum connections.
Each run used 10,000 synthetic collections, seed 1212 and no shared cache.
The catalog listing used the survey administrator. The other operations used a reader.

The runner warmed each operation once and measured 20 more calls with no think time or rate target.
It excluded HTTP, login, the web and the time to generate query plans.
Every measured call matched the corresponding first result. No call failed.
These timings do not establish sustainable load or a limiting resource.
The short samples make p99 the maximum observed value.

All three runs used a dirty checkout at `f9c716d`. The original application supplied the baseline.
The second run included batched projections, counts, authorization scope lookups and the browse indexes.
The final run also fetched assignments and catalog owners together.
The server was seeding a separate million-row database during the final run.
That run had higher tail latency on several operations, including a slower detail read than the baseline.
Repeat the test on idle infrastructure before attributing those differences to the code.

Each timing is p50 / p95 / p99 in milliseconds. The SQL column gives statement counts in the same three stages.

| Read | SQL | Baseline | Batched | Combined grants during seeding |
| --- | --- | --- | --- | --- |
| Organizations | 11 → 5 → 3 | 3.58 / 5.04 / 5.24 | 2.42 / 3.70 / 3.81 | 2.51 / 2.71 / 3.28 |
| Survey catalogs | 22 → 6 → 4 | 6.59 / 7.29 / 7.80 | 2.18 / 2.66 / 2.85 | 2.10 / 3.18 / 3.29 |
| Root namespaces | 13 → 6 → 4 | 4.18 / 4.51 / 4.88 | 2.48 / 2.59 / 2.63 | 2.26 / 5.67 / 5.93 |
| Namespace detail | 13 → 6 → 4 | 5.04 / 5.76 / 6.17 | 2.71 / 2.99 / 3.30 | 2.37 / 2.97 / 6.46 |
| Collection list | 112 → 7 → 5 | 29.65 / 33.51 / 38.84 | 3.04 / 3.33 / 3.72 | 2.60 / 3.63 / 3.80 |
| Collection detail | 10 → 6 → 4 | 3.33 / 3.48 / 3.54 | 2.38 / 2.50 / 2.55 | 2.49 / 12.67 / 23.86 |
| Catalog text search | 111 → 6 → 4 | 29.85 / 32.99 / 41.03 | 2.79 / 2.98 / 3.00 | 9.71 / 14.10 / 15.46 |
| Catalog text and two labels | 111 → 6 → 4 | 30.07 / 32.06 / 32.09 | 2.80 / 3.09 / 3.13 | 3.34 / 4.22 / 4.96 |

## Plans and index choices

The runner repeated each distinct SQL statement once with `EXPLAIN (ANALYZE, BUFFERS)` in a read-only transaction.
The following buffer counts are shared hits for individual selectors. Each selector had zero shared reads in this warm sample.

| Selector | Before | After | Observed effect |
| --- | ---: | ---: | --- |
| Collections in one namespace | 122 | 4 | The C-collated browse index removed a bitmap heap scan and sort. |
| Common text in one catalog | 269 | 4 | The catalog and identifier index skipped other catalogs. |
| Common text with two labels | 279 | 13 | The same index supplied ordered candidates. |
| Reader namespace counts | 123 + 122 | 124 | One query included visible counts, organization and directory status. |

The new collection projection joins the selected IDs in their page order. Its plan added 27 shared hits for 25 rows.
It reads schema references and directory state without their documents or ancestry.
The default name index includes state so the explorer can request names without transferring metadata.
The original unique constraints still enforce sibling and identifier uniqueness.
The new namespace index replaces its shorter catalog and parent prefix.
Keep the separate parent index for child counts and the metadata GIN index for selective label filters.
The small catalog and organization tables used sequential scans. This sample did not justify more indexes there.
Counts still depend on the number of children. Rare substring searches can still scan the selected catalog.
Recheck plans and index maintenance cost on a representative write workload.

## Repeat the measurements

Use the [isolated server setup](performance-tests.md#run-the-suite). Run from the repository root.
Select a new output file for each run.

```sh
uv run --offline --no-sync python -m scripts.performance.query_plans \
  --size 10000 --seed 1212 --samples 20 --output .local/performance/browse-repeat.json
```

For a baseline, use the original application with the current performance scripts and `tests/support/queries.py`.
Each report includes warmup time, timed duration by operation, statement counts and JSON execution plans.
The original local evidence is in `.local/performance/browse-before.json`, `browse-after.json` and `browse-final.json`.
These ignored files contain only synthetic test data.
