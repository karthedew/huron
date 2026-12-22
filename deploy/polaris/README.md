# Run the isolated Polaris companion

Use this optional [Compose deployment](compose.yaml) to test shared database recovery on Linux.
It uses loopback ports, generated credentials and a private FILE warehouse.
Keep this configuration on a test host. It allows local storage and uses temporary signing keys.
The regular Huron stacks do not start these services.

For the local rollout, use the [site inventory and recovery checks](../../docs/deployment/local-polaris.md).
For group-based Icechunk access, use the [Huron authorizer trial](decisions.md#run-the-adapter-trial).
The direct-account broker below has separate tests.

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
polaris_provisioning_enabled: false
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

## Hierarchy requests

Use a parent namespace set aside for this worker. Its principal needs `NAMESPACE_CREATE` and
`NAMESPACE_READ_PROPERTIES` to create a child namespace. For Icechunk it needs `TABLE_CREATE` and `TABLE_READ_PROPERTIES`.
Grant only the operations in use, on that parent. The table grant can cover more than one format in Polaris.
This worker supports Icechunk registration only. Leave Iceberg creation and all engine writes to tools.
Use a different principal for the [metadata reader](#native-metadata).

Stop older provisioning workers and drain older API replicas before upgrade or rollback.
Apply migrations through `0013_provision_group_deadline` before you start the API or worker.
Leave missing group deadlines empty. Never estimate them from the migration time.
Keep the upgraded database during an application rollback. Leave older workers stopped and disable Polaris on older APIs.
Remove `polaris_provisioning_enabled` from the YAML file before you start an older API that rejects this key.
The downgrade refuses any recorded deadline or pending OIDC group request.

Grant the Huron runtime `SELECT`, `INSERT` and `UPDATE (state, observed)` on `huron.provision_requests`.
Protect the table and backups. They contain the original actor, group snapshot, native target and private receipt.
Migration `0011_provision_requests` refuses a downgrade when the table has any records.

### Submit and inspect a request

Provisioning defaults to disabled. Set both `polaris_enabled` and `polaris_provisioning_enabled` to `true` on each API replica for this workflow.
Run `datalake get hierarchy CATALOG --namespace PATH`. Check that `linked`, `provision_enabled` and `can_provision` are all true.

1. As a catalog administrator, read `GET /api/v1/catalogs/{catalog}/namespaces/{path}/binding`.
   Check the local namespace ID and the full native target against the operator inventory.
2. Send `POST /api/v1/catalogs/{catalog}/namespaces/{path}/provision` with the binding ETag in `If-Match`.
   Supply `{"kind":"namespace","name":"archive"}` or `{"kind":"icechunk","name":"temperature"}`.
   Keep the returned request ID. HTTP 202 confirms only the local reservation.
3. Have the operator verify the target and run the worker separately. Keep all worker secrets out of the API configuration.
4. Read `GET …/provision/{id}` for the current state and observation.
   This requires current catalog update authority and the same binding.
   If you need to stop a pending request, use `DELETE …/provision/{id}` with the binding ETag.
   Cancellation makes no remote call.

The worker checks authority before inspection and again under the grant and catalog locks before dispatch.
For OIDC group requests, it checks the verified deadline at both points.
The deadline cannot exceed the expiry of either the company token or the Huron token.
The worker cancels pending requests at or after that deadline. It also cancels pending group requests with no deadline.
After cancellation, sign in again and submit a new request for separate approval.
An unavailable initial inspection leaves the request pending. Resolve the outage and run the worker again.
A revocation before dispatch cancels the request. A committed dispatch can finish after revocation.
The worker records its result without using the former caller's permissions.

| State | Next action |
| --- | --- |
| `pending` | Check operator approval. Run the worker or cancel the request. |
| `dispatched` | After an interruption, run the worker with the original approval to inspect the registration. |
| `applied` | Verify the registration independently before linking or granting reads. Check repository initialization with the engine. |
| `blocked` | Check `observed`. For `unknown` or `missing`, send `POST …/provision/{id}/retry` with the binding ETag and run the worker again. |
| `cancelled` | Submit another request only after checking current permissions and the binding. |

A retry can only inspect the original registration. It never repeats creation.
A `conflict` requires independent operator review. Huron cannot adopt a conflicting registration or release an uncertain reservation.
A pending, dispatched or blocked request prevents unlinking.
An unlink removes only the Huron association. It does not change any storage objects.
To suspend work, stop worker launches. Wait for running workers to finish.
Disable provisioning on all API replicas and workers. Leave Polaris enabled for discovery.
Authorized administrators can still inspect requests. Creation, retry and cancellation return HTTP 409.
Existing reservations remain in place.

### Run a single provisioning request

Run the worker in a process separate from the API and the browser.
Use a dedicated Polaris principal. Grant only creation and metadata reads in the approved subtree.
No other principal may replace or change these registrations.
Keep data delegation, storage access, grant management and deletion out of the worker role.

Set `HURON_POLARIS_ENABLED=true` and `HURON_POLARIS_PROVISIONING_ENABLED=true` in the worker environment.
Supply the Huron runtime connection in `HURON_DATABASE_URL`.
Set each worker variable with the prefix `HURON_PROVISION_`.

| Suffix | Value |
| --- | --- |
| `REQUEST_ID` | The pending request UUID or a previously dispatched request UUID for recovery |
| `ENDPOINT` | The Polaris HTTPS origin, or a loopback HTTP origin during a trial |
| `CLIENT_ID`, `CLIENT_SECRET`, `ROLE` | Worker credentials and one dedicated principal role |
| `NAMESPACE_ID` | The local UUID of the approved parent namespace |
| `FINGERPRINT` | The current 64-digit lowercase hexadecimal binding fingerprint, without quotes |
| `KIND`, `NAME` | The exact requested kind and child name |
| `LOCATION` | Required only for `icechunk`. Use an approved absolute repository URI without credentials, escapes, query parameters or fragments. |

For `namespace`, leave `HURON_PROVISION_LOCATION` unset.
For `icechunk`, Polaris appends a trailing slash if needed.
Use `file:///...` for the disposable FILE warehouse.
The adapter accepts `s3`, `s3a`, `s3n`, `gs`, `abfs`, `abfss`, `wasb` and `wasbs` locations too.
Only the local FILE warehouse has a live test.

Run `uv run --offline --no-sync python -m huron.applications.polaris.worker`.
Inspect the request status in Huron. A quiet exit does not establish success.
A disabled worker exits without connecting.
An existing registration must match the worker receipt and the exact requested destination.
Treat the receipt as evidence only where the worker controls all changes.
Registration does not initialize an Icechunk repository.

Keep the original approval through recovery. Never copy the receipt property to another registration.
If another writer can replace a registration or copy its properties, leave provisioning disabled for that subtree.

Use this check to test a lost reply and a separate credential failure after registration.

```sh
HURON_TEST_POLARIS=1 uv run pytest tests/integration/test_polaris_provisioning.py
```

The credential failure uses a separate identity and a loopback endpoint with STS disabled.
It exercises failed vending after registration. Successful cloud credential issuance requires a separate provider trial.

## Direct tool access

This section applies only to the legacy direct-account broker.
For `oidc_groups`, use the [private decision service](decisions.md) and the matching Polaris fork.

Keep this integration disabled until the operator can enforce all the conditions below.
The tested profile uses a 12-second storage lease. It allows 15 seconds from a committed Huron revocation to storage denial.
This includes propagation, clock differences and provider enforcement. A longer default lease is unsafe for this profile.

1. Verify the user or workload with the trusted issuer. Use the Huron account ID for that issuer and subject.
   Give the account a direct Reader role for reads or Contributor role for writes in the applicable scope.
   Group membership alone cannot authorize a lease. The `oidc_groups` mode cannot issue one.
2. Review the local namespace ID, current link, parent revision and native registration.
   Pin the exact S3 prefix. For Iceberg, also pin the table UUID. Reserve each prefix exclusively.
   Keep Iceberg `write.data.path` and `write.metadata.path` under that prefix, or omit them.
   Never put another registration under that prefix. Never reuse the prefix while a lease can still work.
3. Create a separate principal and role per approved account and registration.
   Grant only `TABLE_READ_PROPERTIES` and `TABLE_READ_DATA` on that registration.
   Add `TABLE_WRITE_DATA` only for an approved writer. Iceberg uses the strongest available grant.
   Do not inherit grants or transfer a role to a replacement. Icechunk has no independent registration ID.
4. Use the private [tool broker](../../src/huron/applications/polaris/broker.py) in an isolated, trusted process.
   Construct its `ToolGrant` from the reviewed inventory. Keep the client, credentials and origin in that process.
   Set `exclusive_registration=True` only after you check the preceding conditions.
   Authenticate each request. Pass the verified actor to `session`. Keep the session private to this account.
   Use `issue()` and `renew(lease)` on the same session. Return only the short storage lease over a protected channel.
   Do not give a caller the Polaris bearer or a client secret. Never send secrets to the metadata API or browser.
5. Use the storage credentials directly with the approved provider. Check its access logs for data operations.
   For Iceberg, the trusted tool process submits the native metadata commit with its dedicated writer identity.
   Check authorization before that operation. Keep its OAuth token inside the process.
   Revoke the direct Huron grant to prevent further issue and renewal. Also retire the principal when you remove the approval.
   Previously issued credentials can still work until expiry. Reserve the prefix for at least 15 seconds after revocation.
   If you cannot enforce the bound or isolate the role, stop issuance.

Use the disposable provider check before enabling a deployment. Set `HURON_TEST_POLARIS=1` and `HURON_TEST_POLARIS_ACCESS=1`.
Set `HURON_TEST_ICECHUNK_PYTHON` to a separate Python environment with Icechunk and Zarr.
The December rollout trial used Icechunk 2.3.1 and Zarr 3.4.2.
In addition to the [companion images](#run-the-check), prepare `rustfs/rustfs:1.0.0-beta.8` locally.
The required image ID is `df6c9c7205c6c4f600bd8c620846e2082bbdbedb1eb90c121f56fe661ec642d3`.
Run `uv run pytest -rP tests/integration/test_polaris_access.py`.
Check the timing evidence without recording request headers or credentials.
