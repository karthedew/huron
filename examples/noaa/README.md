# NOAA Planetary K-index in Huron

The example catalogs NOAA geomagnetic observations under `noaa` → `planetary`. Each record describes
a quarterly or rolling product. It includes scientific metadata and a link to the source.

On a running development stack, use `make demo-noaa`. It signs a separate CLI in as `admin`,
fetches the example data into a local cache and catalogs the products. `NOAA_RAW=<directory>`
uses an existing `manifest.json`. A second run with the same metadata makes no changes.

## The data

The source is the NOAA Space Weather Prediction Center (SWPC). All values are SWPC's preliminary
estimates, not the definitive Kp that GFZ Potsdam publishes later.

| Product | Source | What it holds |
| --- | --- | --- |
| Daily Geomagnetic Data (DGD), one file per quarter | `ftp.swpc.noaa.gov/pub/indices/old_indices/<YYYY>Q<n>_DGD.txt` | One row per UT day. Each row has the daily A index and the eight 3-hourly K indices for three sets: Fredericksburg, College and the estimated planetary index (Kp). Missing values are `-1`. |
| Planetary K-index snapshot | `https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json` | Roughly the last seven days of 3-hourly Kp, with `a_running` and `station_count`. `time_tag` is the start of each 3-hour interval. |

The DGD column layout is described in NOAA's own README,
`ftp://ftp.swpc.noaa.gov/pub/indices/old_indices/README`. `fetch.py` downloads it too, but it is
not loaded into a collection. Each DGD collection records its URL as `source.documentation`.

The current quarter (2026Q4 as of 2026-10-31) is reissued every day, and its last day can be
incomplete. The JSON product is a rolling window, so each retrieval is kept as its own dated file
(`noaa-planetary-k-index-<YYYY-MM-DD>.json`).

## Layout in Huron

```text
planetary                                    catalog (org noaa), "Planetary K-index"
└── k-index/                                 namespace, no collections
    ├── quarterly/                           namespace, collections allowed
    │   ├── planetary.k-index.quarterly.2025-q4    2025Q4_DGD.txt
    │   ├── planetary.k-index.quarterly.2026-q1    2026Q1_DGD.txt
    │   ├── planetary.k-index.quarterly.2026-q2    2026Q2_DGD.txt
    │   ├── planetary.k-index.quarterly.2026-q3    2026Q3_DGD.txt
    │   └── planetary.k-index.quarterly.2026-q4    2026Q4_DGD.txt (current quarter)
    └── snapshots/                           namespace, collections allowed
        └── planetary.k-index.snapshots.3-hour     noaa-planetary-k-index-<date>.json, one per retrieval
```

Nobody is granted a role on the catalog itself. `huron.dev.yaml` declares `noaa` with
`groups.reader: [noaa-readers]` (and `groups.org_admin: [noaa-org-admins]`), and every catalog of
`noaa` inherits those groups, so `noaa-readers` reads `planetary` as soon as it exists.
`datalake get grants --catalog planetary` lists the group with the source `organization noaa`. On
the dev stack the user `user` (password `user`) is in that group.

The catalog's `huron-base` schema validates each collection's metadata:

- `title`, `description`, `instrument`, `keywords`.
- `start_time` and `end_time` in UTC. The end is exclusive: the day after the last DGD day, or the
  last JSON `time_tag` plus 3 h.
- `labels` for search: `source=noaa-swpc`, and `product=daily-geomagnetic-data` or
  `product=planetary-k-index`. DGD collections also have `quarter=2026-q1`, `year`,
  `status=complete` or `status=in-progress`, and `format=text`. The JSON collection has
  `status=rolling` and `format=json`. Both products have `cadence=3-hour`.
- `source`: the publisher and the URL. DGD collections also record the format README as
  `source.documentation`.

## Fetch

```bash
python3 -I examples/noaa/fetch.py --out /path/to/raw            # last 12 months to UTC today
python3 -I examples/noaa/fetch.py --out /path/to/raw --months 12 --today 2026-10-31
```

`fetch.py` uses only the standard library. It tries HTTPS and falls back to FTP. Files that are
already present with the same size as the remote copy are skipped. The current quarter and the
JSON snapshot are downloaded again on every run. Keep the raw directory outside the repository.

## Log in

`load.sh` uses the CLI's stored token, so log in first. You need to be able to create catalogs
in `noaa`, which means a platform admin or a member of `noaa-org-admins`:

```bash
datalake config set api_url http://127.0.0.1:8080
datalake config set issuer http://127.0.0.1:8081/realms/company
datalake login                 # browser; or: datalake login --device
```

On the dev stack (`make app`) you can log in without a browser with `scripts/dev-login.sh`: it
runs the Keycloak password grant for `admin`/`admin`, then `POST /api/v1/auth/exchange`, and
writes `$XDG_STATE_HOME/huron/tokens.json`. It needs `XDG_STATE_HOME` set, so give the CLI a
directory of its own, as `make demo-noaa` does:

```bash
export XDG_CONFIG_HOME=~/.cache/huron/demo-noaa/config XDG_STATE_HOME=~/.cache/huron/demo-noaa/state
scripts/dev-login.sh admin admin
```

## Load

```bash
examples/noaa/load.sh /path/to/raw
```

The loader reads product URLs and coverage from `manifest.json`. It does not open the data files.
It creates missing catalogs, namespaces and collections. For existing collections, it compares
the published metadata with the product description. It publishes changed descriptions through
`datalake edit meta`, `datalake validate meta` and `datalake publish meta`.

With the same manifest, a second run leaves the revisions unchanged.

You can change the defaults with `ORG` (`noaa`) and `CATALOG` (`planetary`), set `HURON` to the
command that runs the CLI (default `uv run --quiet --project <repo> datalake`), and set `TREE=0` to
skip the closing `datalake tree`.

## Browse

```bash
datalake org noaa
datalake catalog planetary                 # make it current; `datalake catalog` lists noaa's catalogs
datalake describe catalog
datalake tree
datalake get collections
datalake get collections k-index.quarterly
datalake describe collection k-index.snapshots.3-hour
datalake get meta k-index.quarterly.2025-q4    # the published metadata
datalake search -l product=daily-geomagnetic-data -l status=complete
```

The storage provider keeps the bytes and controls access. The optional local NOAA download stays
in the directory passed to `fetch.py`. Deleting a catalog record does not remove that download.
