# Finding data in Huron

[Design proposal](README.md) · [Console](console.md) · [Deployment](deployment.md)

The [implemented search](../../concepts/search.md) ranks authorized results for one organization.
Use `huron find` or **Search all object types**. The toolbar suggests up to five matches.
The existing collection search remains available. Huron uses no external search engine.

**Decision, 12 December 2026.** Keep one search experience across the CLI and web.
The [planned stack](#engine-choice) uses PostgreSQL, pg_trgm, pgvector and Valkey.
Defer Apache Solr and Neon. The current application does not require these extensions or cache services.

## Two ways to use one search

**Quick search** answers “Where is it?” The header always shows a field labeled **Search Heliophysics** or the current organization.
Click it or press ⌘K or Ctrl+K. With an empty query, show authorized recent destinations and **Browse catalogs**.
Use [shadcn-svelte Command](https://www.shadcn-svelte.com/docs/components/command) for grouped, keyboard-accessible suggestions.
Include a type, human title and distinguishing path. Preserve the server's order. Avoid a second client-side filter.
Separate navigation actions from data matches. A selection can open a form, never submit a change.

After two characters, wait 240 ms and request up to five suggestions. Cancel stale requests and discard late responses.
Arrow keys select a suggestion. Enter opens an explicitly selected result or submits the text. Escape closes the list and restores focus.
Offer **See all results** and a normal GET form for a one-letter query or a browser without scripts.

**Full search** answers “Which one should I use?” Keep the search text visible at `/search`.
Default to the current organization. Offer **All my organizations** explicitly.
Use a searchable [Combobox](https://www.shadcn-svelte.com/docs/components/combobox) for catalog and namespace.
Place type and catalog filters first. Put state, schema and exact labels under **More filters**.
Show applied filters as removable chips. Hide irrelevant choices, including disabled modules.

```text
Search Heliophysics     [ solar wind                                  ]  Search
                        [Collections ×]  [Sun ×]  More filters     Clear filters

Solar wind measurements                                         Active
Sun / Parker Solar Probe / Fields / run041
Proton velocity and density from solar wind observations.
Instrument  SWEAP                                    View files

Solar wind reference series                                     Incomplete
Sun / Reference / monthly
Monthly solar wind averages. One metadata field needs attention.
```

Show why each row matched, with plain-text highlights and a stable link. Show full paths on demand and allow copying the exact identifier.
Keep reader actions distinct from **Copy relative path** for writers.
Preserve scope, text, filters and paging in the URL. Back restores results, focus and scroll position.
A filter change starts at page one. Announce result updates without moving focus.
For no matches, offer to clear the narrowest filter or search more visible catalogs. Never silently widen scope.

## The search contract

Keep the authenticated `GET /api/v1/search` endpoint for ranked organization search.
The [existing collection search](../../concepts/search.md#collection-search) also supports per-catalog queries sorted by identifier.
Keep the catalog endpoint stable for CLI clients.

```http
GET /api/v1/search?org=helio&q=solar+wind&type=collection&label=instrument%3DSWEAP&limit=25
```

- Search catalogs, namespaces, collections, schema versions and enabled Icechunk registrations. Exclude raw file contents, credentials, grant lists and arbitrary private properties.
  Return typed IDs, scope, title, path, short excerpt, match reason, state and allowed links. Build routes locally from trusted types.
- Scope the candidate set by module, organization, catalog, role and draft visibility before computing results, suggestions, snippets or filter counts.
  Recheck recent links and each page. Never send unauthorized candidates to the browser. Exclude drafts by default.
  Offer **Include drafts** only to authorized users and check each catalog independently.
- Keep an exact identifier lookup alongside token search. Rank exact paths first, then names and title prefixes, then matching words in titles, keywords and descriptions.
  Require all words across those fields. Normalize separators for words and preserve the original identifier.
  Keep exact labels case-sensitive. Try a bounded typo suggestion on weak matches. Show corrections as choices.
- Return up to 25 results and a cursor bound to the query, scope, actor, order and source versions.
  Sort ties by canonical path, type and stable ID. Reject stale cursors after access changes and repeat authorization.
  Keep current bounds of 200 code points per query, ten labels and 100 code points per label key or value.
- Show **Icechunk unavailable · Retry** alongside usable Raw results if that source fails.
  Omit uncertain hits and counts. A failed search must never resemble a successful empty result.

## Engine choice

| Component | Purpose | Planned use |
| --- | --- | --- |
| [PostgreSQL full-text search](https://www.postgresql.org/docs/16/textsearch-controls.html) | Match words and rank results | Index exact paths, name prefixes and searchable terms. Apply current visibility rules before selecting a page. |
| [pg_trgm](https://www.postgresql.org/docs/16/pgtrgm.html) | Match similar spellings | Offer corrections from visible vocabulary. |
| [pgvector](https://github.com/pgvector/pgvector#hybrid-search) | Find collections by meaning | Combine semantic and lexical results for full search. Keep exact identifiers first and structured filters mandatory. |
| [Valkey](https://valkey.io/) | Share data across replicas | Keep disposable API and search caches separate from web sessions. |
| [Apache Ossie](https://ossie.apache.org/) (incubating) | Exchanges semantic models describing datasets, fields, dimensions, metrics and relationships | Optional source of reviewed vocabulary. Huron still needs a search engine to retrieve results. |

**Example.** A team describes `V_SW` as “solar wind speed” in a shared model.
A curator maps that field to an exact schema version and applicable collections.
Index the approved description as a lower-weight match. Show **Matched field · V_SW**.
Require scope, provenance, model version and review for imported mappings. Remove obsolete mappings on update.
Start with curated keywords when no shared model exists. A Raw collection need not represent a relational table.

**Index ownership.** Maintain a small search document per resource in the same transaction as local changes.
Join live grants and current resource state. For Polaris, refresh safe metadata on a schedule and after registration changes.
Validate remote visibility and freshness before disclosure. Omit remote counts that cannot be verified.
Bound parallel checks to four per request under a single deadline. Refill rejected candidates only within that budget.
If verification times out, mark the source partial. Restart paging if the set of available sources changes.
Keep the index rebuildable. Store no bearer tokens or file bytes.

**Suggestions.** Use an indexed query for the five best visible matches.
Skip embeddings, spelling corrections and pagination fingerprints while the user types.

**Semantic search.** Write an indexing event in the same transaction as a metadata change.
An internal worker embeds approved metadata fields. Track the resource version and model version.
Discard late results for deleted or superseded records. Use lexical results while embeddings are pending or unavailable.
Recheck current visibility and versions before returning any hit, count or suggestion.

**Shared caching.** Cache immutable schema versions and frequently requested catalog information first.
For search, key entries by organization, effective access, draft visibility, query, filters, page and ranking model.
Invalidate on relevant data or access changes. Recheck permissions on every request, including cache hits.
If the cache fails, read from PostgreSQL. Never treat a missing session as proof of identity.

## Search acceptance cases

| Input or event | Expected behavior |
| --- | --- |
| `sun.psp.fields.run042` | The exact visible object comes first with drafts included. A reader gets no draft hint. |
| `wind solar` or `solar wind` | Both find “Solar wind measurements.” Excerpts make the match clear. |
| `solra` | Offer “solar” only from visible vocabulary, when similarity supports it. |
| Matching object in catalog 51 | It appears in the same ranked result set. No per-catalog cutoff. |
| A grant disappears between pages | No stale title, suggestion, snippet, count or download on the next request. |
| Two identical names, different organizations | Scope and path distinguish both. Back restores the previous page. |
| A slow response arrives after a newer query | Keep the newer results and focus. |

Measure on realistic data, with concurrent writes and both common and rare terms.
Use the [performance plan](../performance-tests.md#report) for baseline thresholds and [OpenShift goals](../performance-tests.md#openshift-validation) for release testing.
For 30 representative queries, aim for the expected object in the first five results at least 90% of the time.
Require exact permitted identifiers first and zero unauthorized results. Compare lexical and hybrid results on the same queries.
