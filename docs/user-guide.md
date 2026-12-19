# User guide

For a first visit, use the [CLI quickstart](cli-quickstart.md) or [find a collection in the browser](web-quickstart.md).
Try [CLI recipes](cli-recipes.md) for scripts and a publishing exercise.
See the [glossary](#glossary) for Huron terms and [How Huron works](concepts/how-huron-works.md) for the catalog model.

## Logging in

Ask your administrator for the API address, issuer and CLI client ID. Replace the example settings with these values.

```bash
datalake config set api_url https://huron.apps.example.org
datalake config set issuer https://login.example.org/realms/company
datalake config set client_id huron-cli
datalake login            # use --device or --browser to choose the login flow
datalake whoami           # account ID, groups and current roles
```

The CLI keeps your tokens in `~/.local/state/huron/tokens.json` (mode 0600) and renews them
automatically.

## Finding your way

The Datalake CLI remembers your current organization and catalog.
Identifiers are relative to the current catalog. The CLI lists catalogs in the current organization and creates them there.
Run `datalake --help` to see the commands in each group.

| Panel | Commands | Purpose |
| --- | --- | --- |
| Catalog | `org`, `catalog`, `get`, `describe`, `tree`, `search`, `find`, `checkout` | finding your way, searching and selecting a collection |
| Collection | `edit`, `validate`, `publish`, `activate` | manage collection metadata |
| Manage | `create`, `delete`, `set`, `unset` | creating, deleting and configuring organizations, catalogs, namespaces and collections |
| Administration | `adm` | manage grants and registry schemas |
| Settings | `login`, `logout`, `whoami`, `config` | who you are and the configuration of the CLI |

Choose an organization from `datalake org`, then a catalog from `datalake catalog`.
Use their names in place of `helio` and `heliophysics`. Run `datalake tree` to find the paths in your catalog.

```bash
datalake org                             # visible organizations, with * beside the current one
datalake org helio                       # select helio and clear a catalog from another organization
datalake catalog                         # catalogs in this organization and the current collection
datalake catalog heliophysics            # select heliophysics and its organization
datalake get catalogs                    # list catalogs in the current organization
datalake get catalogs -A                 # list catalogs in all visible organizations
datalake tree                            # show namespaces and collections in the current catalog
datalake get collections                 # every collection in the catalog
datalake get collections solar-wind.ace  # only those directly in ace
datalake checkout                        # choose a collection namespace by namespace
datalake get meta                        # published metadata and your local draft
```

Use `datalake get catalogs --org <name>` for a single organization.
If you delete the current organization with `datalake delete org`, the CLI clears that selection.

`datalake tree` prints the full identifier of each collection. You can copy that identifier into
`datalake checkout <identifier>`, also while another catalog is current. When an identifier names
nothing in the current catalog, the CLI resolves it as written.

Without an identifier, `datalake checkout` asks you to choose, one level at a time: a namespace
(shown as `name/`), a collection in it, or `..` for the level above. This prompt needs a terminal.
In a script, name the collection.

## Finding things

```bash
datalake get namespaces                   # the top level of the current catalog
datalake get namespaces solar-wind        # its children
datalake find "solar wind" --org helio    # ranks all visible object types
datalake find "solar wind" --org helio --type asset --facets
datalake search -q "MAG" -l mission=ace      # searches the current catalog
datalake describe collection solar-wind.ace.mag-l2-2024
datalake get log solar-wind.ace.mag-l2-2024
```

To work in another catalog and keep the current one, put `--catalog <name>` before the command, as
in `datalake --catalog <name> get collections`. `datalake catalog` shows the
organization of that catalog. The saved catalog does not change.

[How search works](concepts/search.md) tells what a search matches and which collections it finds.

## Manage the catalog in the web app

The **Settings** menu shows only the actions your [roles](concepts/access-and-roles.md) permit at that location.
If you have read access only, the menu stays hidden.

1. In the organization menu, select **All organizations**. A platform admin can choose **New organization** there.
2. Open the organization. Select **Settings** next to its name.
   Choose **Edit organization** to change its display name or description.
   The service configuration controls some organizations. Ask the operator to change those.
3. In the organization's **Settings** menu, choose **New catalog**.
   In the catalog, open **Settings** and choose **New namespace**.
   To add a child namespace, use the same menu in its parent namespace.
4. Select **Allow collections** to let contributors create drafts here.
   To change this option, open **Settings** and choose **Namespace settings**.
   Leave it on while the namespace contains collections.
5. In the namespace, open **Settings** and select **New collection**.
   Give the draft an identifier and a title.
6. In the collection's **Settings** menu, choose **Edit metadata** for the title and description.
   Use **Update fields** for other values. Enter a JSON object with only the fields to change.
   A null value removes a field. An array replaces the previous array.
7. Check the issues on **Overview**. In **Settings**, choose **Activate collection** to make a valid draft visible to readers.

Only platform admins can open **Admin settings** in the main navigation.
On a phone, select **Admin**. Then select **Platform access**.

In **Schemas**, select your organization in the toolbar. On small screens, open **Explorer**.
Expand a schema name and select a version. **Filter schemas** narrows the current list as you type.
Press Enter to find an exact name across pages. **Shared bases** lists the platform versions.

Organization and platform administrators can publish a schema for the selected organization.

1. Select **New schema** and enter a name. Choose **Start from scratch** for an independent base.
   To inherit rules, choose **Extend an existing version** and select one exact parent.
2. For an existing name, open a version and select **New version** instead.
   The editor starts with the latest authored document and its parent, even from an older page.
3. Edit the JSON. Open **JSON Schema 2020-12 rules and example** for a sample document.
   Select **Validate schema** to check the document and inherited rules without publishing.
   If a check fails, use the field path to find the rule.
   See [the supported schema rules](concepts/metadata-and-schemas.md#the-allowed-subset-of-json-schema).
4. Select **Review version** to check the resolved rules and changes.
   Check the counts of catalogs, collection pins and child versions that still use the previous version.
5. Select **Edit schema** to revise the document or **Publish version** to save a permanent version.
   If someone publishes first, compare your edits with the new rules and review again.

Select **Version history** for all versions of a name. Open a version and select **Changes** to compare resolved rules.
**Used by** shows visible catalog assignments and direct collection pins within one organization.

To revise an independent base at v1, replace `OLD_VERSION_ID` with its ID from the listing.

```sh
datalake get schemas helio --name measurements --latest
datalake -o json describe schema OLD_VERSION_ID --authored > schema.json
```

Edit `schema.json`, preview the version and check the changes before publishing.

```sh
datalake adm publish schema helio measurements schema.json --expected-version 1 --preview
datalake adm publish schema helio measurements schema.json --expected-version 1
```

Replace `NEW_VERSION_ID` with the ID of v2. The final command finds assignments to the old version.

```sh
datalake describe schema NEW_VERSION_ID --changes
datalake describe schema NEW_VERSION_ID --previous OLD_VERSION_ID
datalake find "" --org helio --schema-id OLD_VERSION_ID --drafts
```

To retain a parent, pass `--extends PARENT_ID` on both commands. Omit it for an independent base.
Use `--validate` alone to check the rules without comparing versions.

In a catalog, open **Schema** and choose **Assign catalog schema**. Preview the impact before assigning a version.
The preview counts active and incomplete collections. Metadata can change between preview and assignment.
On a collection, **Change schema** pins an additional version. **Schema override** changes the rules for that collection alone.

Open **Access** on the organization or catalog to review role assignments.
If your role applies to one catalog only, open **Access** in that catalog.
Managers can select **Change access**.
Choose a role and enter the exact group name or Huron account ID. Get the ID from the person's **Account** page.

## Service features

Open **Account** or run `datalake get capabilities` to check role assignments, file downloads and Polaris support.
These settings apply to the service. Run `datalake whoami` to see your own account ID and roles.
With internal assignments, copy the ID from **Account** and give it to your organization administrator.
For OIDC group assignments, ask the administrator for the correct group. Sign in again after the group changes.

| Enabled service | What to check |
| --- | --- |
| Filesystem | Open **Files** on an active collection. Downloads need a ready directory and a working reader. |
| Polaris | Open **Assets** on the catalog or namespace. Check the link and available actions before a live lookup. |
| Both | Check each location separately. A Polaris link does not create a directory or move existing files. |

Use `datalake get hierarchy heliophysics --namespace solar-wind` to check a specific location.
You can still search authorized local descriptions when a remote reader fails.
If your access changes during a search, start the search again to get a new page.
See [Assets and native records](concepts/how-huron-works.md#assets-and-native-records) for mappings, relationships and requests.

## Who has access

Run `datalake whoami` to check your account ID, groups and roles.
In directory mode, administrators can grant roles to groups and accounts.
In `oidc_groups` mode, use group grants only.
In `internal` mode, use account grants. Users without management access can see only their own assignments.

Choose the commands that match your [assignment source](concepts/access-and-roles.md).

```bash
datalake get grants                        # the current catalog
datalake get grants --catalog heliophysics   # a named catalog
datalake get grants --org helio            # the organization-wide groups of each role
datalake get user-grants --catalog heliophysics
datalake get user-grants --org helio
```

For a catalog, the command prints one row for each role and group, with the `SOURCE` of the group:

- `platform`: the group of the platform admins.
- `organization <org>`: a group that holds the role through the organization, in every catalog of
  that organization.
- `catalog`: a group with a grant on this catalog only.

A group can show two times for one role, one time for each source. The grants of a catalog add
groups. They cannot exclude a group that the catalog inherits from its organization. Thus a catalog
that must stay restricted has its own groups and no organization-wide readers.

`datalake -o json get grants` (or `-o yaml`) gives the same rows with the fields `role`, `group` and
`scope`. `--org` prints the groups of the organization for `org_admin`, `catalog_admin`,
`contributor` and `reader`.

To request a direct grant, sign in and give your `user_id` from `datalake whoami` to an administrator.
For example, an Org Admin can run `datalake adm grant reader --user <user-id> --org helio`.
The next request uses this grant. LDAP membership changes take effect at the next exchange.

[Access and roles](concepts/access-and-roles.md) explains which roles each administrator can grant.
Huron roles control catalog access and downloads. The storage owner controls direct NFS access.

## In a browser

The web app uses the same catalog as the CLI. Ask your operator for its address.
Choose **Sign in with your company account** and use the same account as for the CLI. In the web
app, you can:

- switch between the organizations that you can see.
- browse catalogs, namespaces and collections with their metadata, schema and activity.
- search a catalog or a whole organization.

Open a collection and select **Metadata**. To change the title and description, open **Settings** and choose **Edit metadata**.
Select **Save changes** or **Cancel**. A draft stays a draft when you save.
Catalog administrators can choose **Edit catalog** in the catalog’s **Settings** menu. The identifier stays the same.
After a change to your groups, sign out and sign in again.

### If another person saves first

The editor shows the latest values beside your changes. Review both before saving.
The CLI keeps your draft when its version no longer matches. Older drafts without a version also need review.

1. Run `datalake -o json get meta` to compare your draft with the published fields.
2. Run `datalake describe collection` to check the revision. Confirm it matches the version in the conflict message.
3. Save the complete merged metadata object in `reviewed.json`. Keep the other person's changes.
4. Run `datalake edit meta --file reviewed.json --reviewed-version 4`. Replace `4` with the version you reviewed.
5. Run `datalake validate meta` and then `datalake publish meta`.

## Creating a collection

Select a catalog where you have Contributor access. Choose a namespace that allows collections and an unused name.
In this example, `solar-wind.ace` is the namespace and `run7` is the new name.

```bash
datalake create collection solar-wind.ace.run7
```

Huron reserves the name and prompts for metadata. It validates the metadata before activation
and selects the new collection. Use `--metadata file.json` to supply metadata without a prompt.
Use `--schema <id>` to pin a registry version. Use `--draft` to defer activation.
For managed storage, pending or blocked directories also defer activation.
When the metadata is valid and any required directory is ready, run `datalake activate collection`.

[The collection lifecycle](concepts/how-huron-works.md#the-collection-lifecycle) explains the
states of a collection.

## When someone else changed the collection

Each write must match the current record version. On `VERSION_CONFLICT`, read the collection again.
Compare your local draft with the published metadata before you retry.

## Editing metadata

Check your draft before changing schema rules.
`datalake set override`, `datalake set schema` and `datalake unset schema` also publish any local metadata draft.

```bash
datalake get meta           # the published metadata and your draft
datalake edit meta          # walk through the fields again (--from-scratch starts empty)
datalake edit meta --file metadata.json   # take the draft from a JSON document, nothing asked
datalake validate meta
datalake publish meta       # updates the catalog
datalake set override extra-fields.json   # add fields required for this collection only
datalake unset override
datalake set schema <id>    # pin an exact registry version
datalake unset schema       # clear the pin and keep the inline override
```

[Metadata and schemas](concepts/metadata-and-schemas.md) explains the schemas, the overrides and
what Huron does when metadata does not match its schema.

## Files on managed storage

When you create a draft on managed storage, the API requests a directory.
The [directory owner](architecture.md#managed-nfs-directories) creates it on a writable NFS mount.
Check the directory status on **Overview**.

- **Pending** — Open **Storage** and select **Refresh status** to check again.
- **Blocked** — Open **Storage** and give the operation ID to your storage administrator.
- **Ready** — Open **Files** to list the contents. Contributors can also copy the relative path under **Contributor access**.

If neither action appears, the collection has no managed directory.
To copy data into a ready directory, use the relative path on your writable NFS mount.
You must belong to the writer group. You can copy data while the collection is still a draft.
Use group-readable files and traversable directories. Ask the file owner to correct a private file.
Copying can preserve private permissions. Huron leaves your files unchanged.

Readers can list and download files from active and incomplete collections. Contributors and administrators can also open drafts.
Use **Files** or select the catalog in the CLI. Replace `sun` and `psp.fields.run042` with your catalog and collection.
List the files first. Use a directory and filename from the results for `--path`.

```sh
datalake catalog sun
datalake get files psp.fields.run042
datalake get files psp.fields.run042 --path measurements
datalake get files psp.fields.run042 --path measurements/run.csv --save-to run.csv
```

Choose a new local filename. The reader service opens the file on a read-only NFS mount. The API sends the bytes to your client.
The directory is live. Activation does not freeze the files. Check with the contributor before using a file during a copy.

## Deleting

Huron blocks deletion of resources with reserved directories. For a collection without a storage binding,
`datalake delete collection solar-wind.ace.run7` removes the catalog record. Raw data, storage permissions
and audit history survive. A Contributor can delete a collection they created with their account.
A Catalog Admin can also delete records created before Huron recorded account IDs.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | success |
| 1 | failure |
| 2 | usage: wrong arguments, no current collection, no current catalog |
| 3 | not logged in |
| 4 | forbidden |
| 5 | not found |
| 6 | conflict: stale version, not empty, name taken |
| 7 | validation: metadata, schema or names |
| 130 | cancelled |

An error prints `error: <message> [<code>]` and often a `hint:` line.
[api-errors.md](api-errors.md) lists the codes.

## Glossary

| Term | Meaning |
| --- | --- |
| organization | The top-level scope for catalogs and organization-wide grants. |
| catalog | A tree of namespaces and collections in one organization, with one metadata schema. One catalog is current in the CLI, and identifiers are relative to it. |
| namespace | A level in a catalog. A namespace holds other namespaces. It can hold collections when it allows them (`--allow-collections`). |
| collection | A record that describes raw data. Each collection belongs to one namespace. |
| identifier | The full name of a namespace or a collection: the catalog, the namespaces and the name, with dots between them, as in `heliophysics.solar-wind.ace.run7`. |
| current collection | The collection selected with `datalake checkout`. Metadata commands use it when you omit an identifier. |
| metadata draft | A local document that you can edit and validate before you publish it. |
| schema pin | The exact registry version selected for one collection, in addition to its catalog requirements. |
