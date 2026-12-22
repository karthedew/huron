# Local Polaris deployment and recovery

**The live installation still uses the 20 December application images.** Keep the current services running.
The checks below distinguish the installed system from the disposable trial.
No live reader, worker or tool principal has approval through this procedure.

## Identify the installation

Run commands from the Huron repository root. Use the private, ignored Compose project and the kubeconfig of the adjacent Lakehouse checkout.
Use the Docker context that owns the local Kind node. Never substitute the default Kubernetes context.

```sh
site=.local/datalake
compose_site() { docker compose -f "$site/compose.yaml" -p datalake-local "$@"; }
lakehouse_site() {
  kubectl --kubeconfig ../lakehouse/k8s/kubeconfig --context kind-lakehouse \
    --namespace lakehouse --request-timeout=10s "$@"
}
compose_site ps
compose_site ps -q | xargs docker inspect --format '{{.Name}} {{.Image}}'
lakehouse_site get pods -o custom-columns='NAME:.metadata.name,IMAGE:.status.containerStatuses[*].imageID'
lakehouse_site get service web -o jsonpath='{.spec.selector.app}'
curl --fail --silent --show-error http://127.0.0.1:8083/healthz
curl --fail --silent --show-error http://127.0.0.1:8083/readyz
curl --fail --silent --show-error http://127.0.0.1:8182/q/health/ready
curl --fail --silent --show-error http://127.0.0.1:9100/health
```

Compare the private instance ID, Compose labels, database owners, image digests and persistent volumes before a change.
Stop on a mismatch. The [restore check](../../deploy/polaris/rehearse.py) also checks the configured instance ID and web selector.
Keep full identifiers in the operator inventory. Never print resolved Compose settings, database URLs or Kubernetes Secrets in a report.

### Installed baseline on 21 December 2026

All four probes returned 200. The API reported a working database and signing keys.
The web Service selected `datalake-proxy`. The previous `web` deployment was running.
The application entry point was `http://localhost:3000`.

| Component | Recorded identity |
| --- | --- |
| Datalake API and web | Source `2fbff8c4`. Image IDs `53c80da92834` and `420aca750b84` |
| Network and Keycloak | Pause `cd073f4c5f6a`. Keycloak 26.8.2 `909341c6881c` |
| Application PostgreSQL | 18.6 `8bca9649e52d`. Volume `datalake-local-postgres`. Owners `huron_owner` and `keycloak` |
| Huron | Schema `0012_asset_search`. Authorization revision 1. Two account records, four group grants, one catalog, zero bindings and zero requests |
| Lakehouse PostgreSQL | 18.6 image digest prefix `e3d24f6906d0`. Database `POLARIS`, owner `postgres`, schema version 6 |
| Extensions | All three databases have `plpgsql` 1.0. Huron also has `pg_trgm` 1.6 |
| Polaris | `lakehouse/polaris:generic-table` image ID `3618400cc312`. Client credentials worked separately in both realms |
| RustFS | 1.0.0-beta.8 image digest prefix `fa19210ac469`. PostgreSQL and RustFS each use a node host directory. No persistent volume claims |
| Web proxy and original web | Image ID `c05939e13a61` and image digest prefix `fa0feee73dfc` |

These are short identifiers. Compare complete values privately. A Kubernetes image digest can differ from the Docker image ID.
Keep the Compose database and the Lakehouse database separate.

### Select objects and callers

