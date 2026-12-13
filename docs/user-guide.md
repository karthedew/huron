# User guide

The [glossary](#glossary) at the end defines the Huron terms that this guide uses. This guide tells
you what to do. For the reasons, read [How Huron works](concepts/how-huron-works.md) and the other
concept pages.

## Logging in

```bash
huron config set api_url https://huron.apps.example.org
huron config set issuer https://login.example.org/realms/company
huron login            # use --device or --browser to choose the login flow
huron whoami           # account ID, groups and current roles
```

The CLI keeps your tokens in `~/.local/state/huron/tokens.json` (mode 0600) and renews them
automatically.

## Finding your way

Huron works like `oc`. One catalog is current, as one project is current in OpenShift.
Identifiers are relative to the current catalog. One organization is current too. The CLI lists
catalogs in the current organization and creates them there. `huron --help` groups the commands by
their purpose:

| Panel | Commands | Purpose |
| --- | --- | --- |
| Catalog | `org`, `catalog`, `get`, `describe`, `tree`, `search`, `find`, `checkout` | finding your way, searching and selecting a collection |
| Collection | `edit`, `validate`, `publish`, `activate` | manage collection metadata |
| Manage | `create`, `delete`, `set`, `unset` | creating, deleting and configuring organizations, catalogs, namespaces and collections |
| Administration | `adm` | manage grants and registry schemas |
| Settings | `login`, `logout`, `whoami`, `config` | who you are and the configuration of the CLI |

```bash
huron org                          # the organizations you can see; * marks the current one
                                   # (deleting it with huron delete org clears it)
huron org helio                    # make helio current (clears a current catalog of another org)
huron catalog                      # the current organization's catalogs, * on the current one,
                                   # and the current collection
huron catalog heliophysics         # make heliophysics current, and its organization too
huron get catalogs                 # the current organization's catalogs, as a plain listing
huron get catalogs -A              # every organization's catalogs (--org <name> for another one)
huron tree                         # its namespaces, with every collection as a leaf
huron get collections              # every collection in the catalog
huron get collections solar-wind   # only those directly in solar-wind
huron checkout                     # choose a collection namespace by namespace
huron get meta                     # published metadata and your local draft
```

`huron tree` prints the full identifier of each collection. You can copy that identifier into
`huron checkout <identifier>`, also while another catalog is current. When an identifier names
nothing in the current catalog, the CLI resolves it as written.

Without an identifier, `huron checkout` asks you to choose, one level at a time: a namespace
(shown as `name/`), a collection in it, or `..` for the level above. This prompt needs a terminal.
In a script, name the collection.

## Finding things

```bash
huron get namespaces                    # the top level of the current catalog
huron get namespaces solar-wind         # its children
huron find "solar wind" --org helio    # ranks all visible object types
huron search -q "parker" -l site=a      # searches the current catalog
huron describe collection solar-wind.run7
huron get log solar-wind.run7
```

To work in another catalog and keep the current one, put `--catalog <name>` before the command, as
in `huron --catalog <name> get collections`. `huron catalog` shows the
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

For example, to revise an independent base at v1, copy its ID from the listing.
Edit the exported file before you preview it. Publish only after you check the preview.

```sh
huron get schemas helio --name measurements --latest
huron -o json describe schema VERSION_ID --authored > schema.json
huron adm publish schema helio measurements schema.json --expected-version 1 --preview
huron adm publish schema helio measurements schema.json --expected-version 1
huron describe schema VERSION_ID --changes
huron describe schema VERSION_ID --previous OTHER_VERSION_ID
huron find "" --org helio --schema-id VERSION_ID --drafts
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

Open **Account** or run `huron get capabilities` to check how your service assigns roles and whether it supports file downloads.
These settings apply to the service. Run `huron whoami` to see your own account ID and roles.
With internal assignments, copy the ID from **Account** and give it to your organization administrator.
For OIDC group assignments, ask the administrator for the correct group. Sign in again after the group changes.

## Who has access

Huron grants roles to groups and accounts. `huron whoami` shows your account ID, groups and effective
roles. These commands show the assignments by scope:

```bash
huron get grants                        # the current catalog
huron get grants --catalog geoscience   # another one
huron get grants --org helio            # the organization-wide groups of each role
huron get user-grants --catalog geoscience
huron get user-grants --org helio
```

For a catalog, the command prints one row for each role and group, with the `SOURCE` of the group:

- `platform`: the group of the platform admins.
- `organization <org>`: a group that holds the role through the organization, in every catalog of
  that organization.
- `catalog`: a group with a grant on this catalog only.

A group can show two times for one role, one time for each source. The grants of a catalog add
groups. They cannot exclude a group that the catalog inherits from its organization. Thus a catalog
that must stay restricted has its own groups and no organization-wide readers.

`huron -o json get grants` (or `-o yaml`) gives the same rows with the fields `role`, `group` and
`scope`. `--org` prints the groups of the organization for `org_admin`, `catalog_admin`,
`contributor` and `reader`.

To request a direct grant, sign in and give your `user_id` from `huron whoami` to an administrator.
For example, an Org Admin can run `huron adm grant reader --user <user-id> --org helio`.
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

1. Run `huron -o json get meta` to compare your draft with the published fields.
2. Run `huron describe collection` to check the revision. Confirm it matches the version in the conflict message.
3. Save the complete merged metadata object in `reviewed.json`. Keep the other person's changes.
4. Run `huron edit meta --file reviewed.json --reviewed-version 4`. Replace `4` with the version you reviewed.
5. Run `huron validate meta` and then `huron publish meta`.

## Creating a collection

```bash
huron create collection solar-wind.run7
```

Huron reserves the name and prompts for metadata. It validates the metadata before activation
and selects the new collection. Use `--metadata file.json` to supply metadata without a prompt.
Use `--schema <id>` to pin a registry version. Use `--draft` to defer activation.
When the draft satisfies the schema, run `huron activate collection`.

[The collection lifecycle](concepts/how-huron-works.md#the-collection-lifecycle) explains the
states of a collection.

## When someone else changed the collection

Each write must match the current record version. On `VERSION_CONFLICT`, read the collection again.
Compare your local draft with the published metadata before you retry.

## Editing metadata

```bash
huron get meta           # the published metadata and your draft
huron edit meta          # walk through the fields again (--from-scratch starts empty)
huron edit meta --file metadata.json   # take the draft from a JSON document, nothing asked
huron validate meta
huron publish meta       # updates the catalog
huron set override extra-fields.json   # add fields required for this collection only
huron unset override
huron set schema <id>    # pin an exact registry version
huron unset schema       # clear the pin and keep the inline override
```

[Metadata and schemas](concepts/metadata-and-schemas.md) explains the schemas, the overrides and
what Huron does when metadata does not match its schema.

## Files on managed storage

Open **Files** on a collection to check its directory. **Pending** means that the owner is preparing the directory.
For **Blocked**, give the operation ID to your administrator. Collections without a storage binding have no Files action.

When the directory is **Ready**, contributors in the writer group can copy data to the relative path on their NFS mount.
This includes drafts. A Huron role alone gives no direct write access.
Use group-readable files and traversable directories. Ask the file owner to correct a private file.
Copying can preserve private permissions. Huron leaves your files unchanged.

Readers can list and download files from active and incomplete collections. Contributors and administrators can also open drafts.
Use **Files** or select the catalog in the CLI and run these commands.

```sh
huron catalog sun
huron get files psp.fields.run042
huron get files psp.fields.run042 --path measurements
huron get files psp.fields.run042 --path measurements/run.csv --save-to run.csv
```

Choose a new local filename. Downloads use the reader service. You need no NFS mount.
The directory is live. Activation does not freeze the files. Check with the contributor before using a file during a copy.

## Deleting

Huron blocks deletion of resources with reserved directories. For a collection without a storage binding,
`huron delete collection solar-wind.run7` removes the catalog record. Raw data, storage permissions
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
| identifier | The full name of a namespace or a collection: the catalog, the namespaces and the name, with dots between them, as in `heliophysics.solar-wind.run7`. |
| current collection | The collection selected with `huron checkout`. Metadata commands use it when you omit an identifier. |
| metadata draft | A local document that you can edit and validate before you publish it. |
| schema pin | The exact registry version selected for one collection, in addition to its catalog requirements. |
