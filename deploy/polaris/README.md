# Run the isolated Polaris companion

Use this optional [Compose deployment](compose.yaml) to test shared database recovery on Linux.
It uses loopback ports, generated credentials and a private FILE warehouse.
Keep this configuration on a test host. It allows local storage and uses temporary signing keys.
The regular Huron stacks do not start these services.

## Run the check

Use Docker Compose, PostgreSQL 18 client tools and the Huron test environment.
Run this command from the repository root.

```sh
HURON_TEST_POLARIS=1 uv run pytest tests/integration/test_polaris_persistence.py
```

The [fixture](../../tests/support/polaris.py) checks all three local image IDs before it creates the project.
It never pulls an image. Tags alone cannot identify these local builds.

| Local image | Required image ID (SHA-256) |
| --- | --- |
| `postgres:18.6` | `8bca9649e52d948114ccc8164b55b7ab26b64e729893e420114bb5c87bf7c7cc` |
| `lakehouse/polaris:generic-table` | `3618400cc31287dd12528836c598979cfff07a382601338e3db19c9ec8f35670` |
| `lakehouse/polaris-admin-tool:generic-table` | `5e0278173a3655f3b203e6be84156017f79f2a238255503a06a8522281b8dc72` |

The [companion specification](https://github.com/karthedew/polaris/blob/95062573438a1b3828c0f75e86c1d0ba3cb9e7e3/spec/polaris-catalog-apis/icechunk-repositories-api.yaml)
defines the repository interface. The local image labels do not establish the source revision.
Review image changes and rerun the check before replacing the pins.

## Service identities and startup

Each run creates a separate Compose project with two volumes and a private directory for secrets.
The fixture starts PostgreSQL first. It creates two schemas in the same database.

| Schema | Installation role | Service role | Installation |
| --- | --- | --- | --- |
| `huron` | `huron_owner` | `huron_runtime` | Alembic and `pg_trgm` |
| `polaris` | `polaris_owner` | `polaris_runtime` | Polaris JDBC bootstrap |

Each role uses its own schema for name resolution. The Huron owner needs `CREATE` on the database only during installation.
The fixture revokes database `CREATE` before runtime. Neither service can create tables or use the other schema.
The bootstrap container receives the owner password and initial client secret. The server receives only its runtime password.
The test uses the initial client to prepare and verify fixtures. Never use that client for Huron metadata reads.

Use one realm named `HURON` for this deployment. Each client sends the `Polaris-Realm` header.
The fixture enables `ENABLE_ICECHUNK_REPOSITORIES` and checks the INTERNAL catalog and its advertised routes.

| Method | Path relative to `/api/catalog` |
| --- | --- |
| GET, POST | `/polaris/v1/{prefix}/namespaces/{namespace}/icechunk-repositories` |
| GET, DELETE | `/polaris/v1/{prefix}/namespaces/{namespace}/icechunk-repositories/{icechunk-repository}` |
| GET | `/polaris/v1/{prefix}/namespaces/{namespace}/icechunk-repositories/{icechunk-repository}/credentials` |

The test lists, registers and reads a repository. It only checks the advertisement for deletion and credential vending.
The registration does not initialize an Icechunk repository or grant tool access.

## Recovery boundary

The test restarts the applications and checks existing records. It stops application writes before the backup.
It restores a PostgreSQL custom archive into a new database in the same cluster.
The original roles and warehouse remain in place. The fixture prepares the Huron schema and extension under their original owner.
It restores the remaining objects, owners and grants and compares both databases before reconnecting the applications.
New catalog and namespace records must appear only in the restored database.
The fixture removes its project, volumes and secrets on exit.

This check covers a database restore. It does not test a major upgrade, cluster loss or warehouse recovery.

## Native metadata

The API uses a separate principal for each approved catalog. Each OAuth request selects one configured principal role.
Create a new role for the reviewed set of registrations. Give it these grants only.

| Grant | Scope |
| --- | --- |
| `NAMESPACE_LIST` | The approved native catalog |
| `NAMESPACE_READ_PROPERTIES` and `TABLE_LIST` | Each approved namespace |
| `TABLE_READ_PROPERTIES` | Each approved table or repository individually |

A parent grant can also authorize reads of a replacement child namespace.
For every nested namespace set `detail_role` to a distinct principal role on the same client.
Give this role only `NAMESPACE_READ_PROPERTIES` on the exact child, with no grants on its ancestors.
The API selects this role to verify the child. It uses the catalog reader role for listing and object reads.

Do not inherit object reads from an ancestor. Never grant an existing reader role access to a replacement.
The individual grant disappears when the object is removed. This is essential for Icechunk, whose response has no stable registration ID.
Use a new role, client and identity evidence after a replacement. Retire the previous role first.
Do not enable this integration if administrators or automation can silently transfer grants.
Keep all creation, data, delegation and grant privileges out of the role.

Check the local catalog and namespace IDs against the operator inventory.
Review the native registrations separately before you copy the approved identities to the binding and the API configuration.
Keep the client secret in the named environment variable. Supply only the origin in `endpoint`.
Use HTTPS outside loopback. This example uses fictitious IDs.

```yaml
polaris_enabled: true
polaris_readers:
  - catalog_id: "191d0b1d-0a69-4aa4-81cc-9891826b0d82"
    deployment: lab
    realm: HURON
    catalog: solar
    identity: solar-2026
    endpoint: https://polaris.example.org
    role: solar-reader-1
    client_id: solar-reader-client
    client_secret_env: HURON_POLARIS_READER_SOLAR
    namespaces:
      - namespace_id: "9e2aabff-f2df-46de-baf6-6a16a5f0629a"
        namespace: ["wind.10s"]
        identity: wind-2026
        icechunk: [speed]
        iceberg:
          stations: "1ac66997-4283-4599-8a62-d827e2616891"
      - namespace_id: "314a488d-ced5-4b87-a2ed-fdd07e51070e"
        namespace: ["wind.10s", "past"]
        identity: past-2026
        detail_role: solar-past-verifier-1
```

Use `GET /api/v1/catalogs/{catalog}/native?kind=namespace` to list approved children.
For a local namespace add `path` with its dotted local path. Select `kind=namespace`, `kind=icechunk` or `kind=iceberg`.
For details use `/native/detail` with the same scope and an encoded `name` parameter.
The API checks the current catalog permission before and after the read. It exposes no locations, properties or credential responses.

The default page size is 20. Set `limit` from 1 through 100. Continue with `cursor` and the same parameters and account.
Results use ascending native name order. A cursor expires after two minutes or one use.
Keep requests on the same API process. A restart, another replica or eviction from the 1,024-entry store requires a new listing.
Each page reads at most 16 native pages of 100 entries within ten seconds. A larger listing returns 503.
Approve at most 32 namespaces per catalog and 100 names per format in each namespace.

An empty authorized list returns 200. A disabled module or missing link returns 409.
Missing credentials, insufficient identity evidence and remote failures return 503. Local metadata and filesystem requests remain independent.
Verify both formats and two organizations with the following check.

```sh
HURON_TEST_POLARIS=1 uv run pytest tests/integration/test_polaris_metadata.py
```
