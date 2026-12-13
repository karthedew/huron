# Find a collection in the web app

Use the web app to check what a collection measures, when the observations took place and which other records share its labels.
You can do this with the Reader role.

## Sign in

Open the web address from your administrator. Choose **Sign in with your company account**.
Check the organization in the navigation menu. If you can access several organizations, choose the one that owns the data.

## Find a collection

1. Open **Search** in the sidebar or the bottom bar on a phone.
2. Enter a full identifier or a few words from a title. For example, try a mission and instrument name such as `ACE MAG`.
3. Select **Search**. Compare the paths under the titles. Open the collection in the catalog you want.

If you prefer to browse, start in **Catalogs**. Open a catalog and follow its **Namespaces** to the **Collections** list.
For example, the identifier `heliophysics.solar-wind.ace.mag-l2-2024` gives you each step.

| Where to look | What to select in this example |
| --- | --- |
| Catalogs | `heliophysics` |
| Namespaces | `solar-wind`, then `ace` |
| Collections | `mag-l2-2024` |

Select **Copy full path** beside the title to share the identifier.
If you see **Show full path**, copy the text from its field. The identifier starts with the catalog.

## Check the observations

- **Overview** shows the collection state and a summary. Check whether the description gives the sampling or averaging interval you need.
- **Metadata** shows the fields for this collection. Look for the instrument, start time, end time and units.
- **Schema** explains which fields the catalog requires. An incomplete collection no longer meets all the requirements.
- **Activity** shows when people changed the catalog record. Use the dates in the metadata for the observation period.

Use **metadata.json** on **Metadata** to [export the record](concepts/metadata-and-schemas.md#the-metadatajson-export).
For the measurements themselves, open [Files](user-guide.md#files-on-managed-storage) if the organization uses managed storage.

## Find a related collection

On **Metadata**, select a label to search the same catalog for other collections with that label.
For example, use `mission: ace` to compare instruments on one spacecraft.
Add `instrument: mag` to restrict the results to the magnetometer.

If a search returns nothing, check the organization and catalog. Remove extra [filters](concepts/search.md#search-in-the-web).
A Reader can see active and incomplete records. Readers cannot see drafts.

## Continue in the terminal

The browser and CLI use separate sessions. [Sign in to the CLI](cli-quickstart.md#sign-in) with the same account.
On the collection page, open **CLI**. Under **Select this collection**, copy the command for your record.
Run it in your terminal, then read the metadata. Here is an example.

```sh
datalake --catalog heliophysics checkout heliophysics.solar-wind.ace.mag-l2-2024
datalake -o json get meta
```

Compare the fields in `metadata` with the **Metadata** tab. The `draft` field holds any local edits.

## Request edit access

The **Settings** menu shows the actions you can take on a collection.
If the menu is hidden, open **Account** and check **Roles**.
To request [edit access](concepts/access-and-roles.md), give your administrator the catalog name and your account ID.
