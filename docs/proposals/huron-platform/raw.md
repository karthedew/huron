# Raw storage and file access

[Design proposal](README.md) · [Deployment profiles](deployment.md) · [Console](console.md)

For the current deployment procedure, see [Optional NFS directories and downloads](../../operator.md#optional-nfs-directories-and-downloads).
The implementation uses one fenced owner with a volume lock, durable requests keyed by resource ID and explicit retry.
Request keys, leases, periodic checks, range reads and retirement below describe future work.
Test on your own disposable NFS export before using this with production data.

The owner process creates every directory from the organization through the collection.
Contributors copy bytes directly over NFS, including into drafts.
Org Readers use an authenticated read-only service. The storage design requires no ACLs.

```mermaid
flowchart LR
  Browser --> Web[SvelteKit server]
  Web --> API[Huron API]
  CLI --> API
  API --> DB[(PostgreSQL)]
  DB -->|Directory operations| Owner[Owner worker]
  Owner -->|Record outcome| DB
  Owner -->|Create and verify| NFS[(NFS)]
  API -->|Authorized listing or download| Reader[Reader service]
  Reader -->|Read-only mount| NFS
  Client[Contributor workstation] -->|Direct file copies| NFS
```

## Directory contract

Example for organization `helio`, [profile](deployment.md#configuration) `helio-nfs`, service UID 2100 and writer GID 4201.
The operator prepares a dedicated filesystem at `/lake`. Allow the owner to create the organization and the group to traverse the mount root.
Never make that root group-writable. The worker resolves the path from registered identifiers and the bound profile.

| Huron-managed path under `/lake` | Owner | Group | Mode | Group can |
| --- | --- | --- | --- | --- |
| `helio/` | 2100 | 4201 | `2750` | List and traverse |
| `helio/sun/` | 2100 | 4201 | `2750` | List and traverse |
| `helio/sun/psp/` and `…/psp/fields/` | 2100 | 4201 | `2750` | List and traverse, even where the namespace permits collections |
| `helio/sun/psp/fields/run042/` | 2100 | 4201 | `2770` | List, traverse, create, rename and remove entries |

The group digit `5` gives read and search permission on a directory. The group digit `7` adds write permission.
The last digit denies others. The leading `2` requests group inheritance via setgid.
Only the collection directory opens for group writes. Its parent protects the collection name.
See [Linux mode bits](https://man7.org/linux/man-pages/man7/inode.7.html) and [directory entry removal](https://man7.org/linux/man-pages/man2/unlink.2.html).

**Ownership stops at the collection root.** Direct copies normally create files and subdirectories under the copying user's UID.
Setgid helps preserve the group. It cannot force group-readable or group-writable content.
For cooperative clients aim for `0660` files and `2770` subdirectories.
A `0007` umask helps when programs request ordinary shared modes. A private source mode, preserved permissions or a rename can defeat that expectation.
See [directory creation](https://man7.org/linux/man-pages/man2/mkdir.2.html) and [file creation](https://man7.org/linux/man-pages/man2/open.2.html).
The console must explain an unreadable item and identify who can correct it. Never recursively rewrite user content.

### Deployment prerequisites

- Run one non-root worker identity per profile. Put it in the actual writer group. It must own the managed directories.
  Bind only approved profile IDs. Never accept a client-supplied UID, GID, export or absolute path.
- Use an isolated filesystem per organization for this design. Verify the expected export, a protected volume identifier, owner, group and mount flags.
  Refuse work on a missing mount, a different filesystem or an ordinary directory beneath a missing mount.
  Never adopt a path simply because it exists or is empty.
- Validate the effective pod identities, group inheritance, security policy and supplied group memberships on the target cluster.
  Avoid recursive ownership changes at mount time. Keep root squashing. See [Kubernetes security contexts](https://kubernetes.io/docs/tasks/configure-pod-container/security-context/)
  and [NFS identity mapping](https://man7.org/linux/man-pages/man5/exports.5.html).
- Restrict writer exports to managed clients with trustworthy identities. Verify effective GIDs on the NFS server.
  Test nested LDAP groups and users with many groups. Require stronger authenticated NFS identities where clients cannot be trusted.
  A name in a JWT proves no filesystem identity.

## Two independent access checks

Huron authorizes creation, policy, metadata, visibility, service reads and retirement.
NFS authorizes every direct copy using the actual client's identity. Neither system consults the other on a direct write.

| Person | Huron action | Direct write to a ready collection |
| --- | --- | --- |
| Contributor in `helio-contributors` | Create and edit, including drafts | Yes, when the mount presents GID 4201 |
| Contributor without that GID | Create and edit, including drafts | No |
| Writer group member with no Huron grant | No access in Huron | Yes, including drafts |
| Reader outside the writer group | List and download published files through Huron | No |
| Datalake Admin outside the writer group | Full Huron administration and service reads | No automatic mount rights |

In group mode, map the verified claim value for `helio-contributors` to Org Contributor in `helio`.
In internal mode, assign the account in Huron and enroll the person separately in LDAP.
The directory team controls membership in either case. Review membership against intended grants during onboarding, offboarding and periodic checks.
A reader who remains in the writer group still has direct write access.
For revocation, remove applicable Huron grants and LDAP membership. Verify refreshed client groups, tokens, sessions and existing open handles.
Do not promise immediate direct revocation. Disabling Raw in Huron also leaves direct mount rights intact.

## Creation, failure and recovery

Track metadata state separately from storage. A draft can have ready storage. An active record can have a storage fault.
Allow edits to metadata during an outage. Require valid metadata and ready storage for first activation.
An existing collection with no approved mapping stays **Unbound**. Disable file actions until reviewed.

1. The API checks scope, module, parent readiness, policy, name and any schema pin under the catalog lock.
   Commit the draft, name reservation, desired storage state, audit event and durable operation together.
   Return `201` with the collection ID, **Pending** storage and an operation ID. Never wait for activation.
2. Use one operation per resource and generation. Bind the client request key to actor, scope and payload.
   A repeated request returns the original outcome after authorization. A conflicting payload returns 409.
3. A worker claims the operation with a lease. Serialize changes per path and recheck the resource generation before mutation.
   Hold no SQL transaction over NFS. Do not allow cancellation or reuse while a worker might still write.
4. Open from a trusted directory handle. Verify each parent without following symlinks.
   Create the new directory privately, record its identity in a protected journal outside writable paths, then apply the group and final mode.
   Verify the observed filesystem, directory identity, UID, GID, type and mode before reporting **Ready**.
5. Record observed state and audit the outcome. The UI enables **Copy relative path** for writers when ready.
   A crash after the mode change can expose the path before the status changes.
   On retry, check the journal and directory identity. A timeout alone cannot prove failure.
6. Retry transient failures with bounded backoff. Block an uncertain identity, unexpected path, wrong owner or failed permission check.
   Preserve the record, expose a safe reason and support reference, and require an authorized repair.
   A periodic check reports drift on managed directories. It never traverses user files to change permissions.

Apply the same process to organizations with a Raw binding, Raw catalogs and namespaces, using `2750`.
Allow exactly one live owner per profile. Fence an old worker before failover.
A database lease alone cannot stop an old process from writing to NFS.

**Removal.** Retirement removes an empty collection and its registration. It never archives data.
Check authority and expected version. Reject nonempty parents.
For collections, stop new service reads and restrict the verified root to its owner before checking emptiness.
Use an empty-directory removal operation only. If entries remain, retain the record, restore the verified prior mode and report conflict.
If recovery is uncertain, block and reserve the name. Require operator review of retained data and ambiguous paths.
Never delete files recursively. Release a name only after the worker verifies removal. Retain the audit trail.
Treat backups, open handles and direct changes as storage concerns.

## How readers get files

Use a private reader service with UID 2101 in GID 4201. Give it only the read-only export and mount for this organization.
Prevent it from reaching the writable export. Its account has no interactive login.
A read-only mount alone would still require Unix read rights. Putting human readers in the writer group would expose the writable mount.

- The web and CLI call Huron. Proposed routes are `GET /api/v1/collections/{id}/files` and `GET /api/v1/collections/{id}/download`.
  Pass a bounded collection-relative path. Check scope, visibility, storage identity and readiness on each request, including range requests.
  Readers can access active and incomplete collections. Contributors and admins can also read drafts.
- The API authenticates to the service and binds the request to one verified root and operation.
  Resolve beneath that root using directory handles. Reject traversal, symlinks, mount crossings, special files, unexpected hard links and reserved storage paths.
  Verify the opened object and stream from that same handle. See [Linux path resolution controls](https://man7.org/linux/man-pages/man2/openat2.2.html).
- Page listings and limit concurrent streams. Serve downloads as attachments with private, no-store caching and no content sniffing.
  Cancel upstream reads when the client disconnects. Report permission failures without exposing server paths.
  Never grant a client the service's credentials.
- Audit Huron operations and mediated reads. Direct NFS changes require storage logs.
  The live listing can change during a copy. File availability and a consistent snapshot require separate guarantees.
  If a complete publication must remain unchanged, use an approved snapshot or separate publication service.

## Acceptance on real NFS

Use two contributors, a reader, an unrelated user and the two service identities on a disposable export.
Verify structural writes fail, a draft accepts nested copies, the group inherits correctly and a second writer can remove an entry.
Verify the reader cannot mount for writes, see drafts, cross organizations or escape via a link.
Verify an authorized download after activation and a useful failure on a `0600` file.
Exercise a mount loss, a crash before and after the mode change, an existing directory, concurrent creation, stale workers and a nonempty deletion.
Confirm no test changes unrelated files or relaxes ancestor permissions.
