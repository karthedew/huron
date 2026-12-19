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
