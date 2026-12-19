# Huron

Huron catalogs raw scientific collections. The API stores the hierarchy, metadata, schemas, grants
and audit history in PostgreSQL. Use the web console or the `datalake` CLI to search, edit metadata,
manage access and administer catalogs. Both clients support downloads through an optional private reader.

Each catalog selects a registry schema version. A collection can also pin a version and add an
inline override. Sign in through the company OIDC provider. Administrators can grant roles to LDAP
groups or directly to a signed-in account. For direct copies into drafts, configure the
[optional NFS services](docs/operator.md#optional-nfs-directories-and-downloads).

## Start here

| Goal | Guide |
| --- | --- |
| Find your first collection | Search by title and check the collection path in the [CLI](docs/cli-quickstart.md) or [web app](docs/web-quickstart.md). |
| Automate a search or publish metadata | Try the [CLI recipes](docs/cli-recipes.md) and [command reference](web/docs-site/src/content/docs/reference/cli/index.md). |
| Understand the system | Read [How Huron works](docs/concepts/how-huron-works.md), [search paths](docs/concepts/search.md#the-path-of-a-search) and [architecture](docs/architecture.md). |
| Make a first change | [Trace a request and add a test](docs/contributing.md). |

Start the [documentation site](#documentation) to explore the [system maps](http://localhost:4321/docs/maps/).
Then try the [architecture tour](http://localhost:4321/docs/tour/) or the [rollout calculator](http://localhost:4321/docs/scaling/).

## Deploy an installation

Compare [Minimal, Standard and Full](docs/deployment/presets.md) to decide which services you need.
Copy [the example YAML file](deploy/huron.example.yaml) to configure the API, web and migrations.
The [site configuration reference](docs/deployment/configuration.md) lists the settings, defaults, Secret keys and validation rules.
Set `config.datalake_name` for the display name (default `Datalake`) and `config.groups_pointer` for the OIDC group claim.
The [deployment guide](deploy/README.md) covers OpenShift, Kubernetes, Podman and Docker Swarm.
The [Argo CD examples](deploy/argocd/README.md) keep PostgreSQL, Valkey and monitoring on independent release schedules.

## Quick start

If you used an earlier stack, check the [development database volumes](#development-database-volumes) before startup.
The API runs on the host, against PostgreSQL and Keycloak in Docker. It takes three terminals in the
repository root:

```bash
# Terminal 1: PostgreSQL and Keycloak, the migrations, then the group directory (keep it running)
uv sync
make up
make migrate
uv run python scripts/devgroups.py scripts/dev-groups.yaml 8082

# Terminal 2: the API on http://127.0.0.1:8080, with autoreload (keep it running)
make api

# Terminal 3: the CLI
uv run datalake config set api_url http://127.0.0.1:8080
uv run datalake config set issuer http://127.0.0.1:8081/realms/company
uv run datalake login
```

`make migrate` and `make api` read `dev.env`, which holds only the database URL, the API URL and
`HURON_CONFIG_FILE`; through it the API reads every other setting from
[the development configuration](#the-development-configuration) in `huron.dev.yaml`. `make api`
restarts when that file changes. Never load `dev.env` into the CLI's environment: the CLI reads
`HURON_API_URL` and `HURON_ISSUER` as its own settings. The accounts are those in [Accounts](#accounts) below. `make up`
and `make app` use the same ports, so only one runs at a time: `make up` first stops the `make app`
stack and `make app` first stops this one, and `make down` stops both. None of them deletes data.
Unlike `make app`, which binds 127.0.0.1 only, this stack's PostgreSQL and Keycloak, with their
development passwords, and its group directory listen on every network interface: run it on a
machine and network you trust. To run the web against this stack, follow
[web/README.md](web/README.md#against-the-development-stack-make-up).

## Run everything in Docker

If you used an earlier stack, check the [development database volumes](#development-database-volumes) before startup.
`make app` builds and starts the whole application in Docker
([docker-compose.app.yml](docker-compose.app.yml)): PostgreSQL with its own volume, the migrations,
the API, the development group directory, Keycloak as a stand-in for the company OIDC provider, the
web app, and a one-shot seed that loads the demo data of the web's end-to-end fixture. The API reads
its organizations from [`huron.dev.yaml`](#the-development-configuration). It returns once every
service is healthy and the seed has run.

Prerequisites: Docker Engine 25 or newer with the Compose plugin on Linux, or Docker Desktop 4.27 or
newer on macOS or Windows; ports 3000, 5432, 8080, 8081 and 8082 free on 127.0.0.1; `uv` for the
CLI. The first run pulls the images and builds the API and web images, which takes a few minutes.

```bash
make app
make demo-noaa    # optional: the NOAA Planetary K-index catalog in the organization noaa
```

`make demo-noaa` needs the running stack; see [The NOAA demo](#the-noaa-demo) below.

| Service | Address |
| --- | --- |
| Web app | http://localhost:3000 |
| API | http://127.0.0.1:8080 |
| Keycloak realm `company`, the issuer | http://127.0.0.1:8081/realms/company |
| Keycloak admin console | http://127.0.0.1:8081/admin/ |
| Group directory | http://127.0.0.1:8082/users/admin/groups |
| PostgreSQL (user, password and database `huron`) | 127.0.0.1:5432 |

All containers share one network namespace and publish their ports on 127.0.0.1 only, so these
addresses are the same inside the containers and on the host. That matters: Keycloak stamps its own
URL into every token as the issuer, and the API accepts a token only when that issuer is exactly
`http://127.0.0.1:8081/realms/company`. Use `127.0.0.1` for Keycloak and the API, not `localhost`.

The web is the one exception: open it at exactly http://localhost:3000. It is on `localhost`, a
different host from Keycloak's, so their cookies never mix, and it sends every sign-in back to
`http://localhost:3000/auth/callback`. A sign-in started on http://127.0.0.1:3000 therefore ends
with "That sign-in expired or was already used".

### The development configuration

`huron.dev.yaml` in the repository root is the service configuration of both stacks: `make app`
mounts it read-only into the API container as `/etc/huron/huron.yaml`, and `make api` reads it
through `dev.env`. It is the one file to edit: its keys are the API's settings
(`src/huron/applications/api/settings.py`) in lower case without the `HURON_` prefix, such as
`instance_id`, `issuer` and `platform_admin_group`, plus `organizations`. A `HURON_*` environment
variable still wins over the file; `dev.env` sets none of these, only the database URL, which stays
in the environment. Each development organization declares its own organization-wide LDAP groups:

```yaml
organizations:
  - name: helio
    display_name: Heliophysics Division
    groups:
      org_admin: [helio-org-admins]
      catalog_admin: [helio-catalog-admins]
      contributor: [helio-contributors]
      reader: [helio-readers]
  - {name: geo, display_name: Earth Science, groups: {org_admin: [geo-org-admins], reader: [geo-readers]}}
  - {name: noaa, display_name: NOAA, groups: {org_admin: [noaa-org-admins], reader: [noaa-readers]}}
```

The `catalog_admin`, `contributor` and `reader` groups hold their role in every catalog of the
organization, the seeded ones and any you create; a grant on one catalog adds groups to that catalog
and cannot take an inherited one away. `datalake get grants --catalog <catalog>` shows each group's
source.

The seed loads demo catalogs into `helio` and `geo`. The `noaa` organization starts empty
until `make demo-noaa` loads its catalog.
At startup the API
creates the declared organizations that are missing, updates their display names and descriptions
and makes each role's groups under `groups` exactly their organization-wide groups (an unknown role
key, or the old `admin_groups`, stops the API at startup); it never deletes an organization you remove
from the file, it only logs a warning. While the file declares organizations, `datalake create org`
is refused: add an entry here instead. To change the configuration, edit the file and run
`make app` again, which recreates the API with the new file (or restart `make api`). A key the API
does not know, such as `organisations:`, a key given twice, `organizations:` with every entry
commented out (write `organizations: []` for none) or two entries with the same name stop the API
at startup;
`make app-logs` shows why. [docs/operator.md](docs/operator.md#configuration) describes every field.

### Accounts

Users of the realm `company` ([scripts/keycloak/company-realm.json](scripts/keycloak/company-realm.json));
their LDAP groups come from [scripts/dev-groups.yaml](scripts/dev-groups.yaml).

| User | Password | Groups | Role in the demo data |
| --- | --- | --- | --- |
| `admin` | `admin` | `huron-platform-admins` | Platform admin: sees and manages everything |
| `user` | `user` | `helio-contributors`, `geo-readers`, `noaa-readers` | Scientist: contributor in every `helio` catalog, reader of every `geo` and `noaa` catalog |
| `alice` | `password` | `huron-platform-admins` | Platform admin; a creator in the demo data |
| `bob` | `password` | `helio-org-admins` | Org admin of `helio` |
| `carol` | `password` | `helio-catalog-admins` | Catalog admin of every `helio` catalog |
| `dave` | `password` | `helio-contributors`, `geo-readers` | Contributor in every `helio` catalog, reader of every `geo` catalog |
| `erin` | `password` | `helio-readers` | Reader of every `helio` catalog |

The Keycloak admin console's `admin` / `admin` is a different account in the `master` realm: it
administers Keycloak, not Huron.

### Signing in to the web

Open http://localhost:3000 and choose **Sign in with your company account**. Keycloak's login form
opens on 127.0.0.1:8081; sign in as `admin` or `user`. **Sign out** in the account menu ends the web
session and, once you confirm on Keycloak's page, the Keycloak session too.

### The CLI on the host

The CLI signs in to the same Keycloak and uses the same API. Run it in the repository root, where
`uv run` finds the project.

```bash
uv sync
uv run datalake config set api_url http://127.0.0.1:8080
uv run datalake config set issuer http://127.0.0.1:8081/realms/company
uv run datalake login --device    # open the printed link, sign in as admin, then grant access
uv run datalake whoami
uv run datalake get orgs
```

`datalake login --browser` uses the loopback flow instead: it opens Keycloak in a browser on this
machine and receives the answer on `http://127.0.0.1:<random port>/callback`. Plain `datalake login`
takes the browser when `DISPLAY` is set and the device flow otherwise.

Keycloak remembers who signed in last in a browser, through the web or the CLI. While that session
lasts, `datalake login` signs the CLI in as that account without showing the form, and the device
flow's **Grant Access to huron-cli** page does not say who it is. To sign in as someone else, first
end that session: open http://127.0.0.1:8081/realms/company/protocol/openid-connect/logout and
choose **Logout**, or sign out of the web and confirm on Keycloak's page. A private window works
too. `uv run datalake whoami` shows who the CLI is.

### The seeded data

The seed, `docker/seed/run.mjs`, loads the fixture in `web/e2e/support/fixture.mjs`. The
organizations, `helio` and `geo`, and their organization-wide role groups come from `huron.dev.yaml`,
not from the seed: with organizations declared, it creates none and grants no Org Admins. It loads the
fixture's catalogs of the declared organizations, their nested namespaces and collections, their
per-catalog grants (which overlap the organization-wide groups and add to them) and an organization
schema; the fixture's organizations the file does not declare, `astro` and `planetary`, are skipped
with their catalogs. It runs on every `make app`, creates each fixture catalog that is still
missing, and changes nothing once its data is there.

Sign in as `user` and create a collection in a seeded namespace. The new record appears at
http://localhost:3000/catalogs/heliophysics/collections/solar-wind.ace.my-run:

```bash
uv run datalake login --device    # sign in as user
uv run datalake whoami            # subject user
uv run datalake catalog heliophysics
work="$(mktemp -d)"
printf '{"title": "My run", "description": "Made with the CLI"}\n' > "$work/meta.json"
uv run datalake create collection solar-wind.ace.my-run --metadata "$work/meta.json"
uv run datalake search -q "My run"
```

### The NOAA demo

`make demo-noaa` catalogs NOAA's Planetary K-index products under `noaa` → `planetary`. It signs a
separate development CLI in as `admin` and reads NOAA product descriptions and time coverage from
the example's local manifest. An unchanged manifest produces no metadata updates.

The first run fetches the NOAA products into `${XDG_CACHE_HOME:-$HOME/.cache}/huron/demo-noaa/raw`.
Use `NOAA_RAW=<directory> make demo-noaa` to use an existing manifest, or `NOAA_REFRESH=1` to
refresh a download. Raw bytes stay with their source. See [the example](examples/noaa/README.md).
Browse http://localhost:3000/catalogs/planetary as `admin` or `user`.

### Development database volumes

Both stacks use the [PostgreSQL 18 image](https://github.com/docker-library/docs/blob/master/postgres/README.md#pgdata).
Each stack mounts its own volume at `/var/lib/postgresql`. The database files are under `18/docker`.

| Command | PostgreSQL 18 volume | Previous PostgreSQL 16 volume |
| --- | --- | --- |
| `make up` | `huron_postgres18-data` | `huron_postgres-data` |
| `make app` | `huron-app_postgres18-demo` | `huron-app_postgres-data` |

Run `docker volume ls` to check the names. A custom Compose project name replaces the prefix before the underscore.
Both Make targets [check the volumes](scripts/postgres-volume.sh) before they stop the other stack.
They create a volume for a new project and reuse it on restart.
The volumes are [external to Compose](https://docs.docker.com/reference/compose-file/volumes/#external).
Use the Make targets for first startup. Direct Compose startup stops if the new volume is missing.

**If only the previous volume exists, startup stops.** Keep that volume and the original configuration.
Never mount the old directory in PostgreSQL 18. If you need the existing catalogs, stop here.
Follow the [upgrade and recovery procedure](docs/operator.md#upgrade-postgresql) on a copy first.

For a **separate fresh installation**, choose one command below.
It preserves the previous volume and starts a new database without copying any catalogs, grants or audit history.
The Docker application seeds its demo records in the new database.

```bash
HURON_FRESH_POSTGRES=1 make up    # host API
HURON_FRESH_POSTGRES=1 make app   # whole application in Docker
```

Omit the variable on later starts. If both volumes exist, the stack uses the PostgreSQL 18 volume.
If the new volume lacks the Huron ownership label, Make stops. Inspect the volume before taking further action.

### Stopping and resetting

```bash
make app-logs    # follow the logs
make app-down    # stop and retain huron-app_postgres18-demo
make app         # start again: the data is still there and the seed changes nothing
make app-reset   # stop and delete the database; the next make app seeds again
make down        # stop this stack and the make up stack; the data of both stays
```

For a fresh database with the demo data, the seed's and NOAA's:

```bash
make app-reset && make app && make demo-noaa
```

`make app-reset` deletes only the application stack's PostgreSQL 18 demo volume.
It preserves the PostgreSQL 16 volume, local NOAA cache and external data.
If the old volume remains, [choose a fresh installation](#development-database-volumes) again after the reset.

Keycloak keeps nothing between starts: it imports `scripts/keycloak/company-realm.json` whenever it
starts, so realm edits apply after `make app-down` and `make app`, and every restart ends the Keycloak
sessions. Huron tokens the CLI holds stay valid until they expire. The web keeps its sessions in
memory, so restarting it signs everyone out of the web. The images `huron-app-api:dev` and
`huron-app-web:dev` stay until you remove them with `docker image rm`.

### Troubleshooting

- **A port is in use.** When `make up` (5432, 8081), `make api` (8080), the group directory (8082)
  or another program holds one of the stack's ports, `make app` stops with an error that names the
  port, on Linux `failed to bind port 127.0.0.1:<port>/tcp: … bind: address already in use`.
  `make app` stops the `make up` stack itself; stop `make api` and the group directory with Ctrl-C
  in their terminals. When another Docker project publishes the port, such as a running `scripts/e2e.sh`,
  the error is `Bind for 127.0.0.1:<port> failed: port is already allocated` instead. `ss -ltnp`
  on Linux or `lsof -nP -iTCP -sTCP:LISTEN` on macOS shows what holds a port.
- **A `make up` Keycloak started before the realm changed.** That Keycloak keeps its realm in the
  volume `huron_keycloak-data`, and `--import-realm` skips a realm that already exists, so it lacks
  the `huron-web` client, the `admin` and `user` accounts and the device flow fix. Recreate only that
  volume. The database volume `huron_postgres18-data` and its data stay.

  ```bash
  docker compose rm --stop --force keycloak
  docker volume rm huron_keycloak-data
  make up
  ```

  The new Keycloak signs with new keys. If `make api` is running, restart it (Ctrl-C, then
  `make api`) or wait a minute before signing in.

- **`make app` fails at the seed, or demo data is missing.** The web starts only after the seed
  succeeds; read why it failed with `docker compose -f docker-compose.app.yml logs seed`. When it
  says `Keycloak issued no ID token for alice: …`, the seed stopped at its first request, before it
  wrote anything, and your data is intact: find the cause in
  `docker compose -f docker-compose.app.yml logs keycloak`, then run `make app-down` and
  `make app`, which restarts Keycloak. A seed that stopped later, part-way, creates
  the catalogs still missing on the next run but does not complete one it created only part-way: fix
  the cause, then run `make app-reset`, which deletes the stack's database, and `make app`. Every user the fixture
  names as a creator must be a realm user with the password `password`.
- **The API does not start after an edit of `huron.dev.yaml`.** `make app` stops with the API
  unhealthy, or `make api` exits. Read the reason with `make app-logs` (or in the `make api`
  terminal): a key the settings do not know (a typo such as `organisations:`), two organizations
   with the same name, or a name that breaks the naming rules. Fix the file and run `make app` again.
- **The web says "That sign-in expired or was already used".** Open the web at
  http://localhost:3000, not http://127.0.0.1:3000, and sign in again.
- **The web says "Huron didn't accept this sign-in", or the CLI says
  `company token was signed by an unknown key`.** Use `http://127.0.0.1:8081` for Keycloak, never
  `localhost`, and read `make app-logs`. After a restart of Keycloak alone, or after you recreated
  its `make up` volume (see above), the API takes up to a minute to fetch Keycloak's new signing
  keys. Until then the web refuses the sign-in and the CLI stops with
  `error: company token was signed by an unknown key [TOKEN_INVALID]`: sign in again a minute
  later, or restart the API (`docker compose -f docker-compose.app.yml restart api`, or Ctrl-C and
  `make api`).
- **The CLI is signed in as the wrong account.** Keycloak signed it in with your browser's session;
  sign out of Keycloak (see [The CLI on the host](#the-cli-on-the-host)) and log in again.
- **Linux and Docker Desktop.** Both work the same way: ports published on 127.0.0.1 of the host reach
  the containers, and inside them 127.0.0.1 is the shared namespace. Docker Desktop must share the
  repository's folder for the bind mounts (`huron.dev.yaml`, `scripts/`, `docker/seed/`,
  `web/e2e/support/`); its default shares your home directory. On Windows, clone the repository
  inside WSL 2. With a Docker Engine older than 25, `make app` stops with `can't set healthcheck.start_interval as feature
  require Docker Engine v25 or later`: update Docker.

`scripts/e2e.sh`, the manual pre-release check, runs the stack's backend as its own compose project
`huron-e2e`, with an empty database and its own API image `huron-e2e-api:dev`, and removes the
project and the image afterwards; stop both stacks first with `make down`.

## Documentation

The guides below and the CLI reference are also a website: the web serves it at `/docs`
(http://localhost:3000/docs/ under `make app`), readable without signing in, with search. Its
source is `web/docs-site/`. The prose stays in `docs/*.md` and `docs/concepts/*.md`, from which
the site's pages are generated, and the CLI reference is generated from the CLI itself:

```bash
uv run python scripts/cli_reference.py    # after changing a command; make gate runs it with --check
cd web && npm run docs:install            # once
npm run docs:build                        # rebuild web/docs-site/dist, which the web serves
npm run docs:dev                          # or preview the site alone at http://localhost:4321/docs/
```

`make app` builds the site into the web image. [web/README.md](web/README.md#the-documentation-at-docs)
has the details.

- [How Huron works](docs/concepts/how-huron-works.md) and the other concept guides in
  [docs/concepts/](docs/concepts/)
- [Architecture](docs/architecture.md)
- [Operator guide](docs/operator.md)
- [Deployment guide](deploy/README.md)
- [User guide](docs/user-guide.md)
- [Web app](web/README.md)
- [Web design](docs/web-design.md)
- [API error codes](docs/api-errors.md)
- [Architecture decision records](docs/adr/)
- [Implementation plan](IMPLEMENTATION_PLAN.md)

## Development

`make gate` runs static checks, documentation checks, unit and contract tests with coverage, complexity checks and the schema map check.
Use a disposable PostgreSQL 18 server. CI uses pgvector and a separate Valkey instance.
`make test-integration` runs the integration tests separately. An empty selection fails the build.
For the three deployment profiles and live service checks, see the [release procedure](docs/operator.md#pre-release-check).

Read the [scaling report](docs/proposals/scaling.md) for measured improvements, test limits and deployment choices.
For isolated search and capacity tests, see the [performance suite](docs/proposals/performance-tests.md#run-the-suite).
Run `uv run --offline --no-sync python -m scripts.performance plan` to inspect the workload without starting a service.
