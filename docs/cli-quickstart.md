# CLI quickstart

Use `datalake` to find a collection and decide whether its measurements fit your work.
You need read access to a catalog. These commands change your local settings and selection only.

## Get the CLI

Use a Linux or macOS terminal. If your team provides `datalake`, run `datalake --help` to check it.
Otherwise, start at the root of the Huron repository with `uv` and Python 3.12 or newer.

**Upgrading from `huron`?** Run `uv sync --locked` after you update your checkout, or reinstall your team's current CLI package.
Replace the command name `huron` with `datalake` in scripts. Your settings, tokens and local drafts stay in the same files.

```bash
uv sync --locked
. .venv/bin/activate
datalake --help
```

You should see commands in five groups, from **Catalog** to **Settings**.
In a new terminal, activate the environment again or use `uv run datalake` from the repository root.

## Use your site

Ask the operator for the API address, identity provider URL (`issuer`) and CLI client ID.
Replace the example values below. If you switch sites, run `datalake logout` before changing the addresses.

```bash
datalake config set api_url https://huron.apps.example.org
datalake config set issuer https://login.example.org/realms/company
datalake config set client_id huron-cli
```

The example uses `huron-cli` as the OIDC client ID. The command name is always `datalake`.

## Sign in

Check the settings with `datalake config show`. The environment variables `HURON_API_URL`, `HURON_ISSUER` and `HURON_CLIENT_ID` take precedence over the file.

```bash
datalake login --device
```

Open the printed link in a browser. Enter the code if prompted, sign in with your company account and approve access.
If your provider requires a browser on this computer, use [`datalake login --browser`](/docs/reference/cli/login/).

```bash
datalake whoami
datalake org
```

Check your account and roles. Choose a name from the list of organizations.
If the list is empty, ask your administrator for access. Include the account ID from `whoami`.

## Find a collection

Start with a few words from a title or description.
For example, to find observations from the ACE magnetometer, search for `ACE MAG`.
Replace the words and the organization name `helio` with your own.

```bash
datalake find "ACE MAG" --org helio --type collection
```

`find` ranks results across the catalogs you can read in that organization.
Compare **TITLE** and **PATH**. Two collections can share a title. Use the path to select the right one.

For example, in `heliophysics.solar-wind.ace.mag-l2-2024`, the catalog is `heliophysics`.
The namespaces are `solar-wind` and `ace`. The last part names the collection.

### Browse a catalog or filter by labels

If you have no search terms, select your organization and list its catalogs.
Choose a catalog from the list and inspect its top-level namespaces.

```bash
datalake org helio
datalake catalog
datalake catalog heliophysics
datalake get namespaces
```

Run [`datalake checkout`](/docs/reference/cli/checkout/) without an argument to choose a collection one level at a time.
If you know the labels, use `search` in the selected catalog. Both labels must match exactly in this example.

```bash
datalake search -l mission=ace -l instrument=mag
```

## Read the record

Use the catalog name and full path from your result. Skip the first command if you already selected the collection.

```bash
datalake --catalog heliophysics checkout heliophysics.solar-wind.ace.mag-l2-2024
datalake describe collection
datalake -o json get meta
```

`checkout` saves the collection identifier and version locally. It leaves the measurement files on the storage system.
`describe` shows the state, version and schema. In the JSON, `metadata` holds the published fields.
A `null` value for `draft` means you have no local edits.

Check the fields that matter to your analysis. For example, a title might identify the instrument and year.
Read the description to check whether the measurements are individual readings or averages.

## Continue or stop

- [Open the same collection in the web app](web-quickstart.md).
- [Search across catalogs, script a report or publish metadata](cli-recipes.md).
- For syntax, run `datalake search --help` or open the [CLI reference](/docs/reference/cli/).
- For a failed command, check the [exit code](user-guide.md#exit-codes) and [API error](api-errors.md).

When you finish, run `datalake logout` to remove the CLI tokens. Your browser can still remember the account.
