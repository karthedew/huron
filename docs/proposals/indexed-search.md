# Indexed discovery

## Operations

Use `GET /api/v1/search` for a ranked page of up to 25 objects.
Use `GET /api/v1/search/suggestions?org=helio&q=solar&limit=5` for completion.
Both operations require the usual bearer token.
The [search guide](../concepts/search.md) describes the separate exact-text collection search.

The API resolves the caller's current grants and searches the index in one read-only, repeatable-read transaction.
The scope includes an organization, permitted catalog IDs and the subset where the caller can see drafts.
Organization-wide and platform roles can cover all catalogs in the selected organization.
SQL applies these restrictions, object type, schema usage and exact label filters before ranking or spelling correction.
A label filter selects collections and local asset descriptions. A catalog filter excludes schema records.
A schema usage filter includes descriptions whose mapping uses that version.
Use `type=asset` to select descriptions. Each hit includes the asset ID, `asset_kind` and `level`.
The search includes top-level text fields, keyword strings, label values and the local reference.
A collection description requires a current settled source. Native descriptions require the original namespace binding revision.
Relationship reads check both endpoints separately.

Use `facets=true` for counts by kind across the entire filtered result, before paging.
The server omits kinds without visible matches. Counting adds a query in the same database snapshot.
Changing a grant or reverting a matching field can invalidate an earlier cursor.

### Matching and pages

PostgreSQL maintains a compact projection in `huron.search_documents`.
B-tree indexes support exact paths, name and title prefixes, catalog paths and schema references.
GIN indexes cover heading words, full search words, label containment and spelling trigrams.
Published and draft full-text matches use separate partial indexes.
When drafts are visible, the provider can inspect the next 512 visible rows in path order for heading matches.
It accepts this shortcut only if the matches fill the remaining page and lookahead.
Otherwise the full query ranks all matches, including descriptions.
The fields use Unicode NFKC normalization. PostgreSQL uses lowercase with additional mappings for sharp S and final sigma.
Use a UTF-8 database with Unicode character classification. The memory provider uses Python case folding.
Check locale-specific characters against the production PostgreSQL locale.

An exact path wins. Name or title prefixes follow.
Then come matches on all word prefixes in the path, title or keywords.
Matches that require the description come last.
Words can occur in any order. A blank query browses matching objects.
The vector of words stores the first 256 characters of each word.
A field over 65,536 characters uses a secondary check on its normalized words.
This preserves matches on unusually long fields at extra read cost.
The API returns at most 200 characters of title and 300 of description.

Full search reads at most one lookahead row.
The keyset order is rank, path, kind and ID.
A cursor binds the actor, effective scope, inputs, ranking settings and visible revision tokens.
Each affected catalog and schema scope has revision tokens. Draft changes have separate tokens.
The cursor does not require a list of every object.
A change to the selected model, query vector or visible ranking data can invalidate a page.
Restart the search if a cursor expires.

If a single word of 3 to 48 characters has no hits, spelling correction can suggest one visible word.
The trigram query selects at most 64 published headings and 64 permitted draft headings.
Set `search.fuzzy` to `false` to disable this step.
The default is `true`.

Completion searches only paths, names and titles. It excludes all drafts.
It returns up to five hits with empty excerpts, no cursor and no spelling hint.
It skips revision lookup, semantic search and spelling work.
The web client cancels the previous request when the user changes the input.
An HTTP disconnect cancels the pending API lookup and releases its connection.
The API caches neither result pages nor permissions.

## Install and maintain the index

1. Reserve a maintenance window. Take and verify a database backup.
2. Rehearse the upgrade on a restored copy. Allow space for the projection, jobs, indexes, temporary files and WAL.
3. Make `pg_trgm` available in the database. Revision `0006_indexed_discovery` creates the extension if necessary.
   A database administrator can install it first if the migration role lacks that permission.
4. Stop writers and apply the normal Alembic upgrade.
   Revision `0006_indexed_discovery` installs triggers before it copies existing records.
   Revision `0012_asset_search` locks the source tables against writes and copies existing records before it installs the new triggers.
   A failure rolls the transaction back.
5. Check that the projection counts by kind match the source tables.
   Compare asset documents with `huron.asset_projection` after migration or rebuild.
   The `huron.assets` table can retain historical records after parent deletion.
   Check that each active or incomplete collection has one job with the same version.
   Start the API and verify a path, a label, a denied catalog and a draft as different users.

Revision `0012_asset_search` adds the asset and collection projections.
Grant the runtime and indexer read access to `huron.asset_search`, `huron.collection_search`, `huron.asset_projection` and `huron.collection_projection`.
The indexer also needs `SELECT` on `huron.assets` to identify the catalogs to lock.
Permit reads, inserts, updates and deletes on `huron.search_pending`. Preserve the existing grants on search tables.
Keep all triggers active on writes. Use the application for updates.
Independent invalidation triggers mark changed IDs before projection. Only a successful projection or repair can clear those IDs.
A query replaces each pending row with its current source before filtering, ranking and counting.
This includes a newly matching record that has no index row.
If you bypass invalidation or truncate a table, stop searches and restore a verified backup.
Check source and projection consistency before reopening traffic. A rebuild alone cannot certify that recovery.
Do not truncate source tables or modify the projections directly.
The API database role needs access to the projection tables and trigger functions.
After a bulk import, run `ANALYZE huron.search_documents` and `ANALYZE huron.search_jobs`.
Monitor autovacuum and index growth. Concurrent changes in one catalog share a revision row.
Measure write latency under the expected import load.

