# Metadata and schemas

Each collection has one JSON metadata document. Its catalog selects an exact registry version.
A collection can pin another version and supply an inline override. The API validates the resulting
document and stores it in PostgreSQL. Readers can retrieve it as a `metadata.json` export.

## From the registry to the metadata

In this example, the `heliophysics` catalog uses an organization schema called `helio-obs`.
Its second version inherits rules from `huron-base` v1. A catalog can also use a base directly.

<figure class="architecture-components compact">
  <img src="../../web/docs-site/public/diagrams/schema-inheritance.svg" width="360" height="444" alt="The catalog uses helio-obs v2, which extends huron-base v1. A collection can add a pin and then an inline override. The resulting schema validates the metadata." />
  <figcaption>The catalog selects one version. Pins and overrides apply to individual collections.</figcaption>
</figure>

The service composes the chain from the chosen base down to the collection.
`extends` and the override use the same [composition rules](#how-extends-composes-schemas).
An organization can have several independent bases.
Every collection needs a JSON object of at most 1 MiB. Only the selected rules require specific fields.
For example, `{"type":"object"}` accepts empty metadata. Huron can show the collection identifier without a title.

## The schema registry

A registry entry is one version of a named schema. Each entry has these parts:

- a name, which follows the naming rules of catalogs, namespaces and collections.
- a version, which the service sets. It is one more than the highest version of that name in that
  scope. The first version is 1.
- a scope: the platform, or one organization.
- an optional parent ID. It selects the exact version that supplies inherited rules.
- the schema document.

The service never changes an entry after it publishes it. To change a schema, publish a new
version. A new version changes no catalog ([Assigning a schema to a catalog](#assigning-a-schema-to-a-catalog)).

| Action | Command | Role |
| --- | --- | --- |
| Publish a platform schema | `datalake adm publish schema platform <name> <file> --extends <id>` | Platform Admin |
| Start an organization schema | `datalake adm publish schema <org> <name> <file> [--extends <id>]` | Org Admin |
| List the schemas | `datalake get schemas [org]` | See below |
| Show one entry | `datalake describe schema <id>` | See below |
| Export the authored document | `datalake -o json describe schema <id> --authored` | See below |
| Show the composed document | `datalake describe schema <id> --resolved` | See below |

`datalake get schemas` without an organization lists the platform schemas. Each user with a login can
see the platform schemas. The schemas of an organization are visible to the users who can see
that organization. The listing sorts the entries by name, with the newest version of each name
first. Its columns are `ID`, `NAME`, `VERSION`, `SCOPE` and `EXTENDS`.

## Publishing another version

The version number records history. The parent supplies rules. For example, v3 can keep the same parent as v2.
To adopt a newer parent, select its exact ID with `--extends`. Omit this option to publish an independent base.
The authored document contains only the rules you wrote. The resolved document also includes inherited rules.

1. Find the latest entry with `datalake get schemas <org> --name <name> --latest`.
2. Export the authored document. Edit that file and decide which parent, if any, to use.
3. Add `--expected-version 2 --preview` to the publish command if v2 is latest.
   Check the resolved rules, the changes and the direct uses of v2.
4. Repeat the same command without `--preview` to create v3.

The default expected version is zero. It only permits a new name in that scope.
If another publisher wins the race, Huron refuses the stale version with HTTP 412.
Review the latest document before you retry. The [user guide](../user-guide.md) includes a command example.
Publishing leaves existing catalogs, collection pins and child versions on their original IDs.

## The allowed subset of JSON Schema

A schema document uses a subset of JSON Schema 2020-12. The root of the document can have only
these keywords:

- `type`, which is necessary and must be `object`.
- `properties`, `required`, `title`, `description` and `$schema`.
- `additionalProperties`, as `true` or `false`.

Each property must have a `type`: `string`, `number`, `integer`, `boolean`, `array` or `object`.
A property can also have these keywords:

- `title`, `description` and `default`.
- `enum`, `const`, `minimum` and `maximum`.
- `minLength`, `maxLength` and `pattern`. A pattern must be a valid RE2 expression.
- `format`, with one of the values `date`, `date-time`, `email` and `uri`.
- `items`, `minItems`, `maxItems` and `uniqueItems`, for an array.
- `properties`, `required` and `additionalProperties`, for an object. Here
  `additionalProperties` can also be a property.

The subset has no `$ref`, no conditionals and no `patternProperties`. The service refuses a
document outside the subset with `SCHEMA_INVALID`, and `context.problems` lists each problem.

### Required fields and boolean values

Use `required` on the object that contains the fields. Give it an array of unique field names.
Each field in this list must be present. To make a field optional, omit it from the list.
The example requires a boolean field named `approved`.

```json
{
  "type": "object",
  "properties": {
    "approved": { "type": "boolean" }
  },
  "required": ["approved"]
}
```

Both `{"approved":true}` and `{"approved":false}` pass. An empty object fails because the field is missing.
The value `"false"` fails because it is text. The schema rule `"required": true` is invalid.

A metadata field can itself have the name `required`. In that case, put its definition under
`properties` and include `"required"` in the list to make the field mandatory.

## How extends composes schemas

An organization schema can start without a parent or extend one version in the same organization.
After an organization adopts its own `huron-base`, all ancestors of new references must belong to that organization.
Until then, it can also use platform versions. Existing versions stay readable.
At platform scope, only `huron-base` can have no parent. In both scopes, `huron-base` must have no parent.
Composition puts the child on top of the parent with these rules:

1. The properties merge. When the child defines a property that the parent also defines, the
   definition of the child replaces the full definition of the parent.
2. `required` holds the required fields of the parent and of the child. Thus a child cannot make
   a required field optional.
3. The `title`, `description` and `additionalProperties` of the child replace those of the
   parent. When the child does not have one of them, the value of the parent stays.
4. The child cannot change the `type` of a property that the parent requires. The child can change
   the type of a property that the parent does not require.

Rule 1 has a consequence. To keep a constraint of the parent on a property that the child
redefines, write the constraint again in the child.

For example, a parent defines `title` as a string with `minLength: 1` and `maxLength: 200`.
A child that sets only `type: string` and `maxLength: 80` removes the minimum length constraint.
To keep a nonempty title, the child must also set `minLength: 1`. Composition replaces a property
definition as a whole, rather than combining its individual constraints.

The service refuses a schema that breaks rule 4 with `SCHEMA_INCOMPATIBLE`.
It refuses a parent of another organization with
`SCHEMA_SCOPE`.

`huron-base` v1 requires two fields and offers seven more:

| Field | Type | Required |
| --- | --- | --- |
| `title` | string, 1 to 200 characters | yes |
| `description` | string, at least 1 character | yes |
| `keywords` | array of unique strings | no |
| `contacts` | array of objects with `name` (necessary) and `email` | no |
| `instrument`, `campaign` | string | no |
| `start_time`, `end_time` | string in the `date-time` format | no |
| `labels` | object of string values | no |

`huron-base` allows fields that it does not define (`additionalProperties` is `true`).

## Assigning a schema to a catalog

Each catalog uses exactly one registry entry, at one version. `datalake create catalog --schema <id>`
sets that entry. Without `--schema`, the catalog uses the newest local base named `huron-base`.
Organizations without that base use the platform default. Creating another base does not change the default.
`datalake describe catalog` shows the name, version and ID of the schema of the catalog.

A new version of a schema changes no catalog. To use a new version, a Catalog Admin, or a role
above it, assigns it:

```bash
datalake adm assign schema <schema_id> --preview           # check the current catalog
datalake adm assign schema <schema_id>                     # the current catalog
datalake adm assign schema <schema_id> --catalog geoscience
```

The same organization and ancestry rules apply to assignments, pins and parents.
The service refuses an entry outside the permitted scope with `SCHEMA_SCOPE`.

The assignment re-validates the collections of the catalog in the same transaction:

1. The service reads each active and incomplete collection of the catalog. Draft collections stay
   as they are.
2. It checks the new catalog requirements, the collection pin and any inline override.
3. A collection that passes becomes active. A collection that fails becomes incomplete.
4. When the state of a collection changes, its version increases by 1. The audit log records
   `collection.mark_active` or `collection.mark_incomplete`.

The CLI prints the counts, for example
`heliophysics now uses helio-obs v2: 40 active, 3 incomplete, 5 changed`.

## Pinning a registry version on a collection

Use `datalake create collection <identifier> --schema <id>` or `datalake set schema <id> <identifier>`.
The ID selects one permitted version.
Publishing another version changes neither the pin nor the catalog requirement.

The effective document combines catalog fields, pinned fields and the inline override in that order.
With a pin, metadata must also satisfy both resolved registry documents. An override cannot relax their constraints.
Without a pin, existing inline overrides use the original composition rules below.

`datalake unset schema <identifier>` clears only the pin. Both commands include the local metadata
draft if present. The API validates the candidate, checks the version and audits the change in one transaction.

## Collection schema overrides

A schema override is a schema document that one collection carries. It is not a registry entry.
The service composes it on top of the schema of the catalog, with the rules of
[How extends composes schemas](#how-extends-composes-schemas). An override uses the same subset of
JSON Schema, so its root must have `"type": "object"`. This override adds a required field:

```json
{
  "type": "object",
  "properties": {
    "run_number": { "type": "integer", "minimum": 1 }
  },
  "required": ["run_number"]
}
```

A Contributor sets and clears the override of a collection:

```bash
datalake set override extra-fields.json      # the current collection
datalake unset override solar-wind.run7
```

`datalake set override` validates the document against the subset before it sends a request. A
document outside the subset stops the command with exit code 7. When the working copy has a
metadata draft, the CLI sends the draft and the override in one request. The service validates
them together, and the CLI deletes the metadata draft after the change.

`datalake unset override` clears only the inline override. The catalog requirement and any registry pin still apply.

A later assignment can give a catalog schema that the override contradicts. Then the metadata has
one problem with the rule `schema_incompatible`, and the collection becomes incomplete.

## Collection states and validation

Huron uses the word draft for two different things:

- A draft collection is a server record. It can have incomplete metadata.
- A metadata draft is a local edit. The CLI saves it with the original document and revision in `metadata.edit.json`.
  The default directory is `~/.local/state/huron/collections/<collection-id>/`.
  If you set `XDG_STATE_HOME`, the directory is `$XDG_STATE_HOME/huron/collections/<collection-id>/`.

The state of a collection controls how the service treats invalid metadata:

| State | Metadata that does not satisfy the schema |
| --- | --- |
| `draft` | The service accepts it and returns problems. Activation requires valid metadata. |
| `active` or `incomplete` | The service refuses the change with `METADATA_INVALID`. |

<figure class="architecture-components compact">
  <img src="../../web/docs-site/public/diagrams/schema-lifecycle.svg" width="360" height="336" alt="Activation makes a valid draft active. A new catalog schema can make an active collection incomplete. A valid edit or successful recheck makes it active again." />
  <figcaption>Readers can see active and incomplete collections. A draft stays hidden from readers until activation.</figcaption>
</figure>

A draft can contain invalid metadata. It must still contain a JSON object no larger than 1 MiB.
The API returns its validation problems.

A collection becomes incomplete only when a schema assignment re-validates it. A metadata change
that satisfies the schema makes an incomplete collection active again.

Each problem has a `path` (a JSON pointer into the metadata), a `message` and a `rule`. The rule
is the JSON Schema keyword that failed, or one of `json`, `size`, `type` and
`schema_incompatible`. The CLI prints at most 20 problems, one on each line, as
`<path>: <message>`.

## The walkthrough

The walkthrough asks for the metadata one field at a time. `datalake create collection` runs it
unless you give `--metadata <file>`. `datalake edit meta` runs it unless you give `--file <file>`.
The walkthrough reads the schema of the collection from the service and asks in this order:

1. Each required field, in the order of `required`.
2. Each optional field, in alphabetical order. For each one, it asks `Set <field>? (optional)`.

The question shows the `title` of the property, or its name, and its `description`. The type of
the property sets the form of the answer:

| Property | Answer |
| --- | --- |
| with `enum` | Choose one value from the list. |
| `boolean` | Yes or no. |
| `object` with `properties` | The walkthrough asks for each field of the object. |
| `object` without `properties`, such as `labels` | `key=value` pairs, separated by commas. |
| `array` of objects, such as `contacts` | Add one entry at a time. |
| `array` of other values, such as `keywords` | Values separated by commas. |
| `integer` or `number` | A number. |
| other | Text. |

The walkthrough validates each text answer against its property. It asks again until the answer
satisfies the property. Values that you already have show as defaults. The walkthrough keeps the
fields that the schema does not describe.

The walkthrough asks questions in a terminal. In a script, give the metadata in a JSON file with
`datalake create collection --metadata` or `datalake edit meta --file`.

## Editing, validating and publishing metadata

These commands use the current collection or the collection that you name.
Readers can inspect and validate metadata on active and incomplete collections.
Publication requires the Contributor role or a higher role in that catalog.

```bash
datalake get meta                        # published metadata, draft, override
datalake edit meta                       # walkthrough, then save the draft
datalake edit meta --file metadata.json  # the file becomes the draft
datalake validate meta
datalake publish meta
```

Do these steps to change the metadata of a collection:

1. Run `datalake edit meta`. The walkthrough starts from your metadata draft, or from the published
   metadata when you have no draft. With `--from-scratch`, it starts from an empty document.
2. Or run `datalake edit meta --file <doc.json>`. The CLI asks nothing. The JSON object in the file
   becomes the metadata draft as it is. You cannot use `--file` with `--from-scratch`.
3. Read the result line. Both forms save the metadata draft, also with problems, and print
   ``Draft saved with N problems. To publish it, run `datalake publish meta` ``.
4. Run `datalake validate meta`. The CLI validates the metadata draft against the schema of the
   collection and sends no change. Without a metadata draft, it validates the published metadata.
5. Run `datalake publish meta`. The CLI sends the metadata draft as a merge patch.

`datalake validate meta` prints `The metadata is valid`, or it stops with exit code 7 and lists the
problems. The CLI uses the schema that it reads from the service and the same validator as the
service.

`datalake publish meta` needs a metadata draft. Without one, it stops with exit code 2 and the hint
`run datalake edit meta`. After a successful publish, the CLI clears the local draft and prints the new revision.

The CLI compares your draft with the original metadata to build the patch.
A field that you remove from the original document also disappears from the catalog after publication.
Compare the documents with `datalake get meta` before you publish.
If another person changes the record first, publication stops and keeps your local edit.
[Review both versions](../user-guide.md#if-another-person-saves-first) before you retry.

## The merge patch and the version

The CLI sends each metadata change as `PATCH /api/v1/collections/{id}` with the body
`{metadata?, schema_id?, schema_override?}`. The `metadata` member is a JSON merge patch (RFC 7396):

- A member with the value `null` deletes that field.
- A member with an object value merges into the object of that field, one member at a time.
- A member with any other value replaces the value of the field. An array replaces the full array.

```text
  published  {"title": "Run 7", "labels": {"site": "a", "shift": "night"}}
  patch      {"labels": {"site": "b", "shift": null}, "campaign": "PSP"}
  result     {"title": "Run 7", "labels": {"site": "b"}, "campaign": "PSP"}
```

The `schema_override` member is not a merge patch. A document replaces the override, and `null`
clears it. When a request has both members, the service validates the new metadata against the new
override.

A collection has one version, which starts at 1. Each change to the collection increases it by 1.
Metadata edits, pin changes, overrides, activation and state transitions advance the version.
The service sends it in the `ETag` header, as in `"4"`.

Metadata changes, override changes, activation and deletion use the `If-Match` header.
These requests must send exactly one quoted version:

| `If-Match` | Answer of the service |
| --- | --- |
| missing, or not one quoted version | 428 `PRECONDITION_REQUIRED` |
| an older version | 412 `VERSION_CONFLICT`. `context.current_version` gives the current version. |
| the current version | the change |

On `VERSION_CONFLICT`, read the current record before you retry. An unsuccessful change preserves the local draft.

## The metadata.json export

`GET /api/v1/collections/{id}/metadata.json` returns the current record of an active or incomplete
collection as canonical JSON with a trailing newline. The web links to this read-only export.
Huron does not write a file beside the raw data. The export contains these fields:

| Member | Content |
| --- | --- |
| `huron` | The format of the file, now `1`. |
| `identifier`, `organization`, `catalog` | Where the collection is. |
| `schema` | The selected registry entry: the collection pin when present, otherwise the catalog requirement. |
| `schema_id` | The collection pin, or `null`. |
| `schema_override` | The override of the collection, or `null`. |
| `metadata` | The published metadata. |
| `created_by`, `created_at` | Who created the collection, and when. |

A draft has no export. The API returns 409 `STATE_CONFLICT`.

## Labels and search

`huron-base` defines `labels`, an object whose values are strings. Search can match each label
exactly. In the walkthrough, you give labels as `site=a, shift=night`.

```bash
datalake search -q parker                    # identifier, title, description
datalake search -l site=a -l shift=night     # both labels must match
datalake search --state incomplete
datalake --catalog geoscience search -q run  # another catalog
```

`datalake search` searches the current catalog and applies these rules:

- `-q` matches text in the identifier, the `title` or the `description`. Case does not matter. The
  API accepts at most 200 characters.
- Each `-l key=value` must match one member of `labels` exactly. A collection must match every
  label that you give. The API also accepts `key:value`.
- `--state` selects the states. Without it, search shows active and incomplete collections.
- Only users who can create collections in the catalog see draft collections. For other users,
  `--state draft` finds nothing.

The results come in the order of their identifiers, one page at a time. Search reads no other
metadata field. For example, search does not read `instrument` or `keywords`.

## Exact large integers

Huron keeps integers of any size with their exact digits, in metadata and in schema documents. A
value such as `9223372036854775808` (2^63) stays exact. RFC 8785 accepts integers only up to
2^53. Huron writes each integer with its decimal digits, also past that limit.

The service refuses values that JSON cannot hold, with the rule `json`:

- NaN and infinity.
- A string that holds a lone surrogate.
- An integer with too many digits for the service to write.

In metadata, the code is `METADATA_INVALID`. In a schema document, it is `SCHEMA_INVALID`.

PostgreSQL can return a large floating-point number as an integer. For example, `-1e31` can come
back as `-10000000000000000000000000000000`. The walkthrough reads an `integer` field with all its
digits, and a `number` field as a floating-point number. The schema view of the web app shows large
integers with their exact digits.

## Related pages

- [Editing metadata](../user-guide.md#editing-metadata) and
  [Creating a collection](../user-guide.md#creating-a-collection) in the user guide.
- [Glossary](../user-guide.md#glossary) of the user guide.
- CLI reference: [`datalake edit meta`](/docs/reference/cli/edit/#datalake-edit-meta),
  [`datalake validate meta`](/docs/reference/cli/validate/#datalake-validate-meta),
  [`datalake publish meta`](/docs/reference/cli/publish/#datalake-publish-meta),
  [`datalake set override`](/docs/reference/cli/set/#datalake-set-override),
  [`datalake unset override`](/docs/reference/cli/unset/#datalake-unset-override),
  [`datalake search`](/docs/reference/cli/search/),
  [`datalake adm publish schema`](/docs/reference/cli/adm/#datalake-adm-publish-schema),
  [`datalake adm assign schema`](/docs/reference/cli/adm/#datalake-adm-assign-schema).
- [API error codes](../api-errors.md).
- [How search works](search.md).
