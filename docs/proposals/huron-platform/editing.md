# Editing Huron from the CLI and console

[Platform proposal](README.md) · [Console design](console.md) · **Accepted editing workflow, 12 December 2026**

**Implemented.** Open **Metadata** on a collection and select **Edit metadata**. Open a catalog and select **Edit catalog**.
The CLI protects a draft with its original version and document. A conflicting publication keeps the local edits.
For other actions, see [Manage the catalog](../../user-guide.md#manage-the-catalog-in-the-web-app).
The assessment and proposed steps below record the original design. The console uses the existing shared Svelte components.
Deletion remains separate. Huron blocks removal on storage-bound resources.

## Starting point before implementation

This assessment covers the [working tree on main](README.md#existing-work-and-rollout), including the local metadata work.
The console previews show the proposed controls. The application still reads catalog data and offers CLI commands for changes.

| Task | Current CLI and [API](../../openapi.json) | Work before the console offers it |
| --- | --- | --- |
| Edit collection metadata | Edit locally, validate and publish. The API accepts a versioned metadata patch. | Protect local drafts. Add the form and save path below. |
| Manage a collection | Create a draft, activate it, change a schema pin or override, delete a record. | Separate save and activation. Connect creation and removal to the [Raw storage rules](raw.md). |
| Manage a namespace | Create and delete namespaces. Change whether a namespace accepts collections. | Show the parent and affected children. Add a version check for policy changes. |
| Manage a catalog | Create, delete and assign a schema. Choose a display name and description at creation. | Add [catalog updates](deployment.md#editing-catalog-details). Preview the impact of a schema change separately. |
| Manage an organization | Create and delete in deployments that allow it. Configuration can control organizations. | Add an update operation for editable details. Identify settings that the deployment controls. |
| Manage schemas | Publish versions at platform or organization scope. Assign a version to a catalog or collection. | Preview validation results. Publish a new version for a change. Keep assignment explicit. |
| Manage access | Grant or revoke an individual account. Group changes replace a role's entire group list. | Apply the [chosen identity mode and scopes](README.md#sign-in-and-role-assignment). Protect group changes against concurrent updates. |

The [broker](../../../src/huron/core/security/broker/exchange.py) can query a directory by username at sign-in.
The [five roles](../../../src/huron/core/security/rbac/roles.py) already exist. Some allow both catalog and organization grants.
The configurable JWT group claim and the exclusive choice of group or internal grants still need implementation.
The current service manages metadata. Writable draft directories, reader downloads and Icechunk registration remain separate work.

## A CLI edit today

The [CLI reference](../../../web/docs-site/src/content/docs/reference/cli/index.md) groups commands by task.
Use table output when exploring. Use `-o json` or `-o yaml` for scripts.
In this example a signed-in contributor edits an existing collection in the `sun` catalog.

```sh
datalake catalog sun
datalake tree
datalake checkout psp.fields.run042
datalake edit meta
datalake validate meta
datalake publish meta
```

`checkout` selects a collection. `edit meta` prompts for fields and saves a local document.
`validate meta` checks it against the schema. `publish meta` writes metadata to Huron.
If the collection is a draft, it stays a draft until `datalake activate collection` succeeds.
For a new collection, `datalake create collection psp.fields.run043 --metadata metadata.json --draft` stops before activation.

### Protect another editor's work

The earlier CLI compared the latest record with the entire local document and used the version from that latest read.
This could erase another editor's change. The [publish command](../../../src/huron/applications/cli/commands/change.py) now checks the original version first.

| Event | Result |
| --- | --- |
| Jo edits version 3 locally | Jo changes the title from “Old” to “New”. |
| Mina saves version 4 | Mina adds `instrument = SWEAP`. Jo's local file lacks that field. |
| Jo publishes with the old CLI | The [difference](../../../src/huron/applications/cli/walkthrough.py) includes `"instrument": null`. The [merge](../../../src/huron/core/lake/collections/metadata.py) deletes it. |
| Proposed behavior | Jo sends only the title change against version 3. Huron rejects the stale version. Jo reviews version 4 and reapplies the title. |

Store the collection UUID, original version and original document with each local draft.
Keep that baseline across repeated edits. Compare the draft with its baseline, including for schema commands that send the draft.
Keep the file after a conflict. For older drafts without a baseline, require review against the current record before publication.
Use individual group changes or require a version on group replacement for the same reason.

## First web edit

1. Select a collection in the catalog tree. Open **Metadata**. Keep the tree, breadcrumb and tab in place.
2. For a contributor or admin in scope, show **Edit metadata**. Readers keep the existing field view.
3. Edit **Title** and **Description** in place. Show the other fields and their validation issues below.
   Leave an absent field absent until the user enters a value. Never convert a missing value to an empty string on save.
   Use shared [shadcn-svelte controls](console.md#shadcn-svelte-and-shared-behavior). Keep the CLI command under **More**.
4. Offer **Save changes** and **Cancel**. Disable a second save while the first request runs.
   Cancel sends no write. Warn before leaving or changing organizations with unsaved edits.
5. On success, announce **Changes saved**. Refresh the selected collection, header, tree and activity.
   A draft can still have schema issues. Show what remains before **Activate**.
   An active or incomplete collection must pass validation on save. A valid repair makes an incomplete collection active.

### From the form to PostgreSQL

Use the [shared request path](console.md#one-way-to-call-the-backend) for each editor.
The CLI calls the same FastAPI operations. Keep permissions, schema checks and audit events in the [lake operation](../../../src/huron/core/lake/collections/lifecycle.py).

1. Extend [HuronApi](../../../web/src/lib/server/huron-api.ts) with typed reads for editing and a narrow `updateCollectionMetadata` method.
   Keep the response ETag with each request-local GET result. The current client retains only the body.
   Use the existing transport and response limits. Disable caching and automatic retries for writes.
   Keep the Huron token on the server.
2. Load the full editable strings, UUID and original ETag from the [collection endpoint](../../../src/huron/applications/api/routes/v1/endpoints/collections.py).
   The display model shortens text. Never use it as form input. If a value exceeds the editor limit, explain the limit and preserve the value.
3. Add a named `saveMetadata` action to the collection's `metadata/+page.server.ts`.
   Call `api(event)` from the action. Keep HTTP requests out of Svelte components.
   Accept a same-origin form POST with a session-bound CSRF token. Check that the route still identifies the original UUID.
   Reject unknown or duplicate fields. Check the user's permission again in FastAPI.
4. Compare the submitted values with the original values. A fresh read can supply those values only if its ETag still matches.
   Skip unchanged fields and empty patches. Send the original tag even if the action read the record again.

For example, a title change on version 3 sends one field.

```http
PATCH /api/v1/collections/{collection_id}
If-Match: "3"
Content-Type: application/json

{"metadata":{"title":"Solar wind measurements"}}
```

Omitted keys survive. An explicit `null` removes a key. An array replaces the whole array.
Avoid a round trip through the full metadata document. This protects unknown fields and integers beyond JavaScript's exact range.
Handle write outcomes before the [read error handler](../../../web/src/lib/server/guard.ts) turns most client errors into a generic 400.

| Outcome | What the editor does |
| --- | --- |
| 200 | Discard stale reads. Redirect with 303 to the fresh Metadata view. |
| 412, another save | Keep the form. Read the latest values without the cache. Show **Your changes** and **Current values**. Require review before resubmission. |
| 422, validation failed | Keep the form. Map known field paths and rules to bounded messages. Show other problems in a summary. |
| 428, missing or invalid version | Preserve the edit for review. Reload the record before the next save. |
| 401, 403 or 404 | End an expired session or recheck visibility. Never replay the write after sign-in. Conceal hidden objects. |
| Connection lost after submission | Show **Save status unknown**. Read the record again. Compare the version and values before offering another save. |

## Delivery and checks

1. On acceptance, amend the [implementation plan](../../../IMPLEMENTATION_PLAN.md), [web design](../../web-design.md) and [repository rules](../../../AGENTS.md) to permit specific writes.
   Keep other screens read-only until their operations are ready.
2. Protect CLI drafts. Add the collection editor. Test two editors in both orders, with the CLI saving first and the browser saving first.
   Check that both edits survive review. Test cancellation, revoked access, failed validation, duplicate submission and a lost response.
3. Add [Edit catalog](console.md#edit-a-catalog) and a proposed CLI equivalent, `datalake set catalog sun --display-name "Solar observations"`.
   Add a catalog update privilege, a catalog audit event and an ID-bound ETag. Keep the catalog name and paths fixed.
   Test deletion and recreation under the same name. A stale form must never change the replacement.
4. Regenerate [OpenAPI](../../openapi.json) with `make openapi` for each contract change. Run `npm run generate:api` in `web/`.
   Expose the generated types through `$api/types`. Update CLI help, audit labels, page copy and tests together.
   Exercise isolated fixtures with and without JavaScript. Test keyboard use and narrow screens. Verify each saved change from the other client.
5. Extend the same pattern to creation, activation, namespace settings, schema assignment and access.
   Keep destructive controls separate until Huron can verify the [storage conditions](raw.md) for removal.