To roll back the schema, stop the API and workers and reverse later migrations first.
A downgrade from `0012_asset_search` to `0011_provision_requests` restores collection indexing and removes the asset projection.
Keep the API and worker versions compatible with the database revision.
Earlier migrations can have their own rollback restrictions.
A later upgrade rebuilds derived data.

## Optional semantic search

The default `search.ranking` is `lexical`. This mode needs neither pgvector nor an embedding service.
PostgreSQL still records durable work for a future backfill.
To enable hybrid ranking, install pgvector on the database server and run
`CREATE EXTENSION IF NOT EXISTS vector` in the Huron database.
Set the same `search` object in the API and worker configuration.
The example shows the defaults for numeric settings.

```yaml
search:
  ranking: hybrid
  fuzzy: true
  endpoint: https://embeddings.internal.example/embed
  model: science-v1
  dimensions: 384
  timeout_seconds: 0.25
  min_similarity: 0.5
  rrf_k: 60
```

The equivalent environment variable is `HURON_SEARCH` with a JSON object.
Choose an approved internal endpoint. Restrict egress to that service and use encrypted transport.
Use network policy or a service mesh for access control.
The client sends no API token, cookies or service credentials. It does not follow redirects.
Keep credentials out of URLs, query text and searchable metadata.
The service receives a JSON POST body with a versioned `model` and one string in `input`.
It must return the same `model` and a nonzero array of finite numbers in `embedding`.
Huron checks the dimension, limits the response to 1 MiB and normalizes each vector.

The worker embeds the identifier and selected strings from published collection metadata.

| Field | Limit in characters |
| --- | ---: |
| Title | 512 |
| Description | 4,096 |
| Keywords | 1,024 across the first 64 entries |
| Instrument | 256 |
| Mission | 256 |

No other metadata fields, labels, grants, file contents or drafts enter the embedding input.
Full search sends the caller's text for searches that can return collections.
If enabled, the cache stores query vectors under a digest of endpoint, model, dimension and exact text.
The vector does not contain authorization decisions. Every search checks permissions again.
Protect the cache and embeddings as sensitive data.

### Background work and recovery

Start one or more workers with the API database settings.

```sh
python -m huron.applications.indexer
```

Each worker uses one database connection.
A metadata transaction replaces the collection's job and invalidates the previous vector.
Deletion removes the job. Drafts have no job.
A worker claims one row with `SKIP LOCKED` and releases the lock before inference.
A unique lease expires after 60 seconds. Retry delays double up to five minutes.
Completion checks the source version, state and lease again.
A stale result cannot overwrite a replacement.
A worker can stop and restart without losing pending work.

For a model or preprocessing change, choose a new model name.
Stop the old workers. Configure the new version and dimension on every API and worker.
Run the following command once, then start the new workers.

```sh
python -m huron.applications.indexer --reindex
```

Both ranking modes rebuild collection and asset search rows in batches of 500.
Lexical mode needs no embedding provider or vector extension.
Hybrid mode also requeues published collections and clears their old vectors and leases.
The worker repairs pending search rows when there is no available embedding job.
You can repeat the command after interruption. Check that `huron.search_pending` empties after writers stop.
The initial migration already queues existing records.
A first installation can start workers directly.
Monitor pending jobs, oldest job age, embedding latency and errors.
With `HURON_METRICS_TOKEN` set, each worker serves authenticated `GET /metrics` on port 9090.
Use the token as a bearer credential and restrict that port to monitoring.

### Ranking and failure behavior

The API checks access to the organization and selected catalog before it requests a query vector.
It releases the database connection during inference and checks permissions again when it retrieves matches.
If inference fails or pgvector is absent, the API uses lexical ranking.
A missing, stale or incompatible document vector contributes no semantic score.
An operator can restore lexical-only operation by setting `ranking` to `lexical` and stopping workers.

PostgreSQL filters compatible, visible collections before exact cosine comparison.
At most 100 neighbors at or above `min_similarity` contribute to ranking.
Reciprocal rank fusion adds `1 / (rrf_k + position)` for each list that contains the object.
Positions start at one. The exact path always wins. Path, kind and ID break ties.
Embedding storage uses PostgreSQL `real[]` so lexical installations need no vector type.
Hybrid queries convert compatible arrays to pgvector for distance calculation.
Exact comparison costs increase with the number of visible vectors and their dimension.
Measure hybrid latency separately before enabling it for broad scopes.

## Reproduce the relevance check

Use an isolated PostgreSQL server with pgvector and the performance harness marker.
Set `HURON_PERF_DATABASE_URL` for that disposable server. The command creates and drops a scratch database.

```sh
uv run --offline --no-sync python -m scripts.performance.relevance --output .local/performance/relevance.json
```

The default fixture assigns deterministic topic vectors to scientific terms.
Its 30 judgments cover exact paths, lexical queries and related concepts without shared words.
Each query has one relevant collection. Precision divides by five even when fewer hits exist.
The report includes recall, precision, reciprocal rank, exact accuracy, semantic success, unauthorized hits and latency.
It also records indexing delay during concurrent reads and a metadata update.
Pass `--search-config` with a path to a JSON search object to evaluate an approved internal model.
The fixture tests retrieval mechanics. Assess a production model on expert judgments before deployment.

The separate neighbor comparison uses 10,000 synthetic 32-dimensional vectors and 20 queries per visibility level.
It excludes drafts and compares HNSW with exhaustive cosine ranking.
In a local PostgreSQL 16.14 and pgvector 0.8.2 run, HNSW recall at five was 0.09, 0.72 and 1.00.
Those values correspond to 1%, 10% and 100% catalog visibility with `ef_search=40`.
A global approximate index can miss permitted neighbors when other catalogs dominate the candidate set.
Production uses exact comparison inside the authorized set.
