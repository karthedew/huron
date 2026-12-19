# Contribute to Huron

Why does the same search return a draft for a Contributor and no results for a Reader?
Follow one request through Huron, then add a test that protects this rule.
You can run the example without Docker, PostgreSQL or a Huron account.

[Explore the Python and web dependency maps](/docs/maps/#code) to see which modules work together.

## Start with a local test

Use Python 3.12 and `uv`. Run the commands from the root of your checkout.
On a new checkout, run `uv sync --locked` once to prepare the Python environment.

```bash
uv run --offline --no-sync pytest -q \
  tests/unit/cli/test_navigation.py \
  tests/unit/api/test_collection_routes.py \
  tests/unit/lake/test_collections.py -k search
```

The tests run the CLI, the API and the catalog rules against an in-memory store.
Expect all selected tests to pass. Pytest excludes unrelated tests with the `-k search` filter.
Use `make test` to run the whole unit suite.

## Trace a collection search

Follow the path of `datalake --catalog heliophysics search --state draft` in the code.
This command asks for drafts in one catalog. You can trace it without signing in.
The [ranked search](concepts/search.md#search-all-objects) in `datalake find` takes a separate route through `GET /api/v1/search`.

The Python paths below start at [`src/huron/`](../src/huron/).

1. **CLI.** In `applications/cli/commands/explore.py`, `search` sends `state=draft` to
   `GET /api/v1/catalogs/heliophysics/search`. The CLI follows each page until the API returns no cursor.
2. **API.** In `applications/api/routes/v1/endpoints/collections.py`, `search_collections`
   converts the query parameters to a `Search` value. It passes this value and the signed-in user to the lake.
3. **Access.** In `core/lake/browse.py`, `CatalogBrowse.open` checks the user's catalog grants.
   Users with the `COLLECTION_CREATE` privilege can see drafts.
4. **Filtering.** In `core/lake/collections/lifecycle.py`, `Collections.search` keeps only the requested states that the user can see.
   For a Reader who requests only drafts, no states remain.
5. **Storage.** The lake calls `CollectionStore.search` through the interface in `core/lake/collections/ports.py`.
   The adapters in `core/metastore/collections/` implement this interface in `memory.py` and `postgres.py`.
   Both return matching records in identifier order.

For the equivalent web request, start at [`web/src/lib/server/catalog-search.ts`](../web/src/lib/server/catalog-search.ts).
The SvelteKit server calls the same endpoint for a single catalog with **Exact text and state filters**.
The API enforces access even if a client sends a filter that the page hides.

<figure class="architecture-components system-map">
  <a href="/docs/maps/#code">
    <img loading="lazy" src="../web/docs-site/public/diagrams/atlas-web.png" width="1280" height="1280" alt="Web dependencies connect catalog routes and search to the API client and shared server modules." />
  </a>
  <figcaption>Find Web API client near the top of the circle. <a href="/docs/maps/#code">Compare these imports with the Python dependencies.</a></figcaption>
</figure>

Archify groups the JavaScript and TypeScript files by module. The curves show imports, including imports from tests.
The map omits Svelte templates and some framework imports.

## Add a regression test

Open [`tests/unit/api/test_collection_routes.py`](../tests/unit/api/test_collection_routes.py). Find `test_search`.
The test creates an active collection named `alpha` and a draft named `beta`.
It checks that a Contributor finds `beta` with `state=draft`.
Add these lines inside the test after that assertion. The variable `erin` holds the headers for a Reader.

```python
hidden = await c.get("/api/v1/catalogs/heliophysics/search?state=draft", headers=erin)
assert hidden.status_code == 200
assert hidden.json()["items"] == []
```

Run the test again.

```bash
uv run --offline --no-sync pytest -q tests/unit/api/test_collection_routes.py::test_search
```

Expect one passing test. HTTP 200 means a Reader can search the catalog.
The empty list shows that the filter exposes no drafts and returns no active collections.

## Choose where to make a change

Read the [dependency rules](architecture.md#dependency-rules) and the relevant sections of [`IMPLEMENTATION_PLAN.md`](../IMPLEMENTATION_PLAN.md) (3–9).
See [`AGENTS.md`](../AGENTS.md) for repository conventions.

- **CLI.** Edit the verb in `src/huron/applications/cli/commands/`. Check its output and exit codes in `tests/unit/cli/`.
  After a change to command help, run `uv run python scripts/cli_reference.py`. Include the generated reference in your change.
- **API.** Keep request and response models at the API boundary.
  After an API contract change, run `make openapi`, then `npm --prefix web run generate:api`.
  Review both `docs/openapi.json` and `web/src/lib/api/openapi.ts`.
- **Catalog rules.** Put shared behavior in `src/huron/core/lake/`. Pass dependencies to the operation's constructor.
  Test successes, errors, empty inputs and boundaries with the memory store.
- **Storage.** Add a case to [`tests/contract/suite.py`](../tests/contract/suite.py) for a change to the store interface.
  The same tests run against both adapters. Put database migrations in `migrations/versions/`.
- **Web.** Read the relevant amendments in [`docs/web-design.md`](web-design.md).
  Keep tokens on the SvelteKit server. Put component tests beside the component and browser tests in `web/e2e/`.
- **Documentation.** Edit guides in `docs/`. Register new guides in `web/docs-site/scripts/sync.mjs`.
  Follow [`web/docs-site/README.md`](../web/docs-site/README.md) for the site build. The build replaces generated copies.

## Check the change

**Python.** Run `make gate` for static checks, unit tests, contract tests and coverage.
Run `make test-integration` separately.
Both commands use PostgreSQL 18. By default, the tests start a disposable `postgres:18` container.
To use a dedicated test server instead, set `HURON_TEST_DATABASE_URL` to its PostgreSQL URL.
The test role must have permission to create databases.
The tests check the server version before they create a database or run migrations.

The server must provide `pg_trgm` for lexical search.
Run `uv run python scripts/check_schema_map.py` to check the migrations and see both versions.
Run `uv run pytest -rs tests/contract/test_indexing.py` to see whether pytest skipped the optional `pgvector` test for semantic search.

**Web.** Use Node 26. Follow the setup in [`web/README.md`](../web/README.md#setup) for the packages and Chromium.
Run `npm run docs:install` once in `web/` for the documentation packages.
Stop any local development stack that uses the [browser test ports](../web/README.md) before you run the tests.

```bash
cd web
npm run check
npm test
npm run lint
npm run build
npm run test:e2e
```

**Documentation.** From the repository root, check the prose, relative links and final site.
Preview the site with `npm --prefix web run docs:dev` at <http://localhost:4321/docs/>.

```bash
uv run python scripts/ste_check.py
make docs-check
npm --prefix web/docs-site test
npm --prefix web run docs:build
```

## Open a pull request

Describe the problem, the expected behavior and how to reproduce it.
Link the related issue if one exists. List the checks you ran and any checks you skipped.
For visible changes, include light and dark screenshots at phone, tablet and desktop widths.
Call attention to changes in permissions, API compatibility or migrations.