Use the management API to enumerate catalogs, principal roles and their grants per realm.
Use the catalog API to traverse every namespace with the parent parameter. Preserve each component as a string.
For each format, list registrations and load metadata without delegation. Record identities, locations and UUIDs privately.
Stop if a page is missing. Compare the [inventory fields](../../roadmap/local-polaris-implementation.md#m171-inventory-and-restore) before and after the trial.

| Realm | Catalog | Namespace components | Icechunk registrations | Iceberg tables | Treatment |
| --- | --- | --- | ---: | ---: | --- |
| Raw | lakehouse | `["demo"]` | 20 | 1 | Candidate for owner review |
| Nebula | noaa | `["gps"]` | 0 | 0 | Parent only |
| Nebula | noaa | `["gps", "particle"]` | 1 | 0 | Outside the proposed pilot |

The 22 locations were distinct. No listed location contained another listed location. The inventory captured the Iceberg UUID. Repeating the inventory after the trials produced identical records.
A registration does not prove Icechunk initialization, grant continuity or prefix exclusivity outside the inventory.
Do not open or initialize these repositories during setup.
Record the storage owner's snapshot and sample separately. Confirm existing writers, administrators and anyone who can transfer grants.
Raw listed three principals and three principal roles. Nebula listed two of each.
Do not reuse an existing application or operator principal.

The host reached Polaris on port 8181. The live API could reach the cluster NodePort but had no Polaris listener on loopback.
The NodePort used plain HTTP. Do not configure it as the reader origin.
Supply an approved HTTPS endpoint or a reviewed loopback forward in each process network.
Check the certificate, realm, Icechunk routes and denial of credential vending from those networks.
The host trial uses loopback and cannot qualify that production route.

## Prepare recovery before a release

1. Stop worker launches and credential issuance. Pause writers and drain leases. Record all pending and dispatched requests.
2. Coordinate a warehouse checkpoint with the data owner. Record its time, snapshot IDs, UUIDs and sample values.
3. Save the private site configuration, image digests, volume identities, grants, group mappings, service manifests and Secret references.
   Keep the corresponding secret versions available for recovery. Keep these files outside Git.
4. Run the logical rehearsal below against the identified local deployment. Keep the resulting directory private.
   Keep an independent protected copy of all recovery inputs. Compare the restored inventories before a cutover.

```sh
uv run --offline --no-sync python deploy/polaris/rehearse.py
```

Use a local Docker socket. Require the pinned PostgreSQL 18.6 image and an existing owner-only backup directory under the private site.
The command reads the two installed PostgreSQL servers. It creates a fresh directory under the private backup directory.
It captures role definitions and three logical dumps. Each server restores into a separate temporary PostgreSQL 18.6 container.
The containers have no network or live data mounts. The test compares roles and fresh dumps and rolls back a temporary write in each copy.
Expect three successful comparisons and a zero exit status. Investigate any difference before retrying.

On 21 December, all three restores matched the second reads of their sources.
The comparison ignores random psql safety markers and four known changes in AND grouping in Huron check constraints.
The rehearsal preserved all application rows, grants, owners and schema definitions within that comparison.
The operator did not suspend live writes. These were separate logical snapshots.
No live application reconnected to a copy. The warehouse remained in place.
This result does not establish a coordinated recovery point or recovery after storage loss.

## Rehearse sign-in and read-only discovery

The installed company issuer uses `/realms/company`, audience `huron-cli`, clients `huron-cli` and `huron-web`, and group pointer `/groups`.
The intended company account exists, has no pending required actions and belongs to all four role groups.
Keep the master administrator separate. Do not reset passwords or change group assignments to run the checks.

Run the [disposable checks](../../roadmap/local-polaris-implementation.md#verification-commands-and-evidence) first.
Use a new company realm, random trial credentials, a temporary database and the pinned [companion images](../../deploy/polaris/README.md#run-the-check).
Match the scope of each site role. Use synthetic group names in the trial.

```sh
(cd web && npm run build) &&
  HURON_TEST_POLARIS_PILOT=1 uv run --offline --no-sync pytest -q tests/integration/test_polaris_pilot.py
```

The automated trial uses synthetic group names and does not read site credentials.
On 21 December it passed with the three roles, two formats and both clients.
The API retained the binding after restart. It rejected registration with 409 and kept the request list empty.
Pausing Polaris caused 503 for native reads. Local access continued. Resuming Polaris restored native reads.
Repeat the following checks on the approved deployment.

1. Sign in separately as a platform administrator, an organization Reader and a member with no role.
   Run `datalake login --browser`, `datalake whoami`, `datalake get capabilities` and `datalake logout`. Repeat in the browser.
   Check the Huron UUID against the company issuer and subject. Repeat after restart.
2. Stop old workers and drain old APIs before relying on the provisioning switch.
   Apply `0013_provision_group_deadline` with the migration role. Run compatible revisions of the API and worker.
3. Keep `polaris_enabled: true` and `polaris_provisioning_enabled: false`.
   Follow the [binding commands](../../roadmap/local-polaris-implementation.md#m181-one-catalog) for the approved catalog, then each namespace.
   Skip exact matches. Stop on changed IDs, revisions, ownership or native identity.
4. Use the [reader template and grant list](../../deploy/polaris/README.md#native-metadata).
   Provide the reader secret only to the API. Keep worker and tool secrets out of that environment.
   Use the local IDs from the new bindings and independent native approvals.
5. Run the [client matrix](../../roadmap/local-polaris-implementation.md#m182-selected-discovery-scope).
   Check authorized list and detail reads, pagination and denied siblings. Compare disclosed fields across clients.
   An authorized new registration must return 409. Check that no name was reserved.
6. Stop the trial reader. Expect 503 for native reads. Check local reads and bindings. Restart the reader and repeat the matrix.
   Repeat setup and compare grants, revisions, IDs and audit counts before accepting discovery.

## Independently enable or suspend each capability

| Capability | Enable only after its checks | Suspend and verify |
| --- | --- | --- |
| Discovery | Use only approved bindings and readers. Verify every selected namespace. | Remove the affected reader configuration. Check local operations and retained bindings. |
| Registration | Follow the [worker instructions](../../deploy/polaris/README.md#run-a-single-provisioning-request). Enable both switches on every participating process. | Stop new launches. Drain workers. Disable provisioning on all replicas. Check status and keep uncertain reservations. |
| User data | Configure the [private Huron service](../../deploy/polaris/decisions.md) and the matching authorizer. Qualify each format separately. | Stop issue and renewal. Wait for all leases to expire. Check denial at storage with a working control. |

A Reader uses the same group assignment for discovery and data reads. A Contributor can also write.
Check all existing assignments before enabling a format. A new catalog inherits organization access.
Do not use the legacy direct-account broker as proof of group authorization.

## Interpret the isolated tool result

The [adapter trial](../../deploy/polaris/decisions.md#run-the-adapter-trial) used the fork from `950625734` with the Huron changes.
The Java service used a disposable in-memory metastore. The decision service used a separate read-only PostgreSQL role.
Keycloak authenticated the tool and the metadata clients separately. Only Huron held the group assignments.
Stopping the listener prevented both new credentials and renewal. Restoring it permitted authorized reads.

A Contributor committed a 128 × 96 array of 32-bit integers in 12 chunks of 32 × 32.
The value at row `r` and column `c` was `96 * r + c`. A fresh Reader process checked the snapshot ID and every value.
Icechunk 2.3.1 and Zarr 3.4.2 completed the read through three lease renewals.
Both read sessions had separate access and signing keys. Both could read the sample. Neither could write or read a sibling.
The test also denied Contributor writes to a sibling.

| Measurement on 21 December | Result |
| --- | --- |
| Huron Reader grant removal | Committed within 0.010 seconds of the start of the change |
| Fresh authorization | Both credential endpoints denied the original user. Discovery returned 404. |
| Outstanding lease | Last successful storage read at 11.725 seconds. First denial at 11.885 seconds. The control read succeeded. |
| Replacement | After lease expiry, both issue and renewal failed for replacements at the same and a different prefix. |

Times start before the grant change. The trial used RustFS 1.0.0-beta.8 on disposable storage.
The signed test issuer also verified the separate membership rule.
With unchanged grants, fresh claims without the group lost access immediately. Earlier evidence expired at 900 seconds.
The site still needs a measurement of directory propagation and a check of its actual storage settings.

## Restart and rollback

Use these commands only in a release window after the coordinated backup and the isolated restart trial.
Select compatible image digests and reviewed settings in the private Compose file first.
Preserve the original project name and volumes. Do not use a stack reset.

Drain the old API and web traffic first. Stop on any failed command. Keep traffic closed until all smoke checks pass.

```sh
compose_site config --quiet &&
  compose_site stop web api &&
  compose_site run --rm --no-deps migrate &&
  compose_site up -d --no-deps --force-recreate --wait --wait-timeout 120 api web &&
  compose_site ps &&
  curl --fail --silent --show-error http://127.0.0.1:8083/readyz
```

Repeat sign-in and the approved checks. Compare the private inventory again.
For a routing rollback, check the current selector before each operation.
The local scripts change the web Service only. Test the old site before selecting Datalake again.

```sh
lakehouse_site get service web -o jsonpath='{.spec.selector.app}'
bash "$site/restore-lakehouse.sh"
lakehouse_site get service web -o jsonpath='{.spec.selector.app}'
bash "$site/use-datalake.sh"
lakehouse_site get service web -o jsonpath='{.spec.selector.app}'
```

Expect `datalake-proxy`, `web`, then `datalake-proxy`. A selector change cannot reverse any metadata or native write.
For application rollback, retain the migrated database. Keep older workers stopped.
Set `polaris_enabled: false` on every older API. Remove unsupported configuration keys before starting it.
An older API can reserve a name whenever Polaris is enabled, even with no worker.
Verify retained claims and pending requests before reopening local operations.
Use a higher authorization revision for any [policy rollback](../operator.md#authorization-revisions).
Reconcile all later writes, grants, revocations and worker receipts before switching databases.
Follow the [recovery procedure](../operator.md#recover-a-deployment). Repeat the [checkpoint](../../roadmap/local-polaris-implementation.md#m211-repeat-the-checkpoint-for-each-release) for every enabled capability.
