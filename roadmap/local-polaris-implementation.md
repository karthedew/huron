# Local Polaris and Icechunk implementation plan for M17–M21

21 December 2026 · Review of the working [implementation plan](../IMPLEMENTATION_PLAN.md#11-milestones) against `develop` at `2fbff8c4`

**Start with M17.1.** Inventory the existing installation and prove recovery before changing it.
Keep `oidc_groups` throughout the rollout. Huron maps verified LDAP groups to roles and decides access.
M18 gives Constellation Insights read-only discovery. M20 lets the same Reader grant authorize data reads when the deployment supports them.
Registration and native data access can wait independently.
The [execution queue](../IMPLEMENTATION_PLAN.md#11-milestones) tracks all nine tasks. This guide describes the procedures.

[Sections 3–9](../IMPLEMENTATION_PLAN.md#3-decisions) and the [local rollout amendment](../IMPLEMENTATION_PLAN.md#amendment-2026-12-21--local-polaris-rollout) govern this work.
Keep task status and verification in §11 and release evidence in §13.
Use the [operator procedure](../docs/deployment/local-polaris.md) for the installed inventory and rehearsal results.

## Agreed rollout decisions

| Task | Decision |
| --- | --- |
| M18.1 | Disable provisioning by default. Operators can enable discovery while the API refuses new provisioning requests. |
| M19.1 | Require unexpired group evidence and current Huron authority when the worker commits dispatch. |
| M20 | Polaris asks Huron to authorize native operations. One Huron role assignment covers discovery and data access within its scope. |

The [Huron authorization amendment](../IMPLEMENTATION_PLAN.md#amendment-2026-12-21--huron-authorization-for-polaris) governs M17–M21.
It supersedes the earlier direct-account broker design for this rollout.
Keep the existing storage limits, independent service identities and protection against replacement objects.

## Review

These findings describe the baseline at `2fbff8c4`. The execution queue records implementation and verification.

### Standards

| Risk | Finding | Implementation consequence |
| --- | --- | --- |
| High · M19.1 | The [request store](../src/huron/core/metastore/provision/store.py) saves the actor's groups without the [evidence deadline](../src/huron/core/security/broker/company.py). The [worker](../src/huron/core/lake/provision/worker.py) checks current Huron grants against that snapshot. | Persist the deadline. Test delayed dispatch separately from grant revocation. |
| High · M20.1 | The current [tool guard](../src/huron/core/lake/access.py) discards group membership. [Group mode](../src/huron/core/lake/organizations/grants.py) ignores direct grants. | Reuse Huron's [authorizer](../src/huron/core/security/rbac/authorize.py) for Polaris requests. Keep existing group assignments. |
| High · M20.2 | The [exchange](../src/huron/core/security/broker/exchange.py) puts a username in `sub`. [Huron claims](../src/huron/core/security/broker/tokens.py) contain no client ID or numeric authorization revision. | Identify the caller by verified company issuer and subject. Enforce client restrictions at exchange. Check active policy and current grants separately. |

### Spec

| Risk | Finding | Implementation consequence |
| --- | --- | --- |
| High · M18–M19 | The [hierarchy response](../src/huron/applications/api/routes/v1/endpoints/bindings.py) reports `provision_enabled` from `polaris_enabled`. An authorized [request](../src/huron/core/lake/provision/operations.py) can reserve a child without a running worker. | Enforce the separate switch in the API and worker. Test that discovery alone cannot reserve a child. |
| High · M20.2–M20.3 | The [provider test](../tests/integration/test_polaris_access.py) constructs actors directly. The [Icechunk helper](../tests/support/polaris_icechunk.py) saves an attribute with static credentials. | Exercise real sign-in and Polaris requests to Huron. Prove array I/O across renewals on the installed provider. |
| Medium · M21.1 | The [metadata reader](../src/huron/applications/polaris/reader.py) exposes only the Icechunk name. The [companion restore](../deploy/polaris/README.md#recovery-boundary) retains the warehouse. | Obtain snapshot and value comparisons from an authorized storage owner before tool access exists. Report warehouse recovery separately. |

## Delivery order

| Task | Requires | Deliverable and decision |
| --- | --- | --- |
| M17.1 | M16.1 | Inventory, selected pilot, connectivity proof and isolated restore |
| M17.2 | M17.1 | Verified administrator, reader and unprivileged account |
| M18.1 | M17.1 and M17.2 | One approved catalog with live reads and provisioning disabled |
| M18.2 | M18.1 | Selected inventory reconciled across all clients, with exclusions |
| M19.1 | M18.1 | Optional one-request worker for an exclusive subtree |
| M20.1 | M17.2 and M18.1 | Huron role mapping and authorization contract for native operations |
| M20.2 | M20.1 | Polaris authorizer and private Huron decision service on disposable resources |
| M20.3 | M20.2, plus M19.1 if Huron creates the trial registration | Provider evidence, then controlled activation |
| M21.1 | M18.2, plus each selected optional capability | Separate recovery and release result for each capability |

After M18.1 the team can prepare M18.2, M19.1 and M20.1 independently.
An operator can supply a disposable registration for M20 without deploying M19.
Run the M21.1 discovery checks during M18.2. Record that checkpoint once the selected inventory passes.
Repeat M21.1 after each later activation. If an optional trial fails, preserve the last verified configuration.

## M17 — Establish the baseline

### M17.1 Inventory and restore

Recheck the [20 December observations](../IMPLEMENTATION_PLAN.md#local-rollout-baseline-2026-12-20).
Identify the Datalake Compose project under ignored `.local/datalake/`, the Polaris and RustFS cluster and the original web entry point.
The last inspection found Polaris enabled without bindings or readers. Check the live configuration before planning any change.
Keep the database topology. Exclude NFS, Solr, Ossie, Airflow and database consolidation.

1. Identify the target by instance ID, Compose project, cluster, context and namespace. Compare each value before any change.
2. Record immutable image IDs, database versions, owners, extensions, schema revisions, persistent volume IDs and enabled modules.
   Compare Huron with the [migration chain](../migrations/versions). The site runs `0012_asset_search`.
   The [group deadline migration](../migrations/versions/0013_provision_group_deadline.py) is pending on site.
   Record the active authorization revision and configuration references.
3. Check `/healthz` and require 200 from `/readyz`. Read `GET /api/v1/capabilities` after sign-in.
   Probe the actual origin from the API network and the planned worker network.
   Use an [HTTPS origin or reviewed loopback](../src/huron/applications/polaris/transport.py) without a path. Host loopback alone cannot prove container access.
4. Check the Polaris realm, advertised Icechunk routes, supported formats and RustFS credential settings.
   Compare installed versions with the [isolated companion](../deploy/polaris/README.md#run-the-check). Never assume its `HURON` realm or replace the installed images to match.
5. Inventory through published interfaces. Select one reviewed catalog and a small namespace subset. Reserve separate disposable resources and exclusive storage prefixes.

Keep one private inventory row per object. Use the same keys for the later comparisons.

| Record | Fields |
| --- | --- |
| Huron | Organization, catalog and namespace IDs, local path, binding revision, parent revision and fingerprint |
| Polaris | Deployment, realm, catalog, ordered namespace components, kind, name, identity evidence and Iceberg UUID where applicable |
| Storage | Prefix reference, registration status, engine initialization status, snapshot ID and a repeatable sample where available |
| Authority | Existing writers, role owners, who can replace objects or transfer grants, approval reference, inclusion or exclusion reason |

Follow the [release procedure](../docs/operator.md#promote-a-release) to coordinate a recovery point with the storage owners.
Pause writes and issuance. Drain outstanding work. Back up Huron, Keycloak and Polaris databases, roles, grants and configuration.
Store backups and recovery locations privately.
Restore into isolated services with no path to production writes or issuance.
Compare accounts, ownership, permissions, records, revisions, registrations and audit history. Test reconnects and a disposable write on the restored copy.
Compare the source inventory again. Explain any drift before proceeding.
Stop the affected work if identity, routing, ownership or recovery remains uncertain.

### M17.2 Company identities

Check existing users in Keycloak `company` first. Preserve the `master` administrator.
Create only a missing intended account. Complete the password setup and required actions privately.
Check the configured issuer, audience, allowed clients and `groups_pointer`. Supply an empty array for a user without groups.

Use separate sessions for each row. Run `datalake login`, `datalake whoami` and `datalake logout`. Repeat in the browser.
Compare the returned UUID with the [account recorded at exchange](../src/huron/applications/api/routes/v1/endpoints/auth.py) for the verified company issuer and subject.

| Account | M17.2 check | M18 check in the API, CLI and web |
| --- | --- | --- |
| Platform administrator | Can manage Constellation Insights and inspect platform grants | Can inspect bindings and read only approved native details |
| Organization Reader | Can browse but cannot administer the organization | Can read approved metadata. Binding management returns 403. |
| Signed in without grants | Can sign in. Protected catalogs stay hidden. | No protected names, counts or details. Direct catalog lookup returns 404. |

Repeat after sign-out, fresh sign-in and an application restart. Compare account IDs across sessions.
Recheck any group change with fresh authentication. Keep the existing group policy for discovery.

## M18 — Adopt existing metadata

### M18.1 One catalog

**Separate discovery from provisioning.** Add `polaris_provisioning_enabled` with a default of false.
Require both this setting and `polaris_enabled` for creation, retry, cancellation and worker dispatch.
Publish the effective value through `provision_enabled`. Keep caller privileges separate.
Update the API, worker configuration, deployment templates and both clients together.

Start with an [API test](../tests/unit/api/test_provisioning.py) for an administrator with a valid binding tag.
With provisioning off, reject creation before reserving a name. Check that no success event or remote call occurs.
Keep existing requests visible to authorized operators. Preserve uncertain reservations.
Test discovery with provisioning off, both features enabled and the entire module disabled.
Check that an older request cannot dispatch while provisioning is off.

Run the [disposable metadata checks](../tests/integration/test_polaris_metadata.py) first.
Include stale binding, same-name replacement and denied sibling cases. Use the current installation only for reviewed adoption and smoke checks.

**Map the hierarchy.** Start with the organization slug and local names from M17.
Create only missing local records. Select `--backend polaris` to skip filesystem work.
Use a separate [target JSON file](../src/huron/applications/api/routes/v1/schema/bindings.py) for each claim.
Supply `deployment`, `realm`, `catalog`, `identity` and `namespace`.
Use `[]` for the catalog. Each child adds one component. For example, `["wind.10s", "past"]` has two levels.

Use the following [CLI sequence](../tests/unit/cli/test_hierarchy.py) one operation at a time.
Set each tag variable from the unquoted `etag` after reviewing the corresponding result.
Repeat the three namespace commands for each level, starting at the root.

```sh
datalake create catalog "$catalog" --org "$org" --backend polaris
datalake -o json get binding "$catalog"
datalake set binding "$catalog" --file "$catalog_file" --etag "$catalog_tag"
datalake create namespace "$catalog.$path" --backend polaris
datalake -o json get binding "$catalog" --namespace "$path"
datalake set binding "$catalog" --namespace "$path" --file "$namespace_file" --etag "$namespace_tag"
```

Compare IDs and the full target before each change. Skip exact matches. Stop on conflicting ownership or changed identity.
Read each child's tag after linking its parent. A stale tag requires another review.
The [binding](../src/huron/core/lake/bindings/operations.py) stays `unverified`. Relinking advances revisions and can hide local descriptions.

**Restrict the metadata service.** Have the Polaris operator check the inventory and effective grants.
Apply the [reader grants](../deploy/polaris/README.md#native-metadata) with one dedicated principal per catalog.

- Grant `NAMESPACE_LIST` on the catalog and `NAMESPACE_READ_PROPERTIES` and `TABLE_LIST` on approved namespaces.
- Give each nested namespace its own `detail_role` with only its exact namespace property grant.
- Grant `TABLE_READ_PROPERTIES` individually. Pin each Iceberg UUID. Icechunk continuity depends on the exact grant disappearing on replacement.
- Exclude inherited object reads, mutations, data access, vending, delegation and grant management.
  Retire old roles on replacement. Require new independent approval. Exclude any scope that permits silent grant transfer.

Check `polaris_enabled: true`. Configure [`polaris_readers`](../src/huron/applications/api/readers.py) with the local IDs, native components, identities, roles and approved objects.
Supply the secret through the named API environment variable only.
Keep provisioning and tool access off. Check that both clients report provisioning as unavailable.

**Pilot acceptance.** Apply the M18.2 checks below to the first catalog before expanding, provisioning or preparing direct access.
Require approved list and detail reads across all clients, hidden siblings, continued local access during failure and unchanged native data.

### M18.2 Selected discovery scope

Repeat the pilot for each selected catalog. Record exclusions and reasons.
Check `datalake get hierarchy` and `datalake get native` against the corresponding API results and browser pages.

```sh
datalake get hierarchy "$catalog" --namespace "$path"
datalake get native "$catalog" --kind namespace
datalake get native "$catalog" --namespace "$path" --kind icechunk
datalake get native "$catalog" --namespace "$path" --kind iceberg
datalake get native "$catalog" --namespace "$path" --kind "$kind" --name "$name"
```

| Check | Expected result |
| --- | --- |
| Authorized list and detail | Only approved, listed entries with successful detail checks appear. Hidden siblings affect neither names nor counts. |
| Empty, unlinked, disabled | An empty list returns 200. Both other states return 409. Check `linked` and the deployment modules to distinguish them. |
| Unavailable reader | Interrupt a configured reader in isolation. Expect 503 on native reads and continued local reads and search. |
| Capacity | Allow at most 32 namespaces per catalog and 100 names per format per namespace. Include unapproved siblings in the scan budget of 16 pages of 100 within ten seconds. |
| Paging | Use the same account, query and API process. A [cursor](../src/huron/core/lake/native/operations.py) lasts two minutes or one use. Restart the listing after eviction or restart. |
| Disclosure | Inspect responses, browser traffic, logs and cursors for native credentials, private locations and hidden names. |

If useful, create local asset descriptions with an explicit schema version, opaque reference, namespace ID and current binding revision.
Check asset search separately from native discovery. Hide relationships when either endpoint is hidden.
Repeat the M17.2 account matrix. Compare all original registrations, UUIDs and storage samples.
Run the discovery checkpoint in M21.1 before accepting this release.

## M19 — Enable controlled registration

### M19.1 One approved request per worker invocation

**Resolve delayed authorization first.** Test Huron grant removal before dispatch, during inspection and after committed dispatch.
Expect cancellation if revocation wins. After dispatch, allow completion and hide the result from callers who lost access.
Test expired group evidence with the Huron grant unchanged. Removing a Keycloak membership alone cannot update the stored actor.

For `oidc_groups`, carry the verified Huron expiry from [authentication](../src/huron/applications/api/authorization/actors.py) into each durable request.
Store the deadline without the token. Use the earliest of company expiry, 15 minutes from issue and the Huron lifetime from issue.
Add a migration from the actual head, update the [request model](../src/huron/core/lake/provision/models.py) and both stores, and test [worker ordering](../tests/contract/test_provision.py).
Check the deadline before inspection and again under the dispatch locks after any wait.
Cancel pending group requests with missing or expired evidence. Require a new authenticated request and operator approval.
Test expiry exactly at the deadline, during inspection and across a worker restart.
Preserve inspection of committed dispatches even when the original evidence expires.

1. Reserve an exclusive disposable subtree under a linked namespace. Check that no other writer can replace children or copy receipts.
2. Check the [worker permissions](../deploy/polaris/README.md#hierarchy-requests) and database grants. Use a separate principal restricted to that parent.
   Inspect all outstanding requests. Enable provisioning on the API and worker for the trial. Run only the specific request under review.
3. Request one namespace and one Icechunk registration separately. Use the reviewed parent tag for each request.
   HTTP 202 means Huron reserved a local name. Retain its request ID.
4. Check the ID, parent UUID, binding fingerprint, kind, child name and approved location privately.
   Set the [worker inputs](../deploy/polaris/README.md#run-a-single-provisioning-request) only for that invocation. Omit the location for a namespace.
5. Run the [worker](../src/huron/applications/polaris/worker.py) separately from the API and web. Read the durable status after each run.

```sh
# Administrator session
datalake create provision "$catalog" "$path" "$name" --kind "$kind" --etag "$parent_tag"
# Isolated worker environment with the exact approval
uv run --offline --no-sync python -m huron.applications.polaris.worker
# Administrator session
datalake get provision "$catalog" "$path" "$request_id"
```

| State | Recovery action |
| --- | --- |
| `pending` | Correct an outage and recheck approval, or cancel before dispatch. Revocation that wins the dispatch race must prevent creation. |
| `dispatched` | Allow a committed operation to finish. Restart with the original approval for inspection only, even after a lost reply. |
| `blocked` | For `missing` or `unknown`, run `datalake set provision "$catalog" "$path" "$request_id" --etag "$parent_tag" --retry`. Run the original worker again for inspection only. Keep conflicts reserved for independent review. |
| `applied` | Check the exact target and receipt. Link a new namespace separately. Approve reader access separately for each registration. |
| `cancelled` | Check that no dispatch occurred. Require a new review for any new request. |

Never replay creation or unlink an uncertain parent. Simulate a lost response and restart on disposable resources.
Compare preexisting registrations after the trial. An applied Icechunk request establishes registration only. Initialization belongs to M20.3.

## M20 — Let Polaris ask Huron for authorization

### M20.1 Define one role mapping for discovery and data

Keep the existing `oidc_groups` configuration. Keycloak authenticates the user and supplies LDAP group names in the signed OIDC claim.
Huron maps those groups to current scoped roles. Polaris enforces Huron's decisions and issues short storage leases.
RustFS enforces the lease when the engine accesses storage.

| Effective Huron role | Scope | Access to enabled native resources |
| --- | --- | --- |
| No applicable role | None | No discovery, data reads or writes |
| Reader | Organization | Discover metadata and read data |
| Contributor | Organization | Reader access plus data writes and supported commits |
| Catalog Admin | Named catalog | Contributor access and existing catalog management operations |
| Org Admin | Organization | Catalog Admin access across the organization |
| Platform Admin | Deployment | Administrative and data access within the enabled deployment |

Apply the [existing role scopes](../src/huron/core/security/rbac/roles.py). Reader and Contributor cover all current and future catalogs in their organization.
Review the impact on existing groups before activation. A catalog administrator's role alone gives no access to sibling catalogs.
For example, an existing Reader group can discover a repository in M18.
Once M20 enables that repository, the same group can read its arrays without another grant.

Keep discovery, read, write and administration distinct operations in the authorization contract.
Use one role assignment for the applicable operations. Defer separate discovery and data grants until a use case requires them.
A role cannot enable a disabled format, authorize a replacement registration or bypass the M19 worker.
Keep service credentials separate from user roles. The metadata service cannot obtain storage leases.

**Contract tests.** Exercise each row with real group claims, inherited roles and overlapping grants.
Check a second catalog in the same organization and a hidden catalog in another organization.
Remove one of two grants and check the remaining authority. Remove the final grant and require denial at the next decision.
Test missing, malformed, empty and expired group claims. Reject untrusted clients at exchange.

### M20.2 Integrate Polaris with Huron

**Implementation.** Use the `PolarisAuthorizer` interface in the local Polaris fork at `950625734`.
The fork's `OpaPolarisAuthorizer` sends object names and parents and replaces native role checks.
A name and location cannot distinguish a replacement Icechunk registration.
Prove the proposed adapter can identify the exact resolved object before enabling it.

1. Authenticate the Polaris service to a private Huron decision endpoint. Authenticate the tool user separately.
   Define how the adapter presents verifiable, audience-bound evidence of the original caller to Huron.
   Reuse the [company identity checks](../src/huron/core/security/broker/company.py) and the group evidence deadline.
   Reject caller-supplied role lists, unsigned group headers and identity from a username alone.
2. Send the requested action, realm, catalog, ordered namespace, format, object name and resolved identity with a request ID.
   Derive the deployment from the authenticated service. Bind the decision to that caller, operation and exact resource.
3. Add a reverse lookup to the [binding port](../src/huron/core/lake/bindings/models.py) and [both stores](../src/huron/core/metastore/bindings/store.py).
   Resolve one current Huron catalog and namespace. Check the parent and binding revisions, exact registration and exclusive storage prefix.
   Pin the Iceberg UUID. For Icechunk, prove continuity across deletion and recreation with the same name and prefix.
   Deny missing, ambiguous or stale mappings.
4. Use Huron's current policy, grants and local records to decide each request. Avoid a recursive call to Polaris.
   Return an allow or deny decision. Keep storage credentials out of Huron.
   Record a safe correlation ID, actor ID, action, scope and outcome. Omit tokens and raw claims.
5. Require a fresh decision for initial issue, each renewal and native commits.
   Recheck authority and identity after credential generation before releasing the lease.
   Deny on timeout, invalid response or policy mismatch. Never reuse an earlier allow decision.
   Keep authorization transactions separate from network calls.

**Isolation trial.** The fork selects an authorizer for the service in `ServiceProducers.java`.
Use isolated services first. Check that metadata principals, provisioning workers and other existing callers retain their intended restrictions.
Test that the adapter preserves the exact object checks for the M18 reader and the M19 worker.
Check each format for any additional changes needed between the authorization decision and delivery of credentials.
Test wrong audiences, expired evidence, cross-account reuse, relinking, replacement, revocation during issuance and Huron outages.
The [legacy broker](../src/huron/applications/polaris/broker.py) cannot establish acceptance for this integration.
Keep tool access off if the adapter cannot preserve these boundaries.

### M20.3 Qualify the provider before activation

Use an isolated Huron store and a test Polaris instance with disposable registrations and prefixes on the target provider.
Use the existing Keycloak sign-in path and distinct trial credentials. Check that test credentials cannot reach existing data.
Add end-to-end tests that trace issue, renewal and denial through Polaris to Huron.
Extend the [engine helper](../tests/support/polaris_icechunk.py) with a renewal callback to the authenticated client.
Test the installed engine's ability to replace credentials during an operation before scheduling the full trial.
Record Polaris, RustFS, Icechunk and Zarr versions. Inspect each repository before opening it. Initialize only a new, empty trial prefix.

1. Write a deterministic array spanning multiple chunks. Record shape, type, selected coordinates, expected values and committed snapshot ID.
2. Keep one engine operation active through at least two successful lease renewals.
   Check the account, registration and prefix on each renewal. Exercise expiry during I/O and loss of authorization.
3. Open the same snapshot with a reader in a fresh process. Compare values and snapshot ID.
   Deny reader writes and adjacent prefixes. Test same-name replacements at the original and a different prefix in isolation.
4. Revoke the last effective Huron group grant immediately after renewal. Measure from committed revocation to storage denial with a monotonic clock.
   Bound the commit with timestamps before and after the change. Use the earlier timestamp for a conservative upper bound.
   Record the last success, first storage denial and a successful control read of the same object at denial.
   Check denial of both new issue and renewal. An outage cannot prove expiry.
5. If the site selects Iceberg, test a reader and a native writer commit on a disposable table.
   Check the UUID and write paths. Require a fresh Huron decision for the commit. Test that a Reader receives only read credentials.

**Measure two different delays.** Limit each lease to 12 seconds. Require storage denial within 15 seconds of committed Huron grant revocation.
Include propagation and clock differences. Measure LDAP membership removal separately with an unchanged Huron grant.
Existing group evidence can remain valid for up to 15 minutes from issue, subject to earlier expiry.
Check denial with fresh claims and at the original deadline. Measure outstanding lease expiry separately.
If renewal or the provider bound fails, keep normal issuance disabled.
Do not reuse a prefix while any lease can work. A different lifetime requires a design decision and matching implementation.

After qualification, pause writes, worker dispatch and issuance. Reconcile pending requests. Check for drift since rehearsal.
Deploy the tested adapter and decision service with the existing group policy. Enable only qualified scopes.
Repeat M20.1 role checks, sign-in, metadata reads and tool operations on the target before reopening writes.
If activation fails, stop issuance and wait for existing leases to expire.
Restore the previous Polaris and Huron configuration with native tool access off. Retest discovery and any active registration workflow.
Use a [higher revision](../docs/operator.md#authorization-revisions) for any rollback that changes Huron authorization settings.

## M21 — Prove operation and recovery

### M21.1 Repeat the checkpoint for each release

Have another operator follow the [site procedure](../docs/deployment/local-polaris.md) using versioned templates and private configuration references.
Include the exact target selection, image IDs, setup commands, expected results, suspension, restart and recovery commands.
Keep secrets, private locations, raw dumps, receipts and token material outside the repository.

1. Repeat setup. Compare IDs, grants, revisions, bindings and audit entries. Expect no duplicate writes or grants.
   Recreate application containers on the same volumes. Check readiness, fresh sign-in, approved reads and each enabled operation.
2. Stop provisioning and Polaris lease issuance independently. Test reader interruption and module disablement separately in isolation first.
   For M20, interrupt the Huron decision service. Check that Polaris denies new leases and renewals until service resumes.
   Check that local metadata, claims and pending requests survive. Restore the reviewed configuration and repeat the access checks.
3. Save the current inventory and a coordinated backup for this checkpoint. Restore in isolation.
   Compare the restored inventory with that backup's inventory. Explain differences from M17.
   Include revocations, audit history, pending requests, registration identities, table UUIDs, snapshot IDs and sample values.
   Use an authorized storage owner for data checks outside Huron's enabled scope.
4. Record whether the original warehouse remained in place. Claim storage-loss recovery only after a separate warehouse backup and restore trial.
   Test the existing web selector in both directions. Changing the entry point leaves metadata and native writes intact.
5. Before any [recovery switch](../docs/operator.md#recover-a-deployment), stop writes, dispatch and issuance. Drain outstanding leases.
   Reconcile later writes, revocations, request receipts and native changes. Preserve the failed state for inspection.
   Resume only after the restored services pass the enabled checks.

Record one result per row in [§13](../IMPLEMENTATION_PLAN.md#13-definition-of-done) for each checkpoint.
Use **passed**, **blocked** or **deferred and disabled**. Record untested recovery boundaries explicitly.

| Capability | Minimum evidence beyond the common restore checks |
| --- | --- |
| Read-only discovery | Reviewed inventory, three account outcomes, provisioning off during discovery trials, pagination, outage and recovery, unchanged native data |
| Registration | Two approved requests, one dispatch each, denied and expired requests, grant revocation, restart and lost-response reconciliation |
| Icechunk data access | Same group grant for discovery and reads, Contributor writes, chunk values, persistent snapshot, renewals, prefix isolation and measured revocation |
| Iceberg tool access | Independently approved UUID, authorized read and commit, isolation, renewal and measured revocation |

### Verification commands and evidence

Follow [§10](../IMPLEMENTATION_PLAN.md#10-plan-wide-rules) for every implementation task.
Start with a failing behavior check or a reproducible configuration check.
Run `git diff --check`, check new files, run `make gate` and apply the relevant service, deployment, client and documentation checks.
Use disposable PostgreSQL 18 with `pg_trgm`. Report any skipped `pgvector` test separately.

Run these additional tests from the repository root for the relevant capability.
Use the [pinned companion images](../deploy/polaris/README.md#run-the-check) and the separate engine interpreter for direct access.

```sh
HURON_TEST_POLARIS=1 uv run pytest -ra tests/integration/test_polaris_persistence.py
HURON_TEST_POLARIS=1 uv run pytest -ra tests/integration/test_polaris_metadata.py
HURON_TEST_POLARIS=1 uv run pytest -ra tests/integration/test_polaris_provisioning.py
HURON_TEST_POLARIS=1 HURON_TEST_POLARIS_ACCESS=1 \
  HURON_TEST_ICECHUNK_PYTHON="$engine_python" \
  uv run pytest -raP tests/integration/test_polaris_access.py
```

The access test above exercises the direct-account broker.
Run the [company sign-in trial](../tests/integration/test_polaris_pilot.py) after building the web client.
Run the [private decision tests](../tests/integration/test_polaris_authorization.py) independently.
Build the modified Polaris server from the adjacent fork using the [adapter instructions](../deploy/polaris/decisions.md#run-the-adapter-trial).
The JAR must include the Icechunk extension and the Huron authorizer.

```sh
(cd web && npm run build)
HURON_TEST_POLARIS_PILOT=1 uv run --offline --no-sync pytest -ra tests/integration/test_polaris_pilot.py
uv run --offline --no-sync pytest -ra tests/integration/test_polaris_authorization.py
JAVA_HOME="$jdk21" HURON_TEST_POLARIS_JAR="$polaris/runtime/server/build/quarkus-app/quarkus-run.jar" \
  HURON_TEST_ICECHUNK_PYTHON="$engine_python" \
  uv run --offline --no-sync pytest -raP tests/integration/test_polaris_adapter.py
```

Use the [private listener configuration](../deploy/polaris/decisions.md) for deployment.
Require a nonempty selection. Separate companion results from the installed target results.
For each task, record date, source revision, environment, image IDs, commands, counts, skips, observed results, limits and independent reviewer.
Only the verifier marks a task complete. A skipped check cannot establish readiness.
