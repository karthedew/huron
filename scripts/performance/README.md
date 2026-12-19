# Measure pgvector search and Valkey reads

Use this check to compare two revisions on the same host.
For application load and browser trials, see [performance tests](../../docs/proposals/performance-tests.md).

1. Start a disposable PostgreSQL 18 server with `pg_trgm` and `vector` available.
   Pass `-c cluster_name=huron-perf-disposable` to PostgreSQL.
   Give the test role permission to create databases and install both extensions.
2. Start a separate disposable Valkey primary on IPv4 loopback.
   Keep it separate from application caches and web sessions.
3. Set `HURON_PERF_DATABASE_URL` to the test maintenance URL ending in `/postgres`.
   Set `HURON_PERF_VALKEY_URL` to the test primary, for example `redis://127.0.0.1:16379`.
   Supply credentials through the environment.
4. Run the command from the repository root. Choose a new output path for each run.

```sh
mkdir -p .local/performance
uv run --offline --no-sync python -m scripts.performance.hybrid \
  --size 10000 --samples 60 --output .local/performance/hybrid.json
```

The runner checks the database marker, creates a fresh database and drops it on exit.
Valkey keys use a random namespace and expire after five minutes. The runner never flushes a server.
Stop both test servers after the comparison.

## Read the measurements

- `search` measures serial calls through Huron discovery and the Valkey cache for query embeddings.
  Each role makes one initial call before the timed series.
  The fixture gives all indexed collections the same 384-dimensional vector.
  This forces distance ties, including hidden matches that sort before a reader's first result.
  The runner checks every page against the fixture's visible paths and expects one embedding request across both roles.
- `temp_written_blocks` and `temp_read_blocks` come from a separate replay with `EXPLAIN ANALYZE`.
  Compare these counts with the same `work_mem`, dataset size and extension versions.
- `valkey` measures warm batches of one read, 16 reads of one key and 16 reads of distinct keys.
  Compare `gets_per_batch` with `requests_per_batch`.
  Different keys can share a lock, so repeat trials before comparing small changes in latency.
- Times use milliseconds. Record the Valkey version, host load and available memory with each report.
  This synthetic trial excludes real model inference and HTTP requests to Huron.
  Use the load tests to estimate deployment capacity.
