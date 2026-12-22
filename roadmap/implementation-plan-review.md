# Implementation plan review on develop

18 December 2026 · Huron `develop` at `a073409e` · [Execution plan](../IMPLEMENTATION_PLAN.md#11-milestones) · Design review only

**PostgreSQL 18 is the selected database.** The [18 December amendment](../IMPLEMENTATION_PLAN.md#amendment-2026-12-18--postgresql-18) records this decision.
The trials used 18.6. Huron and Polaris shared a database with separate schemas and logins.
The quality gate passed on the tracked snapshot. The optional vector search test skipped.

**The plan now requires two safeguards.** A request can outlive its grant, and an object name can outlive its owner.
Order sensitive writes with revocation. Require stable identity on retries, delayed reads and credential refresh.
The [API trials](#what-the-postgresql-probe-found) and [Polaris trials](#direct-access-and-replacement) show why.

The [6 December amendment](../IMPLEMENTATION_PLAN.md#amendment-2026-12-06-manage-raw-collection-metadata) retires POSIX ACL enforcement and file commits.
The [12 December amendment](../IMPLEMENTATION_PLAN.md#amendment-2026-12-12-opt-in-raw-exports) restores opt-in directory provisioning.
The earlier ACL repair and push recommendations for `main` at `ca7cbf28` do not apply to `develop`.

Use [§12](../IMPLEMENTATION_PLAN.md#12-decisions-risks-and-deferred-validation) for open choices and deferred trials. The review changed no product code or deployment files.

## One controller, three deployments

The controller owns the logical hierarchy, collection metadata, metadata schema registry and role assignments.
It records what each asset represents and who can manage it.
Users and their tools manage data. Engines perform conversion, fusion and computation.

| Deployment | What one catalog can contain | Who handles data |
| --- | --- | --- |
| Filesystem only | File collections | An authorized owner prepares directories. Users add, replace and delete files directly. A separate service supports authorized reads. |
| Polaris only | Icechunk repositories and Iceberg tables | Polaris vends credentials. Tools access storage directly. No filesystem profile or directory worker is necessary. |
| Combined | All three kinds under the same catalog | Each operation uses the relevant backend. A Polaris outage should leave filesystem operations available. |

**File Collections** remains a proposed label for Raw. **Filesystem** names the backend.
Original, calibrated and derived describe processing level independently of format.
One controller can manage many organization-owned catalogs.

**Current gap.** The [capabilities route](../src/huron/applications/api/routes/v1/router.py#L46) always returns `modules=["raw"]`.
It reports file support from the configured profiles. A capability alone grants no access.
The [platform proposal](../docs/proposals/huron-platform/README.md#L70) and [deployment proposal](../docs/proposals/huron-platform/deployment.md#L112) give each catalog one immutable kind.
That choice conflicts with combined catalogs. Keep the [mixed catalog](polaris.md#L213) and select capabilities per deployment and binding.

**Proposed mapping.** Give each logical namespace and asset a stable local ID.
Record the backend, native identity, location and binding revision separately.
Let the controller manage the desired hierarchy. Record the actual remote objects that implement it.
Equal names or paths cannot establish identity. Stop on a conflicting registration or an uncertain replacement.
Start with explicit mappings and keep existing unbound records intact.

## What the PostgreSQL probe found

The [repeat run](prototypes/.work/pg18/repeat.txt) used PostgreSQL 18.6 at READ COMMITTED, migration `0007_browse_indexes`.
It reproduced the original PostgreSQL 16 findings on `develop`.
It waited for a blocked advisory lock on another connection before changing the state.
It checked the committed rows, assignment audits and access of the new grantee.

A second pass used the FastAPI routes in process, test identities and a separate transaction per request.
It paused the first request just before lock acquisition. The other requests ran to completion before it resumed.
Both passes used the real PostgreSQL locks.

| Priority | Change while the operation waits | Observed result | Recommended rule |
| --- | --- | --- | --- |
| High | Revoke Org Admin before [catalog deletion](../src/huron/core/lake/catalogs/operations.py#L154) obtains its lock. | `DELETE` returned 204. A platform admin then received 404 for the empty catalog. | Recheck the original ID and current privilege under the lock. |
| High | Revoke the grant manager before [group replacement](../src/huron/core/lake/organizations/grants.py#L263) obtains its lock. Leave the target list unchanged. | The grant returned 200 with a matching `previous_groups=[]`. The new reader's `GET` changed from 404 to 200. | Resolve authority again after the wait. A matching group list only protects the target list. |
| High | Delete and recreate a catalog under the same name during [schema assignment](../src/huron/core/lake/catalogs/operations.py#L187). | Without a tag, `PUT` returned 200 and changed the replacement to version 2. The original tag gave 412 and left it at version 1. | Reject an ID change even for an untagged request. Require the reviewed revision for edits. |
| Operational | Start with declared reader groups `old → new → new → old`. | The repeat changed nothing. The last startup restored `old`. | Choose one reconciliation writer or reject stale configuration generations. Define intentional rollback separately. |

The domain probe grouped deletion and recreation in one transaction. Separate `DELETE` and `POST` requests reproduced the same result.
The API grant case assigned Reader in `directory` mode. The domain probe also reproduced the issue with Catalog Admin in `oidc_groups`.
In both API revocation cases, the revoked actor's fresh `GET` returned 404 before the pending write succeeded.
The [schema route](../src/huron/applications/api/routes/v1/endpoints/catalogs.py#L103) permits an omitted tag.
The [CLI](../src/huron/applications/cli/commands/adm.py#L211) sends one. [Group preconditions](../src/huron/applications/api/routes/v1/schema/grants.py#L30) are also optional.

**What already works.** Two assignments produced versions 2 and 3 with an audit chain from the base through A to B.
A stale tag gave 412. Revocation before assignment gave 404 and demotion to Reader gave 403.
Two group replacements left only the second group. With the original empty list, the second request returned 409 and the first group remained.
The earlier duplicate-version and combined-grant findings apply to `main` only.

Use one [adapter lock key](../src/huron/core/metastore/postgres.py#L37) for each catalog.
The former SQL example acquired a separate lock for the same ID during the test. [Section 7](../IMPLEMENTATION_PLAN.md#7-persistence) now uses the adapter key.
After waiting, read by original ID and use a fresh [authorizer](../src/huron/core/security/rbac/authorize.py#L68).
Check the expected revision before mutation. Reject a missing or replaced target without a success audit.
For remote calls, release database locks before I/O. Recheck identity, binding revision and authority before returning delayed results.

### Order authorization and revocation

The [15 API schedules](prototypes/.work/pg18/authorization.txt) used direct accounts in `internal` mode and signed group claims in `oidc_groups` mode.
They exercised catalog deletion and delegation of Catalog Admin. Each request used its own transaction.
The experimental adapter added a transaction lock per organization and a fresh privilege check after the wait.

| Order | Result |
| --- | --- |
| Revocation first, existing code | Four writes succeeded after the manager lost access. |
| Revocation first, experimental lock and check | All four writes returned 404. Only the revocation appeared in the audit log. |
| Write first, experimental lock and check | All four revocations waited. The write committed before the revocation. |
| Recheck only, then pause | Revocation still preceded three successful writes. The group replacement path already holds a bootstrap lock at this point. The probe excluded that pair. |

**Recommendation.** Require a common ordering for a sensitive mutation and every grant change that can invalidate it.
The lock winner determines the order. A request that loses authority before its turn must leave no change or success audit.
The prototype covered one organization and two operations. Test platform grants, competing lock orders and throughput before selecting the lock scope.

## Direct access and replacement

The [mapping prototype](prototypes/.work/pg18/mapping.txt) let two transactions claim the same free remote catalog.
One committed and wrote one audit entry. The unique constraint rejected the other with SQLSTATE `23505`.
Map that specific conflict to HTTP 409. Bind a remote target to its deployment, realm and catalog.

A delayed page passed a name, target and version check after deletion and recreation.
Checking the original local ID rejected it. Relinking invalidated the old revision.
The simulated cursor rejected nine changes of scope before any remote call.
Simulated outages left filesystem operations available. Disabled backends received no calls.

The real directory queue exposed a separate issue in the simulated combined catalog.
An unconditional reservation for a Polaris namespace created a filesystem request under a ready parent.
A pending parent blocked it. Selecting the backend first avoided both effects.

### Credentials and native identity

The [live trial](prototypes/.work/polaris-pilot/results.txt) used disposable Polaris and RustFS instances, table grants and test objects.
It covered Iceberg tables and Icechunk repositories. It did not connect Huron roles to Polaris.

| Test | Result for both formats |
| --- | --- |
| Metadata principal | Metadata read returned 200 without credentials. Delegation and renewal returned 403. |
| Reader and writer | The reader could read its object. Only the writer could write it. Other tested prefixes denied access. |
| Revoke data access | Renewal and delegated reads failed with 403. An existing credential still read the object. |
| Expire the credential | With a 12-second test lifetime, both old reads failed after expiry. Fresh authorized controls returned 200. The default trial advertised about one hour. |

**Identity.** Iceberg exposed a different table UUID after recreation.
Icechunk returned identical metadata for a new registration at the same name and location.
The old table-specific writer lost access. A still-authorized administrator could follow the same refresh route to a replacement prefix.
Require independent proof of identity before refresh. Otherwise block reuse until an operator approves a new binding.

**Failure handling.** Disabled Icechunk returned 406. A test configuration returned 200 with no credentials.
Failed vending during creation returned 400, yet the registration existed.
Check registration identity before retrying. Never infer data access from a successful metadata response.

## PostgreSQL 18 deployment evidence

The [shared database trial](prototypes/.work/polaris-pilot/jdbc18.txt) ran both migration tools and both runtimes on PostgreSQL 18.6.
It used four non-superuser logins, separate `huron` and `polaris_schema` schemas, and no relations in `public`.
PostgreSQL denied cross-schema reads and deletes. Neither runtime could create tables.
Huron reconnected with the same catalog ID. A new Polaris process recovered both formats, issued working credentials and accepted another registration.

The [restricted-role trial](prototypes/.work/pg18/isolation.txt) isolated two setup requirements.

- Huron's migration owner needed database `CREATE` even with a precreated schema. Grant it for migration and revoke it afterward.
- The shared trial installed `pg_trgm` in `huron`. A separate trial put it in an administrator-owned `extensions` schema.
  Schema usage alone left the index operator class and fuzzy search operator unresolved.
  Migration and fuzzy search both passed with `huron, extensions` on each Huron role's `search_path`. Exact search alone missed the problem.

The [restore trial](prototypes/.work/polaris-pilot/restore18.txt) used a logical dump and a fresh database on the same PostgreSQL 18.6 cluster.
All 23 table names, owners and row counts matched. Both services retained their identifiers and wrote only to the restored database.
Cross-schema operations still failed. The default restore changed the owner of `pg_trgm` to the restoring account.
The [second restore](prototypes/.work/polaris-pilot/restore18-owner.txt) prepared the schema and extension under `huron_owner` and excluded those two objects from the restore list.
It preserved extension ownership and passed the same checks.
Both trials retained cluster roles and object storage and reapplied connection rights and search paths.

The [development stack](../docker-compose.yml#L9), [application stack](../docker-compose.app.yml#L28), [CloudNativePG configuration](../deploy/argocd/postgres.yaml#L17) and [test fallback](../tests/support/postgres.py#L27) still target 16.
During implementation, change both Compose mounts to `/var/lib/postgresql` with new volumes.
Check the operator image and extensions. Rehearse migration from an existing cluster before rollout.
These trials used fresh PostgreSQL 18 databases.

## Recover directories and preserve user files

[Open the offline access walkthrough](prototypes/ownership-demo.html) to compare a role change, a writer group change and credential expiry.
The Polaris example assumes that a role controls new requests and existing credentials work until expiry.
The live trial showed this expiry behavior on test storage. The role mapping remains open.

The [filesystem owner](../src/huron/applications/storage/owner.py#L29) sets the writer group and mode on managed directories.
It uses [2750 for parents and 2770 for collection roots](../src/huron/core/lake/storage/models.py#L39), including drafts.
[Direct NFS rights](../docs/proposals/huron-platform/raw.md#L67) depend on the client's effective groups.
The organization's writer group can write to every ready collection on that export, including drafts.
Catalog grants cannot isolate sibling catalogs on the mount.
A Huron admin can lack write access. Someone without a Huron role can retain it.
Huron checks grants and visibility for [mediated reads](../src/huron/core/lake/storage/operations.py#L83).
Report unreadable files to their owners. Leave user permissions intact.

A platform admin can bind an empty organization to an approved profile.
The creating transaction reserves each managed directory by resource ID.
A single fenced owner checks the ancestors and inode receipt. Bound activation waits for a ready directory.
Unbound records retain their metadata workflow. Deletion stays blocked for reserved resources.

**Local replay result.** I repeated directory preparation after a simulated interruption before the database recorded readiness.
The worker preserved a replacement file's inode, contents and `0600` mode. After user removal the file stayed absent.
The worker refused an existing directory without a receipt and a replacement root with an old receipt.
This used a temporary local directory and one OS identity. It cannot establish NFS behavior across hosts.

**Separate identities.** The [Linux trial](prototypes/.work/identities/results.txt) used five non-root identities on temporary storage.
A second writer could delete and recreate a private file despite denied reads and in-place writes.
A reader in the writer group needed a separate read-only mount.
An existing process retained its groups. An open handle could still write after the owner restricted the directory.
The owner lock transferred after process exit. A nonempty directory resisted deletion.
Real NFS mount loss and cross-host fencing remain untested.

**Earlier tus direction.** On `tusd-integration` at `41a5ea7e`, the 13 November revision of ADR 0008 separates transfer from publication.
A private upload becomes a sealed object. One service writer accepts a request, replays each entry and records the outcome by request ID.
The earlier push experiment on `main` assumed cooperating writers. Its passing cases excluded independent direct writers.
Replaying an accepted deletion on a shared path could delete a user's later replacement.

Keep recovery for directory requests. Leave interrupted direct copies to the user's transfer tool.
A metadata version conveys no guarantee about file contents.
If unmounted users need resumable uploads, evaluate tus separately with a private destination and explicit handoff to the user.
Require a clear publication owner before any service can overwrite or delete files.
The [branches diverge at migration 0003](../docs/proposals/huron-platform/README.md#L155). Any future transfer service needs its own migration design.

## Metadata, relationships and search

Follow the [ontology note](ontology-options.md#L145). Keep three contracts separate.

- The registry checks descriptions against JSON Schema. Preserve catalog defaults, collection pins, inline overrides and explicit inheritance.
- Ossie is the intended interchange format for concepts and relationships. Version definitions and field mappings independently of the registry.
- Backend schemas describe array structure and table columns. Engines and native tools own their data operations.

Clients can assert equivalence or derivation with author, evidence and input IDs.
An equivalent representation and a calibrated derivative can refer to the same instrument.
Reproducibility also requires exact input versions and retention. A mutable file path alone cannot supply either.

**Mapping pilot.** Use [Ossie ontology 0.2.0.dev0](https://apache.googlesource.com/ossie/+/HEAD/ontology/ontology.md) for this experiment.
The [in-memory trial](prototypes/.work/develop/discovery.py) checked four synthetic descriptions against three registry versions in two series.
A separate SQL trial used synthetic rows and a [mapping fragment](prototypes/.work/pg18/instrument.yaml).
The caller supplied visible records to the view. The trial did not run an Ossie consumer.
After a field rename, [versioned mappings](prototypes/.work/pg18/instrument.txt) retained all four matches. Mapping every record through the latest definition retained one.

**Search pilot.** The [PostgreSQL trial](prototypes/.work/pg18/search.txt) compared Huron discovery with a stale SQL copy.
Four collections represented a file collection, its Icechunk equivalent, a calibrated Icechunk derivative and an Iceberg summary.
A fifth represented a hidden draft. The model used synthetic relationships and no live Solr or Ossie service.

- After revocation, the stale first page contained only the hidden summary and draft. Filtering that page returned zero results.
- Applying current grants before pagination gave two results and then one. The old cursor failed and both hidden suggestions disappeared.
- Checking both endpoints kept two visible relationships. Counts excluded hidden records.
- Rejecting stale versions hid a wrong result after an instrument change. It also missed a new match when the instrument changed back.
  Rebuilding restored matching pages, counts and relationships.

Require a freshness check for the complete result. Fall back to PostgreSQL when a delayed index cannot answer accurately.

The [search amendment](../IMPLEMENTATION_PLAN.md#amendment-2026-12-12--search-and-openshift-scaling) explicitly defers Solr.
Keep PostgreSQL authoritative for metadata, permissions and audit. Evaluate Solr as a rebuildable index under a proposed amendment.
Apply visibility before ranking, pagination, counts, facets and suggestions. Check both endpoints for traversal and export.
Semantic labels confer no storage rights.

## Proposed changes to the roadmap

| Plan and roadmap | Decision to carry forward |
| --- | --- |
| §§1–2, D-1–8, §§4–5 | Replace the NFS-only overview with the three deployments. Keep metadata lifecycle and concurrency. Specify backend bindings separately from activation. |
| D-9–12, §7, [management clients](../IMPLEMENTATION_PLAN.md#amendment-2026-12-12-management-clients) | Keep the five roles, scoped grants, account identity and authorization modes. Keep API writes from web and CLI. Specify how authority changes during waits. |
| D-13–16, §§5, 8–9 | Preserve [independent schema versions](../IMPLEMENTATION_PLAN.md#amendment-2026-12-12-independent-organization-schemas). Decide which descriptive fields and pins apply to analytical assets. |
| D-17–23, §6, old storage milestones | Mark push, ACL repair and file inventory work historical. Carry forward directory ownership, read service and explicit recovery. |
| [Phase N](polaris.md#L417), §§4, 7–9 | Keep the full rename outside this work. [13 December](../IMPLEMENTATION_PLAN.md#amendment-2026-12-13--cli-name) chose the CLI name `datalake` and retained package, OIDC, environment and state names. [API settings](../src/huron/applications/api/settings.py#L197) already include `datalake_name`. |
| [Phases 1–3 and 5](polaris.md#L426) | Keep explicit links, bounded metadata reads and server-side credentials for browsing. Move direct-client experiments before approval of the access design. Keep data credentials out of the web client. |
| Search and discovery | Add a versioned Ossie example and test a Solr projection against current PostgreSQL visibility. Decide on production search separately. |

### Decisions and follow-up tests

1. **Write ordering.** Apply the agreed order in D-31. Test authority from platform grants and contention across organizations.
2. **Backend ownership.** Decide how the controller adopts existing namespaces and verifies replacement. Decide how many links to allow and where to host realms and databases.
3. **Data access.** Define which user or workload may request each privilege and the maximum acceptable delay after revocation.
   Measure policy propagation and credential expiry together on the intended storage provider.
4. **Filesystem access.** Decide whether every writer may change files across sibling catalogs on an export.
   Test a disposable NFS export with mount loss and stale workers. Upload services remain outside the plan.
5. **Discovery.** Decide which descriptive pins apply to analytical assets and whether visibility varies within a catalog.
   Test an Ossie consumer and a live Solr rebuild against the same PostgreSQL results.

### Reproduction

Run from the repository root on `a073409e`. The scripts and detailed results are local, ignored review artifacts.
They use temporary storage and cached images. The database runner rejects other major versions.

```sh
p=roadmap/prototypes/.work
.venv/bin/python -B "$p/pg18/gate.py"
.venv/bin/python -B "$p/pg18/probe.py" repeat mapping authorization isolation search instrument
.venv/bin/python -B "$p/polaris-pilot/probe.py"
.venv/bin/python -B "$p/polaris-pilot/jdbc18.py"
.venv/bin/python -B "$p/polaris-pilot/restore18.py"
.venv/bin/python -B "$p/polaris-pilot/restore18.py" --retain-extension-owner
.venv/bin/python -B "$p/identities/probe.py"
.venv/bin/python -B "$p/develop/replay.py"
.venv/bin/python -B "$p/develop/discovery.py"
node "$p/develop/view.cjs"
```

The [snapshot gate](prototypes/.work/pg18/gate.txt) passed 1,066 tests, including 65 contract tests. The separate integration tier passed all four tests.
The optional pgvector test skipped because the image lacks the extension. Schema comparison and downgrade passed.
Chromium completed the 17 guided actions at three widths in both themes.
