# CLI recipes

Start with the [CLI quickstart](cli-quickstart.md) to connect and sign in.
You can search and inspect collections with read access. To create and publish a record, use a test catalog where you have Contributor access.

## Find a collection when you know only its title

Use [`find`](/docs/reference/cli/find/) when you know a few words but do not know the catalog.
It ranks matches across the catalogs you can see in one organization.
Replace `helio` with your organization name and `ACE MAG` with words from the title.

```bash
datalake find "ACE MAG" --type collection --org helio
```

Read the **PATH** column. For example, in `heliophysics.solar-wind.ace.mag-l2-2024`, the first segment names the catalog.
The middle segments name the namespace. The final segment names the collection.
Use the corresponding parts of your result to inspect neighboring collections and the history of one record.

```bash
datalake --catalog heliophysics tree solar-wind.ace
datalake --catalog heliophysics get log solar-wind.ace.mag-l2-2024
```

The global `--catalog` option applies to one command. These reads leave your selections unchanged.
Run `datalake catalog` to check your current catalog and collection.

## Print active collections from a script

Use [`search`](/docs/reference/cli/search/) for [exact labels and state filters](concepts/search.md#collection-search) within one catalog.
Replace the catalog and label below with values from your data.
Put global options such as `--catalog` and `-o` before the command.

```bash
catalog=heliophysics
label="mission=ace"
datalake --catalog "$catalog" -o json search -l "$label" --state active
```

With `-o json`, `search` reads every page and returns a single array.
An empty array means the search succeeded with no matches.
This script prints one identifier per line. It preserves the CLI's exit code if the request fails.
Run it in the same terminal with Python 3 available.

```bash
python3 - "$catalog" "$label" <<'PY'
import json
import subprocess
import sys

catalog, label = sys.argv[1:]
result = subprocess.run(
    ["datalake", "--catalog", catalog, "-o", "json",
     "search", "-l", label, "--state", "active"],
    stdout=subprocess.PIPE,
    text=True,
)
if result.returncode:
    raise SystemExit(result.returncode)
for collection in json.loads(result.stdout):
    print(collection["identifier"])
PY
```

On exit code `3`, sign in again. On `4`, check your [roles](concepts/access-and-roles.md).
See the [exit codes](user-guide.md#exit-codes) for other failures.

## Create a draft collection

**Creation writes to the catalog immediately.** A draft collection reserves a name on the server.
People who can create collections in that catalog can see the draft. Readers cannot see it until activation.
If Huron reserves a storage directory for the draft, you [cannot delete the collection](user-guide.md#deleting).

Choose a test catalog where you have permission to create a record. Use a namespace that allows collections.
Replace `training` and `solar-wind.ace` below. Keep the same terminal for the remaining steps.

```bash
test_catalog=training
namespace=solar-wind.ace
datalake config show
datalake whoami
datalake --catalog "$test_catalog" describe namespace "$test_catalog.$namespace"
```

Check the API address, your account and the namespace identifier. Check that `collections_allowed` is true.
Choose an unused name in place of `calibration-check`.
The `--draft` flag stops the CLI before activation and selects the new collection.

```bash
record="$test_catalog.$namespace.calibration-check"
work="$(mktemp -d)" &&
  echo '{"title":"ACE calibration check"}' > "$work/initial.json" &&
  datalake --catalog "$test_catalog" create collection "$record" --metadata "$work/initial.json" --draft
```

Continue only if the CLI reports that it reserved the draft.
On `NAME_TAKEN`, change the final segment of `record` and repeat the creation step.

```bash
datalake --catalog "$test_catalog" describe collection "$record"
datalake --catalog "$test_catalog" validate meta "$record"
```

Validation checks the server metadata when you have no local edits.
If the schema requires a `description`, the title alone fails validation with exit code `7`.
Your [schema](concepts/metadata-and-schemas.md) determines which fields you need.

## Publish metadata

A **metadata draft** is a local copy of your edits. Publishing sends the changes to the server.
The collection stays in the `draft` state until you activate it.

Adapt the fields below to your schema. Supply the **complete** metadata object to [`edit meta --file`](/docs/reference/cli/edit/).
If you omit an existing field, publication can delete it.

```bash
cat > "$work/complete.json" <<'JSON'
{
  "title": "ACE calibration check",
  "description": "Magnetometer readings for the ACE calibration check."
}
JSON
datalake --catalog "$test_catalog" edit meta "$record" --file "$work/complete.json"
datalake --catalog "$test_catalog" -o json get meta "$record"
datalake --catalog "$test_catalog" validate meta "$record"
```

Compare `metadata` on the server with `draft` on your machine. In this example, only `draft` contains the description.
If validation fails, correct the document and repeat the edit and validation commands.
Publish only after the CLI reports `The metadata is valid`.

```bash
datalake --catalog "$test_catalog" publish meta "$record"
datalake --catalog "$test_catalog" -o json get meta "$record"
datalake --catalog "$test_catalog" describe collection "$record"
```

After publication, `metadata` contains the changes and `draft` is `null`. Check that the collection state remains `draft`.
If publication reports `VERSION_CONFLICT`, stop. [Review the other person's changes](user-guide.md#if-another-person-saves-first) before you retry.

## Activate the collection

Activate only when readers should see this record. Otherwise, leave it as a draft.
For a catalog with managed storage, check [directory readiness](user-guide.md#files-on-managed-storage) before activation.

```bash
datalake --catalog "$test_catalog" activate collection "$record"
datalake --catalog "$test_catalog" describe collection "$record"
datalake --catalog "$test_catalog" get log "$record"
```

Check for state `active`. The log lists the changes, newest first.
Readers with access to the catalog can now find the collection in the [web app](web-quickstart.md).
